"""Finance Engine Round 6 — staff expenses, director credits, fund requests, payroll. Self-cleaning."""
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
TAG = f"TEST_FIN_R6_{uuid.uuid4().hex[:6]}"
STAFF_EMAIL = f"test_fin_r6_{uuid.uuid4().hex[:6]}@example.com"
COLLS = ("fin_staff_expenses", "fin_director_credits", "fin_fund_requests", "fin_payroll")


def _db(fn):
    async def run():
        return await fn(AsyncIOMotorClient(os.environ["MONGO_URL"])[os.environ["DB_NAME"]])
    return asyncio.run(run())


def _login(email, pw):
    r = requests.post(f"{API}/auth/login", json={"email": email, "password": pw}, timeout=30)
    assert r.status_code == 200, r.text
    return {"Authorization": f"Bearer {r.json()['token']}"}


@pytest.fixture(scope="module")
def c():
    sa = _login("william@theexchangealliance.org", os.environ["ADMIN_PASSWORD"])
    u = requests.post(f"{API}/admin/users", headers=sa, timeout=30,
                      json={"email": STAFF_EMAIL, "password": "TestFin#2026", "name": "TEST_FIN Staff"}).json()["user"]
    me = requests.get(f"{API}/auth/me", headers=sa, timeout=30).json()
    res = requests.get(f"{API}/fin/residents", headers=sa, timeout=30).json()["residents"][0]["id"]
    yield {"sa": sa, "staff": _login(STAFF_EMAIL, "TestFin#2026"), "staff_id": u["id"],
           "sa_id": (me.get("user") or me)["id"], "rid": res}

    async def cleanup(db):
        ids = []
        for coll in COLLS:
            q = {"$or": [{"description": {"$regex": TAG}}, {"reason": {"$regex": TAG}}, {"purpose": {"$regex": TAG}},
                         {"notes": {"$regex": TAG}}]}
            ids += [d["id"] async for d in db[coll].find(q, {"id": 1})]
            await db[coll].delete_many(q)
        await db.fin_transactions.delete_many({"reference_id": {"$in": ids}})
        await db.users.delete_many({"email": STAFF_EMAIL})
    _db(cleanup)


def call(c, who, method, path, body=None):
    return getattr(requests, method)(f"{API}{path}", headers=c[who], json=body, timeout=60)


def ledger(c, ref, rid):
    return call(c, "sa", "get", f"/fin/transactions?reference_type={ref}&reference_id={rid}").json()["items"]


def bal(c, bucket):
    return call(c, "sa", "get", f"/fin/residents/{c['rid']}/balances").json()["balances"][bucket]


def hist(rec):
    return [(h["from_status"], h["to_status"]) for h in rec["history"]]


def assert_reversed(rows, n):
    corr = [x for x in rows if x["type"] == "correction"]
    orig = [x for x in rows if x["type"] != "correction"]
    assert len(corr) == len(orig) == n and all(x["voided"] for x in orig)
    assert {x["void_of"] for x in corr} == {x["id"] for x in orig}
    assert all(a["direction"] != b["direction"] for a, b in zip(sorted(orig, key=lambda x: x["id"]),
                                                               sorted(corr, key=lambda x: x["void_of"])))


# ── Staff expenses ──────────────────────────────────────────────────────────

def _expense(c, who="staff", **o):
    return call(c, who, "post", "/fin/staff-expenses", {"expense_date": "2026-06-01", "category": "mileage",
                                                         "description": f"{TAG} trip", "amount": 42.5, **o})


