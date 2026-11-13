# Financial Admin card: board math, access control, pay/unpay to cash register, role seed (iter337)
import os
import subprocess
import sys

import pymongo
import pytest
import requests
from dotenv import load_dotenv

load_dotenv("/app/frontend/.env")
load_dotenv("/app/backend/.env")
BASE_URL = os.environ.get("REACT_APP_BACKEND_URL").rstrip("/")
DB = pymongo.MongoClient(os.environ["MONGO_URL"])[os.environ["DB_NAME"]]
FIX = os.path.join(os.path.dirname(__file__), "staff_fixture_iter337.py")


def sign_in(ident, pin):
    r = requests.post(f"{BASE_URL}/api/auth/sign-in", json={"identifier": ident, "pin": pin}, timeout=30)
    assert r.status_code == 200, r.text
    return {"Authorization": f"Bearer {r.json()['token']}"}


@pytest.fixture(scope="module")
def sa():
    return sign_in("qa.sa@theexchangealliance.org", "246810")


@pytest.fixture(scope="module")
def staff_users():
    subprocess.run([sys.executable, FIX, "make"], check=True)
    yield
    subprocess.run([sys.executable, FIX, "rm"], check=True)


@pytest.fixture(scope="module")
def board(sa):
    r = requests.get(f"{BASE_URL}/api/fin/fin-admin", headers=sa, timeout=120)
    assert r.status_code == 200, r.text
    return r.json()


class TestBoard:
    def test_shape(self, board):
        assert board["rate"] == 15 and board["pact"] == 125 and board["can_pay"] is True
        assert len(board["weeks"]) == 12
        for w in board["weeks"]:
            for k in ("week", "paid", "unpaid", "due", "full", "partial", "earned", "potential", "missed", "payout"):
                assert k in w, k

    def test_fridays(self, board):
        from datetime import date
        for w in board["weeks"]:
            assert date.fromisoformat(w["week"]).weekday() == 4

    def test_math(self, board):
        for w in board["weeks"]:
            assert w["due"] == len(w["paid"]) + len(w["unpaid"])
            for x in w["paid"]:
                assert 0 < x["pact"] <= 125
                assert abs(x["earns"] - round(15 * x["pact"] / 125, 2)) < 0.011
            assert abs(w["earned"] - sum(x["earns"] for x in w["paid"])) < 0.011
            assert abs(w["potential"] - 15 * w["due"]) < 0.011
            assert abs(w["missed"] - (w["potential"] - w["earned"])) < 0.011
            assert w["full"] + w["partial"] == len(w["paid"])
            assert not any(x["name"].upper().startswith("TEST") for x in w["paid"] + w["unpaid"])

    def test_n_param(self, sa):
        r = requests.get(f"{BASE_URL}/api/fin/fin-admin?n=2", headers=sa, timeout=60)
        assert r.status_code == 200 and len(r.json()["weeks"]) == 2
        assert requests.get(f"{BASE_URL}/api/fin/fin-admin?n=99", headers=sa, timeout=30).status_code == 422

    def test_unauth(self):
        assert requests.get(f"{BASE_URL}/api/fin/fin-admin", timeout=30).status_code in (401, 403)


class TestRole:
    def test_role_seeded(self, sa):
        r = requests.get(f"{BASE_URL}/api/roles", headers=sa, timeout=30)
        assert r.status_code == 200
        roles = [x for x in r.json()["roles"] if x["title"] == "Financial Admin"]
        assert len(roles) == 1
        assert roles[0]["permissions"] == ["financial_admin"] and roles[0]["cards"] == ["cap_fin_20"]
        assert "financial_admin" in r.json()["catalog"]["staff"]
        assert any(c["id"] == "cap_fin_20" for c in r.json()["cards"])

    def test_plain_staff_403(self, staff_users):
        h = sign_in("test.iter337.plain@theexchangealliance.org", "975310")
        assert requests.get(f"{BASE_URL}/api/fin/fin-admin", headers=h, timeout=60).status_code == 403

    def test_fin_admin_staff(self, staff_users):
        h = sign_in("test.iter337.finadmin@theexchangealliance.org", "975310")
        r = requests.get(f"{BASE_URL}/api/fin/fin-admin", headers=h, timeout=120)
        assert r.status_code == 200, r.text
        assert r.json()["can_pay"] is False
        me = requests.get(f"{BASE_URL}/api/auth/me", headers=h, timeout=30).json()
        u = me.get("user", me)
        assert "financial_admin" in (u.get("staff_permissions") or [])
        assert "cap_fin_20" in (u.get("visible_cards") or []), u.get("visible_cards")
        # pay/unpay blocked
        wk = r.json()["weeks"][0]["week"]
        assert requests.post(f"{BASE_URL}/api/fin/fin-admin/pay", headers=h, json={"week": wk}, timeout=30).status_code == 403
        assert requests.post(f"{BASE_URL}/api/fin/fin-admin/unpay", headers=h, json={"week": wk, "note": "hello world"}, timeout=30).status_code == 403


