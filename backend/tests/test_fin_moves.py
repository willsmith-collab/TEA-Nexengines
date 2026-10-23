# Resident Financial page "Move money" — POST /api/fin/moves/{rid} (transfer, loan_repay, loan_add, withdraw, pay_for), validation, permissions, Finance Report Money Out
import asyncio
import hashlib
import os
import sys
from datetime import date, datetime, timedelta, timezone

import pymongo
import pytest
import requests

sys.path.insert(0, "/app/backend")
BASE_URL = os.environ.get("REACT_APP_BACKEND_URL").rstrip("/")
API = f"{BASE_URL}/api"
mdb = pymongo.MongoClient(os.environ["MONGO_URL"])[os.environ["DB_NAME"]]
RID = "ab858666-bdfe-4aba-bad9-601994d201ba"  # James Shaw
STAFF_EMAIL = "test_move_money_staff@example.com"
MONTH = date.today().strftime("%Y-%m")


def _sign(ident, pin):
    r = requests.post(f"{API}/auth/sign-in", json={"identifier": ident, "pin": pin})
    if r.status_code != 200:
        pytest.skip(f"sign-in {ident} failed {r.status_code} {r.text[:200]}")
    s = requests.Session()
    s.headers["Authorization"] = f"Bearer {r.json().get('token') or r.json().get('access_token')}"
    return s


def _cleanup():
    n1 = mdb.fin_transactions.delete_many({"resident_id": RID, "reason": {"$regex": "^TEST_"}}).deleted_count
    n2 = mdb.fin_program_spend.delete_many({"description": {"$regex": "TEST_"}}).deleted_count
    from motor.motor_asyncio import AsyncIOMotorClient
    from finance_engine.row_admin import rebuild_balances

    async def go():
        c = AsyncIOMotorClient(os.environ["MONGO_URL"])
        await rebuild_balances(c[os.environ["DB_NAME"]], RID)
        c.close()
    asyncio.run(go())
    return n1, n2


@pytest.fixture(scope="module")
def sa():
    _cleanup()
    s = _sign("qa.sa@theexchangealliance.org", "246810")
    yield s
    print("cleanup", _cleanup())


@pytest.fixture(scope="module")
def staff(sa):
    mdb.users.delete_many({"email": STAFF_EMAIL})
    r = sa.post(f"{API}/console/users", json={"name": "TEST MoveStaff", "email": STAFF_EMAIL, "role": "staff", "staff_permissions": ["case_manager"], "send_email": False})
    assert r.status_code in (200, 201), r.text[:300]
    ts = datetime.now(timezone.utc)
    mdb.auth_pin_codes.update_one({"email": STAFF_EMAIL}, {"$set": {"code_hash": hashlib.sha256(b"123456").hexdigest(), "tries": 0, "sent_at": (ts - timedelta(minutes=5)).isoformat(),
                                                                     "expires_at": (ts + timedelta(minutes=10)).isoformat()}}, upsert=True)
    v = requests.post(f"{API}/auth/pin-code/verify", json={"email": STAFF_EMAIL, "code": "123456", "pin": "135790"})
    assert v.status_code == 200, v.text[:300]
    s = _sign(STAFF_EMAIL, "135790")
    yield s
    mdb.users.delete_many({"email": STAFF_EMAIL})


def _balances():
    out = {}
    for x in mdb.fin_transactions.find({"resident_id": RID, "excluded_from_balance": {"$ne": True}}, {"bucket": 1, "amount": 1, "direction": 1}):
        out[x["bucket"]] = out.get(x["bucket"], 0) + (x["amount"] if x["direction"] == "credit" else -x["amount"])
    return {k: round(v, 2) for k, v in out.items()}


def _mv(s, **b):
    return s.post(f"{API}/fin/moves/{RID}", json=b)


def _out(s):
    r = s.get(f"{API}/fin/flow", params={"month": MONTH})
    assert r.status_code == 200, r.text[:300]
    sm = r.json()["summary"]
    return sm["out"], {x["key"]: x["amount"] for x in sm.get("out_parts", [])}