def test_expense_validation_and_scoping(c):
    assert _expense(c, category="bogus").status_code == 422
    assert _expense(c, description=" ").status_code == 422
    mine = _expense(c).json()
    assert mine["staff_id"] == c["staff_id"] and mine["status"] == "draft" and mine["receipt_url"] is None
    forced = _expense(c, staff_id=c["sa_id"]).json()
    assert forced["staff_id"] == c["staff_id"]          # staff can't file for someone else
    sa_rec = _expense(c, "sa").json()
    staff_ids = {x["id"] for x in call(c, "staff", "get", "/fin/staff-expenses").json()["records"]}
    assert mine["id"] in staff_ids and sa_rec["id"] not in staff_ids
    assert call(c, "staff", "get", f"/fin/staff-expenses/{sa_rec['id']}").status_code == 404
    assert sa_rec["id"] in {x["id"] for x in call(c, "sa", "get", "/fin/staff-expenses").json()["records"]}


def test_expense_full_flow_and_void_reversal(c):
    e = _expense(c).json()
    eid = e["id"]
    assert call(c, "sa", "patch", f"/fin/staff-expenses/{eid}/approve", {}).status_code == 409
    assert call(c, "staff", "patch", f"/fin/staff-expenses/{eid}/submit", {}).json()["status"] == "submitted"
    s = call(c, "sa", "get", "/fin/staff-expenses/summary").json()
    assert s["count"] >= 1 and s["amount"] >= 42.5
    assert call(c, "staff", "patch", f"/fin/staff-expenses/{eid}/approve", {}).status_code == 403
    a = call(c, "sa", "patch", f"/fin/staff-expenses/{eid}/approve", {}).json()
    assert a["status"] == "approved" and a["approved_by"]
    r = call(c, "sa", "patch", f"/fin/staff-expenses/{eid}/reimburse", {}).json()
    assert r["status"] == "reimbursed" and r["reimbursed_at"]
    rows = ledger(c, "staff_expense", eid)
    assert len(rows) == 1 and rows[0]["resident_id"] is None and rows[0]["staff_id"] == c["staff_id"]
    assert (rows[0]["type"], rows[0]["bucket"], rows[0]["direction"], rows[0]["amount"]) == ("disbursement", "overhead", "debit", 42.5)
    assert call(c, "sa", "patch", f"/fin/staff-expenses/{eid}/void", {"note": ""}).status_code == 422
    v = call(c, "sa", "patch", f"/fin/staff-expenses/{eid}/void", {"note": f"{TAG} dup"}).json()
    assert v["status"] == "voided" and v["void_reason"]
    assert_reversed(ledger(c, "staff_expense", eid), 1)
    assert hist(v) == [(None, "draft"), ("draft", "submitted"), ("submitted", "approved"), ("approved", "reimbursed"),
                       ("reimbursed", "voided")]
    assert call(c, "sa", "patch", f"/fin/staff-expenses/{eid}/void", {"note": "x"}).status_code == 409


def test_expense_deny_and_receipt(c):
    eid = _expense(c).json()["id"]
    up = requests.post(f"{API}/fin/staff-expenses/{eid}/document", headers=c["staff"], timeout=60,
                       files={"file": ("r.txt", b"receipt-bytes", "text/plain")})
    assert up.status_code == 201 and up.json()["receipt_url"].endswith(f"{eid}/document")
    assert requests.get(f"{API}/fin/staff-expenses/{eid}/document", headers=c["staff"], timeout=60).content == b"receipt-bytes"
    call(c, "staff", "patch", f"/fin/staff-expenses/{eid}/submit", {})
    assert call(c, "sa", "patch", f"/fin/staff-expenses/{eid}/deny", {"note": " "}).status_code == 422
    d = call(c, "sa", "patch", f"/fin/staff-expenses/{eid}/deny", {"note": f"{TAG} no receipt"}).json()
    assert d["status"] == "denied" and d["denial_reason"] and ledger(c, "staff_expense", eid) == []
    raw = _db(lambda db: db.fin_staff_expenses.find_one({"id": eid}))
    assert raw["receipt_url"] and not any(k in raw for k in ("pdf_b64", "pdf_bytes", "image_data", "content"))


# ── Director credits ────────────────────────────────────────────────────────

