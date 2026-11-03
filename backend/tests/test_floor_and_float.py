# Iteration 299: (A) 35% safety-floor weeks owe exactly 35% (no shortfall / LOC); (B) payday float posts to Petty Cash Clearing.
import os
import asyncio
import uuid
import pytest
import requests
from dotenv import load_dotenv

load_dotenv("/app/frontend/.env")
load_dotenv("/app/backend/.env")
BASE_URL = os.environ.get("REACT_APP_BACKEND_URL").rstrip("/")
KELSEA = "337a37cc-17aa-4dcb-a3ec-31d0059af512"  # real resident — READ ONLY
LEADER = "7e57ead0-0000-4000-8000-00000000a001"   # TEST_Leader QA
PETTY, OPER = "acct-petty-cash-clearing", "acct-tea-first-reliance-1403"


@pytest.fixture(scope="module")
def s():
    x = requests.Session()
    r = x.post(f"{BASE_URL}/api/auth/sign-in", json={"identifier": "qa.sa@theexchangealliance.org", "pin": "246810"})
    if r.status_code != 200:
        pytest.skip("SA sign-in failed")
    x.headers["Authorization"] = f"Bearer {r.json()['token']}"
    return x


def _db():
    from motor.motor_asyncio import AsyncIOMotorClient
    return AsyncIOMotorClient(os.environ["MONGO_URL"])[os.environ["DB_NAME"]]


def _run(coro):
    return asyncio.get_event_loop().run_until_complete(coro) if False else asyncio.run(coro)


# (A) Kelsea floor week (read-only)
class TestKelseaFloor:
    def test_floor_week_values(self, s):
        d = s.get(f"{BASE_URL}/api/fin/flow/dues/{KELSEA}").json()
        w = next(x for x in d["weeks_detail"] if x["week_ending"] == "2026-11-06")
        assert w["floor"] is True
        assert w["rent_due"] == 86.45 and w["cm_due"] == 86.45
        assert w["week_rent_owed"] == 0 and w["week_cm_owed"] == 0
        assert d["line_of_credit"] == 1200.0

    def test_standard_weeks_still_full(self, s):
        d = s.get(f"{BASE_URL}/api/fin/flow/dues/{KELSEA}").json()
        std = [x for x in d["weeks_detail"] if not x["floor"] and x["due"]]
        assert std and all(x["rent_due"] == 175 and x["cm_due"] == 125 for x in std)

    def test_board_period(self, s):
        d = s.get(f"{BASE_URL}/api/fin/flow/dues", params={"month": "2026-11"}).json()
        k = next(r for r in d["residents"] if r["id"] == KELSEA)
        p = k["period"]
        assert p["rent_due"] == 86.45 and p["cm_due"] == 86.45
        assert p["rent_short"] == 0 and p["cm_short"] == 0 and p["late"] is False


# (A) Simulated floor paycheck on TEST_Leader, then void
class TestLeaderFloorSim:
    def test_floor_paycheck_then_void(self, s):
        before = _run(_bal())
        pe = "2026-11-03"
        r = s.post(f"{BASE_URL}/api/fin/paychecks", json={"resident_id": LEADER, "pay_period_start": "2026-10-28", "pay_period_end": pe,
                   "employer": "TEST_floor_sim", "source": "outside_income", "gross_amount": 300, "notes": "TEST floor sim",
                   "order_note": "QA test floor simulation", "client_token": f"TEST-{uuid.uuid4()}",
                   "split": {"tithe": 0, "rent": 105, "case_management": 105, "savings": 0, "checking": 90}})
        assert r.status_code == 201, r.text
        pid = r.json()["id"]
        try:
            v = s.patch(f"{BASE_URL}/api/fin/paychecks/{pid}/verify", json={"note": "QA test floor simulation"})
            assert v.status_code == 200, v.text
            d = s.get(f"{BASE_URL}/api/fin/flow/dues/{LEADER}").json()
            w = next(x for x in d["weeks_detail"] if x["week_ending"] == "2026-11-06")
            print("LEADER week", {k: w[k] for k in ("floor", "rent_due", "cm_due", "week_rent_owed", "week_cm_owed", "rent_paid", "rent_pending", "cm_paid", "cm_pending")})
            assert w["floor"] is True and w["rent_due"] == 105 and w["cm_due"] == 105
            assert w["week_rent_owed"] == 0 and w["week_cm_owed"] == 0
            regs = _run(_regs(pid))
            print("register rows", regs)
        finally:
            vo = s.post(f"{BASE_URL}/api/fin/paychecks/{pid}/void-posted", json={"notes": "QA test cleanup void"})
            print("void", vo.status_code)
            _run(_cleanup(pid, before))
        assert vo.status_code == 200, vo.text


