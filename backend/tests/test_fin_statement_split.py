# Statement review: split a multi-resident / unmatched PDF line between residents (needs_pick, suggest, allocations)
import asyncio
import os

import pytest
import requests
from dotenv import load_dotenv
from motor.motor_asyncio import AsyncIOMotorClient

load_dotenv("/app/backend/.env")
API = "http://localhost:8001/api"  # external URL blocks python UA; backend local port per E1 note
SID = "TEST_split"
MAY = "a1f2d339-37ea-45b6-b1fa-7223a96fa531"


def _run(coro):
    return asyncio.run(coro)


from pymongo import MongoClient  # noqa: E402
SDB = MongoClient(os.environ["MONGO_URL"])[os.environ["DB_NAME"]]


def _db():
    return AsyncIOMotorClient(os.environ["MONGO_URL"])[os.environ["DB_NAME"]]


@pytest.fixture(scope="module")
def tok():
    r = requests.post(f"{API}/auth/sign-in", json={"identifier": "qa.sa@theexchangealliance.org", "pin": "246810"})
    if r.status_code != 200:
        pytest.skip("sign-in failed")
    return r.json()["token"]


def H(t):
    return {"Authorization": f"Bearer {t}"}


def L(n, kind, res, amt, ref, cat):
    return {"n": n, "page": 1, "section": 3 if kind in ("loan_taken",) else 1, "kind": kind, "resident": res, "amount": amt, "reference": ref,
            "date_moved": "2099-01-10", "date_earned": "2099-01-10", "from_to": "bucket · loan" if kind == "loan_taken" else "Employer X",
            "description": f"TEST {kind}", "category": cat, "status": ""}


async def _setup():
    db = _db()
    await _cleanup(db)
    rs = await db.re_residents.find({"status": "active"}, {"_id": 0, "id": 1, "first_name": 1, "last_name": 1}).to_list(5)
    nm = [f"{r['first_name']} {r['last_name']}" for r in rs]
    three = ", ".join(nm[:3])[:-3]
    base = await db.fin_statements.find_one({"id": MAY}, {"_id": 0})
    lines = [L(1, "loan_taken", three, 90.0, "ZZTEST01", "Charge · loan"),
             L(2, "gross", f"{nm[3]} & {nm[4]}", 200.0, "ZZTEST02", "Employer payment"),
             L(3, "rent", f"{nm[3]} & {nm[4]}", 50.0, "ZZTEST02", "Rent retained"),
             L(4, "cm", f"{nm[3]} & {nm[4]}", 25.0, "ZZTEST02", "Case-management fee"),
             L(5, "payout", f"{nm[3]} & {nm[4]}", 125.0, "ZZTEST02", "Resident payout"),
             L(6, "loan_taken", "Nobody Xyzzy", 20.0, "ZZTEST04", "Charge · loan"),
             # rounding edge: 3-way paycheck split
             L(7, "gross", ", ".join(nm[:3]), 100.0, "ZZTEST05", "Employer payment"),
             L(8, "rent", ", ".join(nm[:3]), 10.01, "ZZTEST05", "Rent retained"),
             L(9, "cm", ", ".join(nm[:3]), 10.01, "ZZTEST05", "Case-management fee"),
             L(10, "payout", ", ".join(nm[:3]), 79.98, "ZZTEST05", "Resident payout")]
    st = {**base, "id": SID, "header": {**base["header"], "month": "2099-01", "period_start": "2099-01-01", "period_end": "2099-01-31"},
          "locked": False, "resolutions": {}, "log": [], "splits": {}, "lines": lines, "filename": "TEST_split.pdf"}
    st.pop("locked_at", None)
    await db.fin_statements.insert_one(st)
    return rs


async def _cleanup(db):
    rids = set()
    async for r in db.fin_transactions.find({"statement_ref": {"$regex": "^ZZTEST"}}, {"_id": 0, "id": 1, "resident_id": 1}):
        rids.add(r["resident_id"])
        await db.fin_transactions.delete_many({"$or": [{"id": r["id"]}, {"void_of": r["id"]}]})
    async for p in db.fin_paychecks.find({"statement_id": SID}, {"_id": 0, "id": 1, "resident_id": 1, "ledger_txn_ids": 1}):
        rids.add(p["resident_id"])
        await db.fin_transactions.delete_many({"$or": [{"reference_id": p["id"]}, {"id": {"$in": p.get("ledger_txn_ids") or []}}]})
        await db.fin_paychecks.delete_one({"id": p["id"]})
    await db.fin_statements.delete_many({"id": SID})
    from finance_engine.row_admin import rebuild_balances
    for rid in rids:
        await rebuild_balances(db, rid)


@pytest.fixture(scope="module")
def fx():
    rs = asyncio.run(_setup())
    yield rs
    async def _c():
        await _cleanup(_db())
    _run(_c())


def get(tok):
    r = requests.get(f"{API}/fin/statements/{SID}", headers=H(tok))
    assert r.status_code == 200, r.text
    return r.json()


def item(d, ref):
    return next(i for i in d["items"] if i.get("reference") == ref and not i["key"].startswith("app:"))


def act(tok, key, allocs=None):
    b = {"key": key, "action": "add"}
    if allocs is not None:
        b["allocations"] = allocs
    return requests.post(f"{API}/fin/statements/{SID}/act", json=b, headers=H(tok))