class TestMoves:
    def test_perm_listed(self, sa):
        from resident_engine.access import STAFF_PERMS
        assert "move_money" in STAFF_PERMS

    def test_transfer(self, sa):
        b0 = _balances()
        r = _mv(sa, kind="transfer", amount=1.25, note="TEST_transfer", from_bucket="checking", to_bucket="savings")
        assert r.status_code == 201, r.text
        d = r.json()
        assert len(d["rows"]) == 2 and all(x["type"] == "transfer" for x in d["rows"])
        assert d["balances"]["checking"] == pytest.approx(b0.get("checking", 0) - 1.25, abs=0.01)
        assert d["balances"]["savings"] == pytest.approx(b0.get("savings", 0) + 1.25, abs=0.01)

    def test_transfer_same_bucket(self, sa):
        assert _mv(sa, kind="transfer", amount=1, note="TEST_x", from_bucket="checking", to_bucket="checking").status_code == 422

    def test_loan_repay_and_over(self, sa):
        b0 = _balances()
        owed = -b0.get("loan", 0)
        r = _mv(sa, kind="loan_repay", amount=2, note="TEST_repay", from_bucket="checking")
        assert r.status_code == 201, r.text
        assert [x["type"] for x in r.json()["rows"]] == ["transfer", "loan_repaid"]
        assert r.json()["balances"]["loan"] == pytest.approx(b0["loan"] + 2, abs=0.01)
        r2 = _mv(sa, kind="loan_repay", amount=round(owed + 50, 2), note="TEST_over", from_bucket="savings")
        assert r2.status_code == 422

    def test_loan_add(self, sa):
        b0 = _balances()
        r = _mv(sa, kind="loan_add", amount=3, note="TEST_add")
        assert r.status_code == 201, r.text
        assert r.json()["rows"][0]["type"] == "loan_taken"
        assert r.json()["balances"]["loan"] == pytest.approx(b0["loan"] - 3, abs=0.01)

    def test_withdraw_counts_payouts(self, sa):
        out0, p0 = _out(sa)
        r = _mv(sa, kind="withdraw", amount=4, note="TEST_withdraw", from_bucket="checking")
        assert r.status_code == 201, r.text
        sp = mdb.fin_program_spend.find_one({"txn_id": r.json()["rows"][0]["id"]})
        assert sp and sp["resident_move"] == "withdraw" and sp["amount"] == 4
        out1, p1 = _out(sa)
        print("withdraw out", out0, out1, p0, p1)
        assert out1 - out0 == pytest.approx(4, abs=0.01)
        assert p1.get("payouts", 0) - p0.get("payouts", 0) == pytest.approx(4, abs=0.01)

    def test_withdraw_bad_source(self, sa):
        assert _mv(sa, kind="withdraw", amount=1, note="TEST_x", from_bucket="escrow").status_code == 422

    def test_pay_for_counts_program(self, sa):
        out0, p0 = _out(sa)
        r = _mv(sa, kind="pay_for", amount=5, note="TEST_payfor", from_bucket="loan", payee="TEST_TMobile", category="Phone bill")
        assert r.status_code == 201, r.text
        sp = mdb.fin_program_spend.find_one({"txn_id": r.json()["rows"][0]["id"]})
        assert sp["category"] == "Paid for resident · Phone bill" and sp["from_to"] == "TEST_TMobile"
        out1, p1 = _out(sa)
        print("payfor out", out0, out1, p0, p1)
        assert out1 - out0 == pytest.approx(5, abs=0.01)
        assert p1.get("program", 0) - p0.get("program", 0) == pytest.approx(5, abs=0.01)

    def test_recap_ok(self, sa):
        r = sa.get(f"{API}/fin/recap", params={"month": MONTH})
        assert r.status_code == 200, r.text[:200]

    def test_insufficient(self, sa):
        assert _mv(sa, kind="transfer", amount=99999999, note="TEST_x", from_bucket="checking", to_bucket="savings").status_code == 422

    def test_empty_note(self, sa):
        assert _mv(sa, kind="loan_add", amount=1, note="   ").status_code == 422

    def test_pay_for_no_payee(self, sa):
        assert _mv(sa, kind="pay_for", amount=1, note="TEST_x", from_bucket="checking", payee=" ").status_code == 422

    def test_zero_amount(self, sa):
        assert _mv(sa, kind="loan_add", amount=0, note="TEST_x").status_code == 422

    def test_unknown_resident(self, sa):
        assert sa.post(f"{API}/fin/moves/nope-xyz", json={"kind": "loan_add", "amount": 1, "note": "TEST_x"}).status_code == 404

    def test_partner_forbidden(self, sa):
        p = _sign("qa.partner@theexchangealliance.org", "123456")
        assert _mv(p, kind="loan_add", amount=1, note="TEST_x").status_code == 403

    def test_staff_without_then_with(self, staff):
        assert _mv(staff, kind="loan_add", amount=1, note="TEST_staff_no").status_code == 403
        mdb.users.update_one({"email": STAFF_EMAIL}, {"$set": {"staff_permissions": ["case_manager", "move_money"]}})
        r = _mv(staff, kind="loan_add", amount=1, note="TEST_staff_yes")
        assert r.status_code == 201, r.text
