# Iteration 298: Distributions summary from ...1403 cash ledger + Resident Savings Held liability
import os
import pytest
import requests
from pymongo import MongoClient
from dotenv import load_dotenv

load_dotenv("/app/frontend/.env")
load_dotenv("/app/backend/.env")
BASE_URL = os.environ.get("REACT_APP_BACKEND_URL").rstrip("/")
OP, PETTY = "acct-tea-first-reliance-1403", "acct-petty-cash-clearing"
LEADER = "7e57ead0-0000-4000-8000-00000000a001"


@pytest.fixture(scope="module")
def db():
    return MongoClient(os.environ["MONGO_URL"])[os.environ["DB_NAME"]]


@pytest.fixture(scope="module")
def client():
    s = requests.Session()
    r = s.post(f"{BASE_URL}/api/auth/sign-in", json={"identifier": "qa.sa@theexchangealliance.org", "pin": "246810"})
    if r.status_code != 200:
        pytest.skip(f"login failed {r.status_code}")
    tok = r.json().get("token") or r.json().get("access_token")
    if tok:
        s.headers["Authorization"] = f"Bearer {tok}"
    return s


def _independent(db, year=2026):
    rev = cogs = opx = 0.0
    for x in db.fin_cash_register.find({"account_id": {"$in": [OP, PETTY]}, "archived": {"$ne": True}, "date": {"$regex": f"^{year}-"}}):
        k, a = x["kind"].removesuffix("_reversal"), float(x["amount"])
        if k in {"opening_deposit", "petty_replenish", "imprest_open", "pmc_payout"}:
            continue
        if x["account_id"] == PETTY:
            if k == "cash_back":
                cogs -= a
            continue
        if k in {"payroll_float", "landlord_escrow", "cash_back"}:
            cogs -= a
        elif a > 0 and k != "bill_payment":
            rev += a
        else:
            opx -= a
    return round(rev, 2), round(cogs, 2), round(opx, 2)


# Distributions summary
class TestDistributions:
    def test_summary_values(self, client):
        d = client.get(f"{BASE_URL}/api/finance/distributions/summary").json()
        assert d["revenue"] == 3550.0
        assert d["cogs"] == 2110.0
        assert d["reserve"] == 355.0
        assert d["op_expenses"] == 258.94
        assert d["net_distributable"] == 826.06

    def test_summary_matches_independent_sum(self, client, db):
        d = client.get(f"{BASE_URL}/api/finance/distributions/summary?year=2026").json()
        rev, cogs, opx = _independent(db)
        assert (d["revenue"], d["cogs"], d["op_expenses"]) == (rev, cogs, opx)
        assert d["reserve"] == round(rev * 0.10, 2)
        assert d["net_distributable"] == round(rev - cogs - round(rev * 0.1, 2) - opx, 2)

    def test_other_year_zero(self, client):
        d = client.get(f"{BASE_URL}/api/finance/distributions/summary?year=2024").json()
        assert d["revenue"] == 0 and d["net_distributable"] == 0

    def test_requires_auth(self):
        r = requests.get(f"{BASE_URL}/api/finance/distributions/summary")
        assert r.status_code in (401, 403)


# Resident savings held
class TestResidentSavings:
    def test_values(self, client):
        d = client.get(f"{BASE_URL}/api/fin/cash/resident-savings").json()
        assert d["total"] == 6946.92
        assert d["residents"] == 11
        assert d["account_id"] == OP

    def test_requires_auth(self):
        r = requests.get(f"{BASE_URL}/api/fin/cash/resident-savings")
        assert r.status_code in (401, 403)

    def test_test_resident_excluded(self, client, db):
        before = client.get(f"{BASE_URL}/api/fin/cash/resident-savings").json()["total"]
        db.fin_transactions.insert_one({"id": "TEST-sav-1", "resident_id": LEADER, "bucket": "savings", "direction": "credit", "amount": 10.0, "date": "2026-12-01"})
        try:
            after = client.get(f"{BASE_URL}/api/fin/cash/resident-savings").json()["total"]
            assert after == before
        finally:
            db.fin_transactions.delete_one({"id": "TEST-sav-1"})

    def test_live_update_real_active_resident(self, client, db):
        # temp row on a real active resident, removed immediately
        rid = db.re_residents.find_one({"status": "active", "first_name": "Holly", "last_name": "Marcus"})["id"]
        before = client.get(f"{BASE_URL}/api/fin/cash/resident-savings").json()
        db.fin_transactions.insert_one({"id": "TEST-sav-2", "resident_id": rid, "bucket": "savings", "direction": "credit", "amount": 10.0, "date": "2026-12-01"})
        try:
            after = client.get(f"{BASE_URL}/api/fin/cash/resident-savings").json()
            assert round(after["total"] - before["total"], 2) == 10.0
            assert after["residents"] == before["residents"]
        finally:
            db.fin_transactions.delete_one({"id": "TEST-sav-2"})
        final = client.get(f"{BASE_URL}/api/fin/cash/resident-savings").json()
        assert final["total"] == before["total"]