class TestSplit:
    def test_review_residents_and_suggest(self, tok, fx):
        d = get(tok)
        assert isinstance(d["residents"], list) and len(d["residents"]) > 0
        assert set(d["residents"][0]) >= {"id", "name", "status"}
        mv = item(d, "ZZTEST01")
        assert mv["state"] == "pdf_only" and mv["needs_pick"] is True
        assert [s["resident_id"] for s in mv["suggest"]] == [r["id"] for r in fx[:3]], mv["suggest"]  # truncated last name prefix-matched
        pc = item(d, "ZZTEST02")
        assert pc["type"] == "paycheck" and pc["needs_pick"] and [s["resident_id"] for s in pc["suggest"]] == [fx[3]["id"], fx[4]["id"]]
        nob = item(d, "ZZTEST04")
        assert nob["needs_pick"] and nob["suggest"] == []

    def test_add_without_alloc_422(self, tok, fx):
        r = act(tok, item(get(tok), "ZZTEST01")["key"])
        assert r.status_code == 422 and "pick" in r.json()["detail"].lower(), r.text

    def test_bad_allocs_422(self, tok, fx):
        k = item(get(tok), "ZZTEST01")["key"]
        a, b, c = (x["id"] for x in fx[:3])
        assert act(tok, k, [{"resident_id": a, "amount": 30}, {"resident_id": b, "amount": 30}]).status_code == 422  # sum 60 != 90
        assert act(tok, k, [{"resident_id": a, "amount": 45}, {"resident_id": a, "amount": 45}]).status_code == 422  # duplicate
        assert act(tok, k, [{"resident_id": "nope", "amount": 45}, {"resident_id": b, "amount": 45}]).status_code == 422  # unknown
        assert act(tok, k, [{"resident_id": a, "amount": 90}, {"resident_id": b, "amount": 0}]).status_code == 422  # zero
        assert SDB.fin_transactions.count_documents({"statement_ref": "ZZTEST01"}) == 0

    def test_move_split_ok(self, tok, fx):
        k = item(get(tok), "ZZTEST01")["key"]
        ids = [x["id"] for x in fx[:3]]
        r = act(tok, k, [{"resident_id": ids[0], "amount": 30}, {"resident_id": ids[1], "amount": 30}, {"resident_id": ids[2], "amount": 30}])
        assert r.status_code == 200, r.text
        rows = list(SDB.fin_transactions.find({"statement_ref": "ZZTEST01"}, {"_id": 0}))
        assert sorted(x["resident_id"] for x in rows) == sorted(ids) and all(x["amount"] == 30 and x["type"] == "loan_taken" for x in rows)
        assert all(x["created_at"].startswith("2099-01-10") for x in rows)
        d = get(tok)
        it = item(d, "ZZTEST01")
        assert it["state"] == "match" and it["app"]["kind"] == "split" and it["app"]["amount"] == 90
        assert not [i for i in d["items"] if i["state"] == "app_only"], [i["key"] for i in d["items"] if i["state"] == "app_only"]
        st = SDB.fin_statements.find_one({"id": SID}, {"_id": 0, "splits": 1})
        assert k in st["splits"] and len(st["splits"][k]["parts"]) == 3
        assert act(tok, k, [{"resident_id": ids[0], "amount": 90}]).status_code == 422  # can't add again

    def test_paycheck_split_ok(self, tok, fx):
        k = item(get(tok), "ZZTEST02")["key"]
        a, b = fx[3]["id"], fx[4]["id"]
        r = act(tok, k, [{"resident_id": a, "amount": 150}, {"resident_id": b, "amount": 50}])
        assert r.status_code == 200, r.text
        pcs = {p["resident_id"]: p for p in SDB.fin_paychecks.find({"statement_id": SID, "statement_ref": "ZZTEST02"}, {"_id": 0})}
        assert set(pcs) == {a, b}
        assert pcs[a]["gross_amount"] == 150 and pcs[a]["split"]["rent"] == 37.5 and pcs[a]["split"]["case_management"] == 18.75 and pcs[a]["split"]["checking"] == 93.75
        assert pcs[b]["gross_amount"] == 50 and pcs[b]["split"]["rent"] == 12.5 and pcs[b]["split"]["checking"] == 31.25
        d = get(tok)
        it = item(d, "ZZTEST02")
        assert it["state"] == "match" and it["app"]["kind"] == "split" and it["app"]["gross"] == 200 and it["app"]["payout"] == 125
        assert not [i for i in d["items"] if i["state"] == "app_only"]

    def test_paycheck_3way_rounding(self, tok, fx):
        """Even UI split 33.33/33.33/33.34 of a paycheck with odd cents — must not fail half-way."""
        k = item(get(tok), "ZZTEST05")["key"]
        ids = [x["id"] for x in fx[:3]]
        r = act(tok, k, [{"resident_id": ids[0], "amount": 33.33}, {"resident_id": ids[1], "amount": 33.33}, {"resident_id": ids[2], "amount": 33.34}])
        n = SDB.fin_paychecks.count_documents({"statement_id": SID, "statement_ref": "ZZTEST05"})
        print("3way:", r.status_code, r.text[:200], "paychecks created:", n)
        assert r.status_code == 200, f"{r.status_code} {r.text} (orphan paychecks created: {n})"
        assert n == 3

    def test_unknown_name_single_pick(self, tok, fx):
        k = item(get(tok), "ZZTEST04")["key"]
        r = act(tok, k, [{"resident_id": fx[0]["id"], "amount": 20}])
        assert r.status_code == 200, r.text
        assert item(get(tok), "ZZTEST04")["state"] == "match"


def test_may_regression(tok):
    r = requests.get(f"{API}/fin/statements/{MAY}", headers=H(tok))
    d = r.json()
    assert r.status_code == 200 and d["counts"] == {"match": 76, "resolved": 4} and d["locked"] is True
    assert not any(i.get("needs_pick") for i in d["items"])
