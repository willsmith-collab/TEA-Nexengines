# Life Pass PIN sign-in: /api/lp/auth/login-pin + staff PIN management /api/re/residents/{rid}/lifepass-pin
import os

import pytest
import requests
from pymongo import MongoClient

BASE_URL = os.environ.get("REACT_APP_BACKEND_URL").rstrip("/")
API = f"{BASE_URL}/api"
RID = "11c36e04-c603-4f0b-81af-df5f81f1f002"
MAGIC = "rp_pksgUYSECFgdKS1StcYGTg_qXGGrKxnSXKLvIbTIXLE"
PHONE, PIN = "8435550199", "482913"
QA_EMAIL = "qa.sa@theexchangealliance.org"

mongo = MongoClient(os.environ.get("MONGO_URL", "mongodb://localhost:27017"))["test_database"]


def login(ident, pin):
    return requests.post(f"{API}/lp/auth/login-pin", json={"identifier": ident, "pin": pin})


@pytest.fixture(scope="session")
def H():
    r = requests.post(f"{API}/auth/login", json={"email": QA_EMAIL, "password": "QaSuper2026!x"})
    if r.status_code != 200:
        pytest.skip(f"login failed {r.status_code}")
    return {"Authorization": f"Bearer {r.json()['token']}"}


@pytest.fixture(scope="session", autouse=True)
def restore(H):
    yield
    r = requests.post(f"{API}/re/residents/{RID}/lifepass-pin", headers=H, json={"pin": PIN, "phone": PHONE})
    assert r.status_code == 200, r.text


@pytest.fixture(scope="session")
def resB(H):
    r = requests.post(f"{API}/re/residents", headers=H, json={"first_name": "TEST_PIN", "last_name": "Bravo"})
    assert r.status_code in (200, 201), r.text
    rid = r.json().get("id") or r.json().get("resident", {}).get("id")
    yield rid
    mongo.re_residents.delete_one({"id": rid})


# ---------- Resident login ----------
class TestResidentLogin:
    def test_reset_pin_first(self, H):
        r = requests.post(f"{API}/re/residents/{RID}/lifepass-pin", headers=H, json={"pin": PIN, "phone": PHONE})
        assert r.status_code == 200, r.text
        d = r.json()
        assert d["has_pin"] and d["has_phone"] and d["phone_last4"] == "0199" and d["locked_until"] is None

    @pytest.mark.parametrize("ident", ["843-555-0199", "(843) 555-0199", "+18435550199", "8435550199"])
    def test_formats_ok(self, ident):
        r = login(ident, PIN)
        assert r.status_code == 200, r.text
        d = r.json()
        assert d["kind"] == "resident" and d["token"].startswith("rp_") and d["resident"]["id"] == RID
        me = requests.get(f"{API}/lp/portal/resident/me", params={"token": d["token"]})
        assert me.status_code == 200, me.text

    def test_new_login_revokes_previous_pin_session(self):
        t1 = login(PHONE, PIN).json()["token"]
        t2 = login(PHONE, PIN).json()["token"]
        assert requests.get(f"{API}/lp/portal/resident/me", params={"token": t1}).status_code == 401
        assert requests.get(f"{API}/lp/portal/resident/me", params={"token": t2}).status_code == 200

    def test_bad_phone_422(self):
        assert login("12", PIN).status_code == 422

    def test_unknown_phone_401(self):
        assert login("8435559876", PIN).status_code == 401

    def test_magic_link_still_valid(self):
        assert requests.get(f"{API}/lp/portal/resident/me", params={"token": MAGIC}).status_code == 200

    def test_lockout(self, H):
        for _ in range(5):
            r = login(PHONE, "000000")
            assert r.status_code == 401
            assert r.json()["detail"] == "That phone number and PIN don't match"
        r = login(PHONE, PIN)
        assert r.status_code == 423, r.text
        st = requests.get(f"{API}/re/residents/{RID}/lifepass-pin", headers=H).json()
        assert st["locked_until"]
        # malformed PIN while locked -> still 423
        assert login(PHONE, "12").status_code == 423
        # staff reset unlocks
        r = requests.post(f"{API}/re/residents/{RID}/lifepass-pin", headers=H, json={"pin": PIN})
        assert r.status_code == 200 and r.json()["locked_until"] is None
        assert login(PHONE, PIN).status_code == 200


