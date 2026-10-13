"""Finance Engine Round 5 — session payouts, rent roll, program fees. Full status/ledger/derived-balance coverage.

Self-cleaning: every record, ledger row and the temporary staff account are removed in teardown.
"""
import asyncio
import os
import uuid

import pytest
import requests
from dotenv import load_dotenv
from motor.motor_asyncio import AsyncIOMotorClient

HERE = os.path.dirname(__file__)
load_dotenv(os.path.join(HERE, "..", ".env"))
load_dotenv(os.path.join(HERE, "..", "..", "frontend", ".env"))
API = f"{os.environ['REACT_APP_BACKEND_URL'].rstrip('/')}/api"
PAST = ("2020-01-01", "2020-01-31")      # overdue period
FUTURE = ("2099-01-01", "2099-01-31")    # current period
STAFF_EMAIL = f"test_fin_r5_{uuid.uuid4().hex[:6]}@example.com"


def _db_run(coro_fn):
    async def run():
        db = AsyncIOMotorClient(os.environ["MONGO_URL"])[os.environ["DB_NAME"]]
        return await coro_fn(db)
    return asyncio.run(run())


def _login(email, password):
    r = requests.post(f"{API}/auth/login", json={"email": email, "password": password}, timeout=30)
    assert r.status_code == 200, r.text
    return {"Authorization": f"Bearer {r.json()['token']}"}


@pytest.fixture(scope="module")
def ctx():
    sa = _login("william@theexchangealliance.org", os.environ["ADMIN_PASSWORD"])
    r = requests.post(f"{API}/admin/users", headers=sa, json={"email": STAFF_EMAIL, "password": "TestFin#2026",
                                                              "name": "TEST_FIN Staff"}, timeout=30)
    assert r.status_code == 200, r.text
    staff_user = r.json()["user"]
    staff = _login(STAFF_EMAIL, "TestFin#2026")
    residents = requests.get(f"{API}/fin/residents", headers=sa, timeout=30).json()["residents"]
    yield {"sa": sa, "staff": staff, "staff_id": staff_user["id"], "residents": residents}

    async def cleanup(db):
        ids = []
        for coll in ("fin_session_payouts", "fin_rent_roll", "fin_program_fees"):
            q = {"$or": [{"period_start": {"$in": [PAST[0], FUTURE[0]]}}, {"notes": {"$regex": "TEST_FIN"}}]}
            ids += [d["id"] async for d in db[coll].find(q, {"id": 1})]
            await db[coll].delete_many(q)
        await db.fin_transactions.delete_many({"reference_id": {"$in": ids}})
        await db.users.delete_many({"email": STAFF_EMAIL})
    _db_run(cleanup)


def _post(ctx, who, path, body=None, method="post"):
    return getattr(requests, method)(f"{API}{path}", headers=ctx[who], json=body, timeout=60)


def _ledger(ctx, ref_type, ref_id):
    return requests.get(f"{API}/fin/transactions", headers=ctx["sa"], timeout=30,
                        params={"reference_type": ref_type, "reference_id": ref_id}).json()["items"]


def _bal(ctx, rid, bucket):
    return requests.get(f"{API}/fin/residents/{rid}/balances", headers=ctx["sa"], timeout=30).json()["balances"][bucket]


# ── Case session payouts ─────────────────────────────────────────────────────

def _new_payout(ctx, who="staff", **over):
    body = {"staff_id": ctx["staff_id"], "resident_ids": [ctx["residents"][0]["id"]], "session_date": "2026-06-01",
            "session_type": "case_management", "hours": 1.5, "rate_per_hour": 40, "notes": "TEST_FIN payout", **over}
    return _post(ctx, who, "/fin/session-payouts", body)


def test_payout_validation(ctx):
    assert _new_payout(ctx, session_type="bogus").status_code == 422
    assert _new_payout(ctx, staff_id="nope").status_code == 422
    assert _new_payout(ctx, resident_ids=["nope"]).status_code == 422
    assert _new_payout(ctx, hours=0).status_code == 422