class TestPay:
    def test_pay_flow(self, sa, board):
        w = next((x for x in board["weeks"] if x["earned"] > 0 and not x["payout"]), None)
        if not w:
            pytest.skip("no earned unpaid week")
        wk = w["week"]
        pid = None
        try:
            r = requests.post(f"{BASE_URL}/api/fin/fin-admin/pay", headers=sa, json={"week": wk, "account": "petty", "note": "TEST_iter337"}, timeout=120)
            assert r.status_code == 200, r.text
            d = r.json()
            pid = d["id"]
            assert d["amount"] == w["earned"] and d["account"] == "petty" and d["residents"] == len(w["paid"])
            row = DB.fin_cash_register.find_one({"kind": "fin_admin_pay", "ref": pid}, {"_id": 0})
            assert row, "no register row"
            assert abs(row["amount"] + w["earned"]) < 0.011
            assert row["account_id"] == "acct-petty-cash-clearing"
            # duplicate
            r2 = requests.post(f"{BASE_URL}/api/fin/fin-admin/pay", headers=sa, json={"week": wk, "account": "bank"}, timeout=120)
            assert r2.status_code == 409
            # board shows payout
            b = requests.get(f"{BASE_URL}/api/fin/fin-admin", headers=sa, timeout=120).json()
            assert next(x for x in b["weeks"] if x["week"] == wk)["payout"]["id"] == pid
            # unpay short note
            assert requests.post(f"{BASE_URL}/api/fin/fin-admin/unpay", headers=sa, json={"week": wk, "note": "ab 12"}, timeout=30).status_code == 422
            r3 = requests.post(f"{BASE_URL}/api/fin/fin-admin/unpay", headers=sa, json={"week": wk, "note": "TEST undo iter337"}, timeout=60)
            assert r3.status_code == 200
            rev = DB.fin_cash_register.find_one({"kind": "fin_admin_pay_reversal", "ref": pid}, {"_id": 0})
            assert rev and abs(rev["amount"] - w["earned"]) < 0.011, rev
            assert DB.fin_fin_admin_payouts.find_one({"id": pid})["voided"] is True
            assert requests.post(f"{BASE_URL}/api/fin/fin-admin/unpay", headers=sa, json={"week": wk, "note": "again please"}, timeout=30).status_code == 404
            # bank account path
            r4 = requests.post(f"{BASE_URL}/api/fin/fin-admin/pay", headers=sa, json={"week": wk, "account": "bank"}, timeout=120)
            assert r4.status_code == 200
            pid2 = r4.json()["id"]
            row2 = DB.fin_cash_register.find_one({"kind": "fin_admin_pay", "ref": pid2}, {"_id": 0})
            assert row2["account_id"] == "acct-tea-first-reliance-1403"
            requests.post(f"{BASE_URL}/api/fin/fin-admin/unpay", headers=sa, json={"week": wk, "note": "TEST undo bank"}, timeout=60)
        finally:
            ids = [p["id"] for p in DB.fin_fin_admin_payouts.find({"week": wk, "$or": [{"note": "TEST_iter337"}, {"void_note": {"$regex": "^TEST undo"}}]}, {"id": 1})]
            if pid:
                ids.append(pid)
            DB.fin_cash_register.delete_many({"kind": {"$in": ["fin_admin_pay", "fin_admin_pay_reversal"]}, "ref": {"$in": ids}})
            DB.fin_fin_admin_payouts.delete_many({"id": {"$in": ids}})

    def test_bad_week(self, sa):
        r = requests.post(f"{BASE_URL}/api/fin/fin-admin/pay", headers=sa, json={"week": "2020-01-03"}, timeout=120)
        assert r.status_code == 422
        assert requests.post(f"{BASE_URL}/api/fin/fin-admin/pay", headers=sa, json={"week": "2020-01-03", "account": "cash"}, timeout=30).status_code == 422