# ---------- Staff management ----------
class TestStaffManage:
    def test_requires_auth(self):
        assert requests.get(f"{API}/re/residents/{RID}/lifepass-pin").status_code == 401

    @pytest.mark.parametrize("pin", ["12345", "1234567", "abcdef", ""])
    def test_bad_pin_422(self, H, pin):
        assert requests.post(f"{API}/re/residents/{RID}/lifepass-pin", headers=H, json={"pin": pin}).status_code == 422

    def test_no_phone_422(self, H, resB):
        r = requests.post(f"{API}/re/residents/{resB}/lifepass-pin", headers=H, json={"pin": "111222"})
        assert r.status_code == 422, r.text

    def test_dup_phone_409(self, H, resB):
        r = requests.post(f"{API}/re/residents/{resB}/lifepass-pin", headers=H, json={"pin": "111222", "phone": "(843) 555-0199"})
        assert r.status_code == 409, r.text

    def test_reset_revokes_pin_session_keeps_magic(self, H):
        t = login(PHONE, PIN).json()["token"]
        r = requests.post(f"{API}/re/residents/{RID}/lifepass-pin", headers=H, json={"pin": "246810"})
        assert r.status_code == 200
        assert requests.get(f"{API}/lp/portal/resident/me", params={"token": t}).status_code == 401
        assert requests.get(f"{API}/lp/portal/resident/me", params={"token": MAGIC}).status_code == 200
        assert login(PHONE, PIN).status_code == 401
        assert login(PHONE, "246810").status_code == 200

    def test_portal_token_status_ignores_pin_sessions(self, H):
        login(PHONE, "246810")
        r = requests.get(f"{API}/re/residents/{RID}/portal-token", headers=H)
        assert r.status_code == 200, r.text
        print("portal-token status:", r.json())
        body = str(r.json())
        assert "pin_login" not in body

    def test_no_hash_leak(self, H):
        d = requests.get(f"{API}/re/residents/{RID}", headers=H).json()
        s = str(d)
        assert "pin_hash" not in s and "mobile_phone_hash" not in s and "mobile_phone_enc" not in s
        lst = requests.get(f"{API}/re/residents", headers=H).json()
        s = str(lst)
        assert "pin_hash" not in s and "mobile_phone_hash" not in s

    def test_delete_pin(self, H):
        t = login(PHONE, "246810").json()["token"]
        r = requests.delete(f"{API}/re/residents/{RID}/lifepass-pin", headers=H)
        assert r.status_code == 200 and r.json()["has_pin"] is False and r.json()["has_phone"] is True
        assert login(PHONE, "246810").status_code == 401
        assert requests.get(f"{API}/lp/portal/resident/me", params={"token": t}).status_code == 401
        mongo.lp_pin_attempts.delete_many({"key": {"$regex": "^phone:"}, "count": {"$lt": 5}})


# ---------- Staff PIN login ----------
class TestStaffLogin:
    def test_staff_email_pin(self, H):
        assert requests.post(f"{API}/auth/pin/set", headers=H, json={"pin": "135790"}).status_code == 200
        try:
            r = login(QA_EMAIL.upper(), "135790")
            assert r.status_code == 200, r.text
            d = r.json()
            assert d["kind"] == "staff" and d["user"]["email"] == QA_EMAIL
            assert "pin_hash" not in d["user"] and "password_hash" not in d["user"]
            me = requests.get(f"{API}/auth/me", headers={"Authorization": f"Bearer {d['token']}"})
            assert me.status_code == 200
            assert login(QA_EMAIL, "000000").status_code == 401
        finally:
            requests.delete(f"{API}/auth/pin", headers=H)
            mongo.lp_pin_attempts.delete_one({"key": f"email:{QA_EMAIL}"})
        assert login(QA_EMAIL, "135790").status_code == 401
        mongo.lp_pin_attempts.delete_one({"key": f"email:{QA_EMAIL}"})