def test_payout_full_flow_and_permissions(ctx):
    r = _new_payout(ctx)
    assert r.status_code == 201, r.text
    p = r.json()
    assert p["status"] == "draft" and p["gross_amount"] == 60.0 and p["engine_recommendation"] == "Finance Engine"
    pid = p["id"]
    e = _post(ctx, "staff", f"/fin/session-payouts/{pid}", {"hours": 2}, "patch").json()
    assert e["gross_amount"] == 80.0
    for path in ("approve", "pay"):
        assert _post(ctx, "staff", f"/fin/session-payouts/{pid}/{path}", {}, "patch").status_code == 403
    assert _post(ctx, "sa", f"/fin/session-payouts/{pid}/pay", {}, "patch").status_code == 409
    a = _post(ctx, "sa", f"/fin/session-payouts/{pid}/approve", {}, "patch").json()
    assert a["status"] == "approved" and a["approved_by"]
    assert _post(ctx, "staff", f"/fin/session-payouts/{pid}", {"hours": 3}, "patch").status_code == 409
    summ = _post(ctx, "sa", "/fin/session-payouts/summary", method="get").json()
    assert summ["approved_count"] >= 1 and summ["approved_total"] >= 80
    paid = _post(ctx, "sa", f"/fin/session-payouts/{pid}/pay", {}, "patch").json()
    assert paid["status"] == "paid"
    rows = _ledger(ctx, "session_payout", pid)
    assert len(rows) == 1
    row = rows[0]
    assert (row["type"], row["bucket"], row["direction"], row["amount"]) == ("disbursement", "payroll", "debit", 80.0)
    assert row["resident_id"] is None and row["staff_id"] == ctx["staff_id"]
    assert _post(ctx, "sa", f"/fin/session-payouts/{pid}/void", {"note": " "}, "patch").status_code == 422
    assert _post(ctx, "staff", f"/fin/session-payouts/{pid}/void", {"note": "x"}, "patch").status_code == 403
    v = _post(ctx, "sa", f"/fin/session-payouts/{pid}/void", {"note": "TEST_FIN wrong rate"}, "patch").json()
    assert v["status"] == "voided" and v["void_reason"] == "TEST_FIN wrong rate"
    rows = _ledger(ctx, "session_payout", pid)
    corr = [x for x in rows if x["type"] == "correction"]
    orig = [x for x in rows if x["type"] == "disbursement"]
    assert len(corr) == 1 and corr[0]["direction"] == "credit" and corr[0]["void_of"] == orig[0]["id"]
    assert orig[0]["voided"] is True and corr[0]["staff_id"] == ctx["staff_id"]
    hist = [(h["from_status"], h["to_status"]) for h in v["history"]]
    assert hist == [(None, "draft"), ("draft", "draft"), ("draft", "approved"), ("approved", "paid"), ("paid", "voided")]
    assert _post(ctx, "sa", f"/fin/session-payouts/{pid}/void", {"note": "again"}, "patch").status_code == 409


def test_payout_void_from_draft_posts_nothing(ctx):
    pid = _new_payout(ctx).json()["id"]
    assert _post(ctx, "sa", f"/fin/session-payouts/{pid}/void", {"note": "TEST_FIN dup"}, "patch").json()["status"] == "voided"
    assert _ledger(ctx, "session_payout", pid) == []


# ── Rent roll + program fees (shared obligation rules) ───────────────────────

OBLIG = [("/fin/rent-roll", "rent_roll", "payment", "escrow", {}),
         ("/fin/program-fees", "program_fee", "fee", "program_fee", {"fee_type": "life_skills"})]


@pytest.mark.parametrize("prefix,ref,txn_type,bucket,extra", OBLIG)
def test_generate_is_sa_only_and_idempotent(ctx, prefix, ref, txn_type, bucket, extra):
    body = {"period_start": FUTURE[0], "period_end": FUTURE[1], "amount_due": 100, **extra}
    assert _post(ctx, "staff", f"{prefix}/generate", body).status_code == 403
    assert _post(ctx, "sa", f"{prefix}/generate", {**body, "period_start": "2099-02-01"}).status_code == 422
    first = _post(ctx, "sa", f"{prefix}/generate", body).json()
    active = len([x for x in ctx["residents"] if x["status"] == "active"])
    assert first["created"] == active
    again = _post(ctx, "sa", f"{prefix}/generate", body).json()
    assert again == {"created": 0, "skipped": active}
    if extra:
        assert _post(ctx, "sa", f"{prefix}/generate", {**body, "fee_type": "bogus"}).status_code == 422


def _record(ctx, prefix, period, extra):
    params = {"period_start": period[0], "resident_id": ctx["residents"][0]["id"]}
    if extra:
        params["fee_type"] = extra["fee_type"]
    recs = requests.get(f"{API}{prefix}", headers=ctx["sa"], params=params, timeout=30).json()["records"]
    assert len(recs) == 1
    return recs[0]


@pytest.mark.parametrize("prefix,ref,txn_type,bucket,extra", OBLIG)
def test_partial_then_full_payment_and_derived_balances(ctx, prefix, ref, txn_type, bucket, extra):
    rec = _record(ctx, prefix, FUTURE, extra)
    rid, res_id = rec["id"], rec["resident_id"]
    assert rec["status"] == "current" and rec["amount_paid"] == 0 and rec["balance_due"] == 100
    edited = _post(ctx, "sa", f"{prefix}/{rid}/amount", {"amount_due": 120}, "patch").json()
    assert edited["amount_due"] == 120 and edited["balance_due"] == 120
    assert _post(ctx, "staff", f"{prefix}/{rid}/payments", {"amount": 10}).status_code == 403
    assert _post(ctx, "sa", f"{prefix}/{rid}/payments", {"amount": 999}).status_code == 422
    before = _bal(ctx, res_id, bucket)
    p1 = _post(ctx, "sa", f"{prefix}/{rid}/payments", {"amount": 50}).json()
    assert p1["status"] == "partial" and p1["amount_paid"] == 50 and p1["balance_due"] == 70
    assert _post(ctx, "sa", f"{prefix}/{rid}/amount", {"amount_due": 200}, "patch").status_code == 409
    p2 = _post(ctx, "sa", f"{prefix}/{rid}/payments", {"amount": 70}).json()
    assert p2["status"] == "paid" and p2["balance_due"] == 0
    assert round(_bal(ctx, res_id, bucket) - before, 2) == -120
    rows = _ledger(ctx, ref, rid)
    assert len(rows) == 2 and all((x["type"], x["bucket"], x["direction"]) == (txn_type, bucket, "debit") for x in rows)
    assert all(x["resident_id"] == res_id for x in rows)
    assert _post(ctx, "sa", f"{prefix}/{rid}/payments", {"amount": 1}).status_code == 409
    assert _post(ctx, "sa", f"{prefix}/{rid}/waive", {"note": "x"}, "patch").status_code == 409
    v = _post(ctx, "sa", f"{prefix}/{rid}/void", {"note": "TEST_FIN void"}, "patch").json()
    assert v["status"] == "voided" and v["amount_paid"] == 0
    assert round(_bal(ctx, res_id, bucket) - before, 2) == 0
    hist = [(h["from_status"], h["to_status"]) for h in v["history"]]
    assert hist[0] == (None, "current") and ("current", "partial") in hist and ("partial", "paid") in hist
    assert hist[-1] == ("paid", "voided")