def _credit(c, who="sa", **o):
    return call(c, who, "post", "/fin/director-credits", {"resident_id": c["rid"], "credit_date": "2026-06-01",
                                                           "bucket": "case_management", "amount": 25, "reason": f"{TAG} bonus", **o})


def test_director_credit_flow(c):
    assert _credit(c, "staff").status_code == 403
    assert call(c, "staff", "get", "/fin/director-credits").status_code == 403
    assert _credit(c, bucket="bogus").status_code == 422
    assert _credit(c, resident_id="nope").status_code == 404
    cr = _credit(c).json()
    assert cr["status"] == "active" and cr["issued_by"] == c["sa_id"]
    s = call(c, "sa", "get", "/fin/director-credits/summary").json()
    assert s["count"] >= 1 and s["amount"] >= 25
    before = bal(c, "program_fee")
    a = call(c, "sa", "patch", f"/fin/director-credits/{cr['id']}/apply", {}).json()
    assert a["status"] == "applied" and a["applied_at"]
    rows = ledger(c, "director_credit", cr["id"])
    assert len(rows) == 1 and (rows[0]["type"], rows[0]["bucket"], rows[0]["direction"]) == ("adjustment", "program_fee", "credit")
    assert round(bal(c, "program_fee") - before, 2) == 25
    assert call(c, "sa", "patch", f"/fin/director-credits/{cr['id']}/apply", {}).status_code == 409
    v = call(c, "sa", "patch", f"/fin/director-credits/{cr['id']}/void", {"note": f"{TAG} error"}).json()
    assert v["status"] == "voided" and round(bal(c, "program_fee") - before, 2) == 0
    assert_reversed(ledger(c, "director_credit", cr["id"]), 1)
    assert hist(v) == [(None, "active"), ("active", "applied"), ("applied", "voided")]
    cr2 = _credit(c).json()
    assert call(c, "sa", "patch", f"/fin/director-credits/{cr2['id']}/void", {"note": f"{TAG} x"}).json()["status"] == "voided"
    assert ledger(c, "director_credit", cr2["id"]) == []


# ── Fund requests ───────────────────────────────────────────────────────────

def _fund(c, who="staff", **o):
    return call(c, who, "post", "/fin/fund-requests", {"resident_id": c["rid"], "request_date": "2026-06-01",
                                                        "purpose": f"{TAG} bus pass", "amount_requested": 60, **o})


def test_fund_request_flow(c):
    assert _fund(c, purpose="").status_code == 422
    f = _fund(c).json()
    fid = f["id"]
    assert f["status"] == "pending"
    sa_f = _fund(c, "sa").json()
    seen = {x["id"] for x in call(c, "staff", "get", "/fin/fund-requests").json()["records"]}
    assert fid in seen and sa_f["id"] not in seen
    s = call(c, "sa", "get", "/fin/fund-requests/summary").json()
    assert s["count"] >= 2 and s["amount"] >= 120
    assert call(c, "staff", "patch", f"/fin/fund-requests/{fid}/approve", {"amount": 40}).status_code == 403
    a = call(c, "sa", "patch", f"/fin/fund-requests/{fid}/approve", {"amount": 40}).json()
    assert a["status"] == "approved" and a["amount_approved"] == 40
    before = bal(c, "checking")
    d = call(c, "sa", "patch", f"/fin/fund-requests/{fid}/disburse", {}).json()
    assert d["status"] == "disbursed" and d["disbursed_at"]
    rows = ledger(c, "fund_request", fid)
    assert len(rows) == 1 and rows[0]["resident_id"] is None and rows[0]["resident_ref"] == c["rid"]
    assert (rows[0]["bucket"], rows[0]["direction"], rows[0]["amount"]) == ("overhead", "debit", 40)
    assert bal(c, "checking") == before
    v = call(c, "sa", "patch", f"/fin/fund-requests/{fid}/void", {"note": f"{TAG} returned"}).json()
    assert v["status"] == "voided"
    assert_reversed(ledger(c, "fund_request", fid), 1)
    assert hist(v) == [(None, "pending"), ("pending", "approved"), ("approved", "disbursed"), ("disbursed", "voided")]
    full = call(c, "sa", "patch", f"/fin/fund-requests/{sa_f['id']}/approve", {}).json()
    assert full["amount_approved"] == 60
    f3 = _fund(c).json()
    assert call(c, "sa", "patch", f"/fin/fund-requests/{f3['id']}/deny", {"note": ""}).status_code == 422
    dn = call(c, "sa", "patch", f"/fin/fund-requests/{f3['id']}/deny", {"note": f"{TAG} no"}).json()
    assert dn["status"] == "denied" and dn["denial_reason"]
    assert call(c, "sa", "patch", f"/fin/fund-requests/{f3['id']}/disburse", {}).status_code == 409