async def _bal():
    db = _db()
    return {a: (await db.bank_accounts.find_one({"id": a}, {"_id": 0, "balance": 1}))["balance"] for a in (PETTY, OPER)}


async def _regs(ref):
    db = _db()
    return [(x["account_id"], x["kind"], x["amount"]) async for x in db.fin_cash_register.find({"ref": ref}, {"_id": 0})]


async def _cleanup(ref, before):
    db = _db()
    await db.fin_cash_register.delete_many({"ref": ref})
    for a, b in before.items():
        await db.bank_accounts.update_one({"id": a}, {"$set": {"balance": b}})


# (B) payroll_float posts to Petty, not 1403; void reverses on Petty
class TestPayrollFloat:
    def test_float_on_petty(self):
        import sys
        sys.path.insert(0, "/app/backend")
        from finance_engine.cash_ledger import on_paycheck_verified, on_paycheck_voided

        async def go():
            db = _db()
            before = await _bal()
            pid = f"TEST-pc-{uuid.uuid4()}"
            pc = {"id": pid, "resident_id": LEADER, "gross_amount": 300.0, "invoice_id": "TEST-inv", "employer": "TEST_float",
                  "pay_period_start": "2026-10-26", "pay_period_end": "2026-10-30", "split": {"checking": 80, "tithe": 10, "rent": 105, "case_management": 105},
                  "verified_at": "2026-11-03T15:00:00+00:00"}
            try:
                await on_paycheck_verified(db, pc, "qa.sa@theexchangealliance.org")
                rows = await _regs(pid)
                mid = await _bal()
                await on_paycheck_voided(db, pid, "qa.sa@theexchangealliance.org", "TEST")
                rows2 = await _regs(pid)
                after = await _bal()
                return before, rows, mid, rows2, after
            finally:
                await _cleanup(pid, before)
        before, rows, mid, rows2, after = asyncio.run(go())
        print(before, rows, mid, rows2, after)
        assert rows == [(PETTY, "payroll_float", -90.0)]
        assert round(mid[PETTY] - before[PETTY], 2) == -90.0 and mid[OPER] == before[OPER]
        assert (PETTY, "payroll_float_reversal", 90.0) in rows2 and all(a == PETTY for a, _, _ in rows2)
        assert after == before
        assert asyncio.run(_bal()) == before


# (B) Distributions summary counts payroll_float on Petty as COGS
class TestDistributionsFloat:
    def test_cogs_includes_petty_float(self, s):
        import sys
        sys.path.insert(0, "/app/backend")
        from finance_engine.cash_ledger import on_paycheck_verified
        c0 = s.get(f"{BASE_URL}/api/finance/distributions/summary", params={"year": 2026}).json()
        pid = f"TEST-pc-{uuid.uuid4()}"
        before = asyncio.run(_bal())
        pc = {"id": pid, "resident_id": LEADER, "gross_amount": 300.0, "invoice_id": "TEST-inv", "employer": "TEST_float",
              "pay_period_start": "2026-10-26", "pay_period_end": "2026-10-30", "split": {"checking": 90}, "verified_at": "2026-11-03T15:00:00+00:00"}
        try:
            asyncio.run(on_paycheck_verified(_db(), pc, "qa"))
            c1 = s.get(f"{BASE_URL}/api/finance/distributions/summary", params={"year": 2026}).json()
        finally:
            asyncio.run(_cleanup(pid, before))
        print(c0.get("cogs"), c1.get("cogs"))
        key = "cogs" if "cogs" in c0 else next(k for k in c0 if "cogs" in k.lower())
        assert round(c1[key] - c0[key], 2) == 90.0
        assert c1.get("revenue") == c0.get("revenue")