@pytest.mark.parametrize("prefix,ref,txn_type,bucket,extra", OBLIG)
def test_overdue_sweep_and_waive(ctx, prefix, ref, txn_type, bucket, extra):
    body = {"period_start": PAST[0], "period_end": PAST[1], "amount_due": 80, **extra}
    assert _post(ctx, "sa", f"{prefix}/generate", body).json()["created"] >= 1
    rec = _record(ctx, prefix, PAST, extra)
    assert rec["status"] == "overdue"
    assert rec["history"][-1]["actor"]["name"] == "system" and rec["history"][-1]["to_status"] == "overdue"
    summ = _post(ctx, "sa", f"{prefix}/summary", method="get").json()
    assert summ["overdue_count"] >= 1 and summ["overdue_balance"] >= 80 and summ["open_count"] >= 1
    rid, res_id = rec["id"], rec["resident_id"]
    before = _bal(ctx, res_id, bucket)
    p = _post(ctx, "sa", f"{prefix}/{rid}/payments", {"amount": 30}).json()
    assert p["status"] == "overdue" and p["balance_due"] == 50
    assert _post(ctx, "staff", f"{prefix}/{rid}/waive", {"note": "x"}, "patch").status_code == 403
    assert _post(ctx, "sa", f"{prefix}/{rid}/waive", {"note": ""}, "patch").status_code == 422
    w = _post(ctx, "sa", f"{prefix}/{rid}/waive", {"note": "TEST_FIN hardship"}, "patch").json()
    assert w["status"] == "waived" and w["waived_amount"] == 50 and w["balance_due"] == 0 and w["waive_reason"]
    rows = _ledger(ctx, ref, rid)
    adj = [x for x in rows if x["type"] == "adjustment"]
    assert len(adj) == 1 and adj[0]["resident_id"] is None and adj[0]["bucket"] == "overhead"
    assert adj[0]["direction"] == "debit" and adj[0]["amount"] == 50
    assert round(_bal(ctx, res_id, bucket) - before, 2) == -30   # waive leaves resident balances untouched
    v = _post(ctx, "sa", f"{prefix}/{rid}/void", {"note": "TEST_FIN void waived"}, "patch").json()
    assert v["status"] == "voided"
    rows = _ledger(ctx, ref, rid)
    assert len([x for x in rows if x["type"] == "correction"]) == 2 and all(
        x["voided"] for x in rows if x["type"] != "correction")
    assert round(_bal(ctx, res_id, bucket) - before, 2) == 0


@pytest.mark.parametrize("prefix,ref,txn_type,bucket,extra", OBLIG)
def test_list_filters_and_document_roundtrip(ctx, prefix, ref, txn_type, bucket, extra):
    assert requests.get(f"{API}{prefix}", headers=ctx["staff"], params={"status": "bogus"}, timeout=30).status_code == 422
    recs = requests.get(f"{API}{prefix}", headers=ctx["staff"], params={"period_start": FUTURE[0], "status": "current"},
                        timeout=30).json()["records"]
    assert recs and all(x["status"] == "current" and x["resident_name"] for x in recs)
    rid = recs[0]["id"]
    up = requests.post(f"{API}{prefix}/{rid}/document", headers=ctx["staff"], timeout=60,
                       files={"file": ("receipt.txt", b"TEST_FIN receipt", "text/plain")})
    assert up.status_code == 201 and up.json()["document_url"].endswith(f"{rid}/document")
    dl = requests.get(f"{API}{prefix}/{rid}/document", headers=ctx["staff"], timeout=60)
    assert dl.status_code == 200 and dl.content == b"TEST_FIN receipt"
    raw = _db_run(lambda db: db[f"fin_{'rent_roll' if ref == 'rent_roll' else 'program_fees'}"].find_one({"id": rid}))
    assert "document_path" in raw and not any(k in raw for k in ("pdf_b64", "pdf_bytes", "image_data", "content"))
