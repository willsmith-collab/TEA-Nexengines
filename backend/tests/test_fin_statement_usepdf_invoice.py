# Statement review (iteration_191): payout-only "Use PDF amounts" + labor-invoice-referenced combined lines
import asyncio
import os
import sys

import pytest
import requests
from dotenv import load_dotenv
from motor.motor_asyncio import AsyncIOMotorClient
from pymongo import MongoClient

sys.path.insert(0, "/app/backend")
load_dotenv("/app/backend/.env")
API = "http://localhost:8001/api"  # backend local port per E1 note
SID = "TEST_usepdf_inv"
MAY = "a1f2d339-37ea-45b6-b1fa-7223a96fa531"
SDB = MongoClient(os.environ["MONGO_URL"])[os.environ["DB_NAME"]]
INV_OK, INV_DIFF, INV_VOID = "F081250C", "43397E45", "3B7422B6"


def _db():
    return AsyncIOMotorClient(os.environ["MONGO_URL"])[os.environ["DB_NAME"]]


def L(n, kind, res, amt, ref, desc="TEST line", sec=3):
    return {"n": n, "page": 1, "section": sec, "kind": kind, "resident": res, "amount": amt, "reference": ref,
            "date_moved": "2099-01-10", "date_earned": "2099-01-10", "from_to": "Employer X", "description": desc, "category": "x", "status": ""}


def _pc(pid, rid, ref, gross, split):
    return {"id": pid, "resident_id": rid, "pay_period_start": "2099-01-01", "pay_period_end": "2099-01-05", "employer": "TEST Employer", "gross_amount": gross,
            "source": "employer_paycheck", "split": split, "status": "verified", "ledger_txn_ids": [], "statement_ref": ref, "statement_id": SID,
            "created_at": "2099-01-05T00:00:00+00:00", "history": [], "notes": "TEST_usepdf"}


async def _cleanup(db):
    from finance_engine.row_admin import rebuild_balances
    rids = set()
    async for p in db.fin_paychecks.find({"statement_id": SID}, {"_id": 0, "id": 1, "resident_id": 1}):
        rids.add(p["resident_id"])
        await db.fin_transactions.delete_many({"reference_id": p["id"]})
        await db.fin_paychecks.delete_one({"id": p["id"]})
    await db.fin_statements.delete_many({"id": SID})
    for rid in rids:
        await rebuild_balances(db, rid)


async def _setup():
    db = _db()
    await _cleanup(db)
    rs = await db.re_residents.find({"status": "active"}, {"_id": 0, "id": 1, "first_name": 1, "last_name": 1}).to_list(3)
    nm = [f"{r['first_name']} {r['last_name']}" for r in rs]
    base = await db.fin_statements.find_one({"id": MAY}, {"_id": 0})
    lines = [
        # A: payout-only, parts still fit gross 600 -> leftover 6.25 to tithe
        L(1, "payout", nm[0], 200.0, "ZZTPC01", "Resident payout (net wages)", 2), L(2, "rent", nm[0], 175.0, "ZZTPC01"),
        L(3, "cm", nm[0], 125.0, "ZZTPC01"), L(4, "savings", nm[0], 93.75, "ZZTPC01"),
        # B: payout-only, parts no longer fit gross 470.38 -> gross grows to 564.13
        L(5, "payout", nm[1], 170.38, "ZZTPC02", "Resident payout (net wages)", 2), L(6, "rent", nm[1], 175.0, "ZZTPC02"),
        L(7, "cm", nm[1], 125.0, "ZZTPC02"), L(8, "savings", nm[1], 93.75, "ZZTPC02"),
        L(9, "gross", "Kenneth Brown, A B, C D & E F", 320.0, INV_OK, "Labor gross", 6),
        L(10, "gross", "Someone, Other", 500.0, INV_DIFF, "Labor gross", 6),
        L(11, "gross", "Voided Person, Other", 1100.0, INV_VOID, "Labor gross", 6),
        L(12, "gross", f"{nm[0]} & {nm[1]}", 100.0, "ZZTPC09", "Combined gross", 6),
    ]
    st = {**base, "id": SID, "header": {**base["header"], "month": "2099-01", "period_start": "2099-01-01", "period_end": "2099-01-31"},
          "locked": False, "resolutions": {}, "log": [], "splits": {}, "lines": lines, "filename": "TEST_usepdf_inv.pdf"}
    st.pop("locked_at", None)
    await db.fin_statements.insert_one(st)
    await db.fin_paychecks.insert_one(_pc("TEST_pcA", rs[0]["id"], "ZZTPC01", 600.0, {"tithe": 100.0, "rent": 175.0, "case_management": 125.0, "savings": 0.0, "checking": 200.0}))
    await db.fin_paychecks.insert_one(_pc("TEST_pcB", rs[1]["id"], "ZZTPC02", 470.38, {"tithe": 0.0, "rent": 175.0, "case_management": 125.0, "savings": 0.0, "checking": 170.38}))
    return rs


