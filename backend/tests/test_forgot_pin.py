# Forgot PIN: /api/lp/auth/forgot-pin + staff reset-request list/dismiss + PIN set closes requests
import os
import uuid

import bcrypt
import pytest
import requests
from pymongo import MongoClient

BASE_URL = os.environ.get("REACT_APP_BACKEND_URL").rstrip("/")
API = f"{BASE_URL}/api"
RID = "11c36e04-c603-4f0b-81af-df5f81f1f002"
PHONE, PIN = "8435550199", "482913"
PHONE_B = "8435550177"
QA_EMAIL = "qa.sa@theexchangealliance.org"
MSG = "Request sent. If that number is on file, your case manager will set a new PIN and let you know."

mongo = MongoClient(os.environ.get("MONGO_URL", "mongodb://localhost:27017"))["test_database"]
RESETS = mongo.lp_pin_reset_requests


def forgot(ident):
    return requests.post(f"{API}/lp/auth/forgot-pin", json={"identifier": ident})


def _mk_user(perms):
    uid = f"TEST_{uuid.uuid4().hex[:8]}"
    email = f"test_{uid.lower()}@example.com"
    mongo.users.insert_one({"id": uid, "email": email, "name": f"TEST {uid}", "role": "staff", "staff_permissions": perms,
                            "password_hash": bcrypt.hashpw(b"TestPass#2026", bcrypt.gensalt()).decode(), "status": "active"})
    r = requests.post(f"{API}/auth/login", json={"email": email, "password": "TestPass#2026"})
    assert r.status_code == 200, r.text
    return uid, {"Authorization": f"Bearer {r.json()['token']}"}


@pytest.fixture(scope="module")
def H():
    r = requests.post(f"{API}/auth/login", json={"email": QA_EMAIL, "password": "QaSuper2026!x"})
    if r.status_code != 200:
        pytest.skip(f"login failed {r.status_code}")
    return {"Authorization": f"Bearer {r.json()['token']}"}


@pytest.fixture(scope="module", autouse=True)
def cleanup(H):
    RESETS.delete_many({"resident_id": RID})
    yield
    RESETS.delete_many({"resident_id": RID})
    RESETS.delete_many({"resident_name": {"$regex": "^TEST_"}})
    r = requests.post(f"{API}/re/residents/{RID}/lifepass-pin", headers=H, json={"pin": PIN, "phone": PHONE})
    assert r.status_code == 200, r.text


@pytest.fixture(scope="module")
def cm():
    uid, h = _mk_user(["case_manager"])
    yield uid, h
    mongo.users.delete_one({"id": uid})


@pytest.fixture(scope="module")
def noncm():
    uid, h = _mk_user([])
    yield uid, h
    mongo.users.delete_one({"id": uid})


@pytest.fixture(scope="module")
def resB(H, cm):
    r = requests.post(f"{API}/re/residents", headers=H, json={"first_name": "TEST_FPIN", "last_name": "Bravo"})
    assert r.status_code in (200, 201), r.text
    rid = r.json().get("id") or r.json().get("resident", {}).get("id")
    mongo.re_residents.update_one({"id": rid}, {"$set": {"case_manager_id": cm[0], "status": "active"}})
    r = requests.post(f"{API}/re/residents/{rid}/lifepass-pin", headers=H, json={"pin": "111222", "phone": PHONE_B})
    assert r.status_code == 200, r.text
    yield rid
    RESETS.delete_many({"resident_id": rid})
    mongo.re_residents.delete_one({"id": rid})


class TestForgotPublic:
    def test_known_same_message(self):
        r = forgot(PHONE)
        assert r.status_code == 200, r.text
        assert r.json() == {"ok": True, "message": MSG}
        docs = list(RESETS.find({"resident_id": RID, "status": "open"}))
        assert len(docs) == 1
        d = docs[0]
        assert d["phone_last4"] == "0199" and d["texted"] is False and "TEST_LP" in d["resident_name"]

    def test_repeat_no_duplicate(self):
        for f in ("(843) 555-0199", "+18435550199"):
            r = forgot(f)
            assert r.status_code == 200 and r.json()["message"] == MSG
        assert RESETS.count_documents({"resident_id": RID, "status": "open"}) == 1

    def test_unknown_same_message(self):
        before = RESETS.count_documents({})
        r = forgot("8435559876")
        assert r.status_code == 200 and r.json() == {"ok": True, "message": MSG}
        assert RESETS.count_documents({}) == before

    @pytest.mark.parametrize("bad", ["12", "", "abc"])
    def test_bad_format_422(self, bad):
        assert forgot(bad).status_code == 422