# ── Payroll ─────────────────────────────────────────────────────────────────

def test_payroll_flow(c):
    body = {"period_start": "2026-06-01", "period_end": "2026-06-05", "notes": f"{TAG} run"}
    assert call(c, "staff", "post", "/fin/payroll", body).status_code == 403
    assert call(c, "sa", "post", "/fin/payroll", {**body, "period_start": "2026-07-01"}).status_code == 422
    run = call(c, "sa", "post", "/fin/payroll", body).json()
    pid = run["id"]
    assert run["status"] == "draft" and run["pay_date"] == "2026-06-12" and run["total_gross"] == 0
    assert call(c, "sa", "patch", f"/fin/payroll/{pid}/approve", {}).status_code == 422
    lines = [{"staff_id": c["staff_id"], "role": "Case manager", "hours": 10, "rate": 20, "deductions": 30},
             {"staff_id": c["sa_id"], "role": "Director", "hours": 5, "rate": 40, "deductions": 0}]
    assert call(c, "sa", "patch", f"/fin/payroll/{pid}", {"line_items": [{**lines[0], "deductions": 999}]}).status_code == 422
    assert call(c, "sa", "patch", f"/fin/payroll/{pid}", {"line_items": [{**lines[0], "staff_id": "nope"}]}).status_code == 422
    e = call(c, "sa", "patch", f"/fin/payroll/{pid}", {"line_items": lines, "pay_date": "2026-06-19"}).json()
    assert (e["total_gross"], e["total_net"], e["pay_date"]) == (400, 370, "2026-06-19")
    assert [li["net"] for li in e["line_items"]] == [170, 200]
    a = call(c, "sa", "patch", f"/fin/payroll/{pid}/approve", {}).json()
    assert a["status"] == "approved"
    assert call(c, "sa", "patch", f"/fin/payroll/{pid}", {"notes": "x"}).status_code == 409
    s = call(c, "sa", "get", "/fin/payroll/summary").json()
    assert s["count"] >= 1 and s["amount"] >= 370
    p = call(c, "sa", "patch", f"/fin/payroll/{pid}/pay", {}).json()
    assert p["status"] == "paid" and p["paid_at"]
    rows = ledger(c, "payroll", pid)
    assert sorted(x["amount"] for x in rows) == [200, 200] and all(
        (x["type"], x["bucket"], x["direction"], x["resident_id"]) == ("disbursement", "payroll", "debit", None) for x in rows)
    assert {x["staff_id"] for x in rows} == {c["staff_id"], c["sa_id"]}
    assert call(c, "sa", "patch", f"/fin/payroll/{pid}/void", {"note": ""}).status_code == 422
    v = call(c, "sa", "patch", f"/fin/payroll/{pid}/void", {"note": f"{TAG} rerun"}).json()
    assert v["status"] == "voided"
    assert_reversed(ledger(c, "payroll", pid), 2)
    assert hist(v) == [(None, "draft"), ("draft", "draft"), ("draft", "approved"), ("approved", "paid"), ("paid", "voided")]