@pytest.fixture(scope="module")
def fx():
    rs = asyncio.run(_setup())
    yield rs
    asyncio.run(_cleanup(_db()))
    assert SDB.fin_paychecks.count_documents({"statement_id": SID}) == 0


@pytest.fixture(scope="module")
def tok():
    r = requests.post(f"{API}/auth/sign-in", json={"identifier": "qa.sa@theexchangealliance.org", "pin": "246810"})
    if r.status_code != 200:
        pytest.skip("sign-in failed")
    return r.json()["token"]


def H(t):
    return {"Authorization": f"Bearer {t}"}


def get(tok):
    r = requests.get(f"{API}/fin/statements/{SID}", headers=H(tok))
    assert r.status_code == 200, r.text
    return r.json()


def item(d, ref):
    return next(i for i in d["items"] if i.get("reference") == ref and not i["key"].startswith("app:"))


def use_pdf(tok, key):
    return requests.post(f"{API}/fin/statements/{SID}/act", json={"key": key, "action": "use_pdf"}, headers=H(tok))


class TestPayoutOnlyUsePdf:
    def test_payout_only_diff(self, tok, fx):
        d = get(tok)
        a = item(d, "ZZTPC01")
        assert a["state"] == "diff" and a["diffs"] == [{"field": "savings", "pdf": 93.75, "app": 0.0}], a
        assert "gross" not in a["pdf"] and a.get("note")

    def test_use_pdf_leftover_to_tithe(self, tok, fx):
        r = use_pdf(tok, item(get(tok), "ZZTPC01")["key"])
        assert r.status_code == 200, r.text
        pc = SDB.fin_paychecks.find_one({"id": "TEST_pcA"}, {"_id": 0})
        assert pc["gross_amount"] == 600.0
        assert pc["split"] == {"tithe": 6.25, "rent": 175.0, "case_management": 125.0, "savings": 93.75, "checking": 200.0}, pc["split"]
        rows = list(SDB.fin_transactions.find({"reference_id": "TEST_pcA"}, {"_id": 0, "bucket": 1, "amount": 1, "direction": 1}))
        print("rows A:", rows)
        assert item(get(tok), "ZZTPC01")["state"] == "match"

    def test_use_pdf_gross_grows(self, tok, fx):
        r = use_pdf(tok, item(get(tok), "ZZTPC02")["key"])
        assert r.status_code == 200, r.text
        pc = SDB.fin_paychecks.find_one({"id": "TEST_pcB"}, {"_id": 0})
        assert pc["gross_amount"] == 564.13 and pc["split"]["savings"] == 93.75 and pc["split"]["tithe"] == 0.0, pc
        assert item(get(tok), "ZZTPC02")["state"] == "match"

    def test_use_pdf_on_match_422(self, tok, fx):
        r = use_pdf(tok, item(get(tok), "ZZTPC02")["key"])
        assert r.status_code == 422


class TestInvoiceLines:
    def test_invoice_match(self, tok, fx):
        it = item(get(tok), INV_OK)
        assert it["state"] == "match" and it["app"]["kind"] == "invoice" and it["app"]["gross"] == 320.0, it
        assert it["app"]["label"].startswith(f"Labor invoice #{INV_OK} · ") and "Kenneth Brown $80.00" in it["app"]["label"], it["app"]["label"]
        assert len(it["parts"]) == 4 and not it.get("needs_pick")

    def test_invoice_diff_and_use_pdf_422(self, tok, fx):
        it = item(get(tok), INV_DIFF)
        assert it["state"] == "diff" and it["diffs"] == [{"field": "gross", "pdf": 500.0, "app": 525.0}], it
        r = use_pdf(tok, it["key"])
        assert r.status_code == 422 and "invoice" in r.json()["detail"].lower(), r.text

    def test_voided_invoice_not_matched(self, tok, fx):
        it = item(get(tok), INV_VOID)
        print("voided invoice item:", it["state"], it.get("app"))
        assert it.get("app", {}).get("kind") != "invoice", "A voided labor invoice should not make a PDF line 'match'"

    def test_non_invoice_combined_needs_pick(self, tok, fx):
        it = item(get(tok), "ZZTPC09")
        assert it["state"] == "pdf_only" and it.get("needs_pick") is True and len(it["suggest"]) == 2, it


def test_may_regression(tok):
    d = requests.get(f"{API}/fin/statements/{MAY}", headers=H(tok)).json()
    assert d["counts"] == {"match": 76, "resolved": 4} and d["locked"] is True, d["counts"]