class TestStaffList:
    def test_requires_auth(self):
        assert requests.get(f"{API}/re/pin-reset-requests").status_code == 401

    def test_noncm_403(self, noncm):
        assert requests.get(f"{API}/re/pin-reset-requests", headers=noncm[1]).status_code == 403
        assert requests.post(f"{API}/re/pin-reset-requests/x/dismiss", headers=noncm[1]).status_code == 403

    def test_sa_sees_and_status_shows(self, H):
        r = requests.get(f"{API}/re/pin-reset-requests", headers=H)
        assert r.status_code == 200, r.text
        d = r.json()
        assert isinstance(d["requests"], list) and d["open"] == len(d["requests"])
        mine = [x for x in d["requests"] if x["resident_id"] == RID]
        assert len(mine) == 1 and "_id" not in mine[0]
        st = requests.get(f"{API}/re/residents/{RID}/lifepass-pin", headers=H).json()
        assert st["reset_requested_at"] == mine[0]["created_at"]

    def test_cm_scope(self, H, cm, resB):
        r = forgot(PHONE_B)
        assert r.status_code == 200
        doc = RESETS.find_one({"resident_id": resB, "status": "open"})
        assert doc and doc["case_manager_id"] == cm[0] and doc["texted"] is False
        rows = requests.get(f"{API}/re/pin-reset-requests", headers=cm[1]).json()["requests"]
        ids = {x["resident_id"] for x in rows}
        assert ids == {resB}, ids
        # CM can't dismiss TEST_LP request (not theirs)
        other = RESETS.find_one({"resident_id": RID, "status": "open"})
        assert requests.post(f"{API}/re/pin-reset-requests/{other['id']}/dismiss", headers=cm[1]).status_code == 404
        # CM dismisses own
        r = requests.post(f"{API}/re/pin-reset-requests/{doc['id']}/dismiss", headers=cm[1])
        assert r.status_code == 200 and r.json()["ok"] is True
        assert RESETS.find_one({"id": doc["id"]})["status"] == "dismissed"
        assert requests.get(f"{API}/re/pin-reset-requests", headers=cm[1]).json()["requests"] == []
        allr = requests.get(f"{API}/re/pin-reset-requests", params={"status": "all"}, headers=cm[1]).json()
        assert any(x["id"] == doc["id"] and x["status"] == "dismissed" for x in allr["requests"]) and allr["open"] == 0

    def test_dismiss_404(self, H):
        assert requests.post(f"{API}/re/pin-reset-requests/nope123/dismiss", headers=H).status_code == 404

    def test_set_pin_closes_request(self, H):
        assert RESETS.count_documents({"resident_id": RID, "status": "open"}) == 1
        r = requests.post(f"{API}/re/residents/{RID}/lifepass-pin", headers=H, json={"pin": PIN, "phone": PHONE})
        assert r.status_code == 200 and r.json()["reset_requested_at"] is None
        assert RESETS.count_documents({"resident_id": RID, "status": "open"}) == 0
        assert RESETS.find_one({"resident_id": RID})["status"] == "done"
        rows = requests.get(f"{API}/re/pin-reset-requests", headers=H).json()["requests"]
        assert not [x for x in rows if x["resident_id"] == RID]
        # after close, a new forgot opens a fresh request
        forgot(PHONE)
        assert RESETS.count_documents({"resident_id": RID, "status": "open"}) == 1
        rid = RESETS.find_one({"resident_id": RID, "status": "open"})["id"]
        assert requests.post(f"{API}/re/pin-reset-requests/{rid}/dismiss", headers=H).status_code == 200
        assert requests.get(f"{API}/re/residents/{RID}/lifepass-pin", headers=H).json()["reset_requested_at"] is None

    def test_regression_login(self):
        r = requests.post(f"{API}/lp/auth/login-pin", json={"identifier": PHONE, "pin": PIN})
        assert r.status_code == 200 and r.json()["kind"] == "resident"
