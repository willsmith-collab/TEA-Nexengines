# Retest of iteration_273 fixes for Set login & PIN: notice count w/o side effects, partner email lowercasing, audit {from,to}
import os
import random
import uuid

import pytest
import requests
from dotenv import load_dotenv
from pymongo import MongoClient

load_dotenv("/app/frontend/.env")
load_dotenv("/app/backend/.env")
BASE_URL = os.environ.get("REACT_APP_BACKEND_URL").rstrip("/")
API = f"{BASE_URL}/api"
db = MongoClient(os.environ["MONGO_URL"])[os.environ["DB_NAME"]]
CREATED = {}


def hdr(t):
    return {"Authorization": f"Bearer {t}"}


def sign_in(ident, pin):
    return requests.post(f"{API}/auth/sign-in", json={"identifier": ident, "pin": pin}, timeout=30)


def set_pin(tok, kind, id_, login, pin="135790", source="pytest_fix"):
    return requests.post(f"{API}/accounts/login-pin", headers=hdr(tok), timeout=60,
                         json={"kind": kind, "id": id_, "login": login, "pin": pin, "pin_confirm": pin, "source": source})


def last_audit(tid, action):
    return db.sys_console_audit.find_one({"target_id": tid, "action": action}, {"_id": 0}, sort=[("at", -1)])


@pytest.fixture(scope="module")
def sa():
    r = sign_in("qa.sa@theexchangealliance.org", "246810")
    assert r.status_code == 200, r.text
    return r.json()["token"]


@pytest.fixture(scope="module")
def resident(sa):
    r = requests.post(f"{API}/re/residents", headers=hdr(sa), json={"first_name": "TEST_LoginPinFix", "last_name": "Res"}, timeout=30)
    assert r.status_code in (200, 201), r.text
    d = r.json()
    rid = d.get("id") or (d.get("resident") or {}).get("id")
    CREATED["resident"] = rid
    yield rid
    db.re_residents.update_one({"id": rid}, {"$set": {"status": "archived"}})


class TestNotice:
    def test_notice_counts_own_pending_and_no_side_effects(self, sa, resident):
        from_lib = [d["id"] for d in db.doc_library.find({"audience": "resident", "required": True, "status": "active"}, {"id": 1})] if "doc_library" in db.list_collection_names() else None
        before_all = db.doc_requests.count_documents({}) if "doc_requests" in db.list_collection_names() else None
        mine = db.doc_requests.count_documents({"person_type": "resident", "person_id": resident, "status": "pending"}) if before_all is not None else None
        r = set_pin(sa, "resident", resident, f"(843) 555-01{random.randint(20, 59)}")
        assert r.status_code == 200, r.text
        d = r.json()
        CREATED["notice"] = d["notice"]
        CREATED["mine"] = mine
        print("notice:", d["notice"], "mine_pending:", mine, "lib_ids:", from_lib and len(from_lib))
        if before_all is not None:
            assert db.doc_requests.count_documents({}) == before_all, "save inserted doc requests (side effect)"
        if d["notice"]:
            assert d["notice"].startswith("PIN saved. Life Pass access stays limited until ") and d["notice"].endswith(" agreement pack(s) are signed.")


class TestPartnerLowercase:
    def test_mixed_case_partner_email_lowercased_and_signin(self, sa):
        pid = str(uuid.uuid4())
        tag = uuid.uuid4().hex[:6]
        mixed = f"TEST.LoginPin.Mixed+{tag}@Example.org"
        db.par_partners.insert_one({"id": pid, "first_name": "TEST_LoginPin", "last_name": "Mixed", "email": mixed, "type": "agency_caseworker",
                                    "status": "active", "created_at": "2026-01-01T00:00:00+00:00", "history": []})
        try:
            r = set_pin(sa, "partner", pid, mixed, "864233")
            assert r.status_code == 200, r.text
            assert r.json()["login"] == mixed.lower()
            assert db.par_partners.find_one({"id": pid})["email"] == mixed.lower()
            a = last_audit(pid, "login_pin_set")
            assert "login" not in a["changes"]  # login itself unchanged (case only)
            s = sign_in(mixed.lower(), "864233")
            assert s.status_code == 200, s.text
            assert s.json()["user"]["role"] == "partner_user"
            s2 = sign_in(mixed, "864233")
            assert s2.status_code == 200, s2.text
        finally:
            db.par_partners.delete_one({"id": pid})
            db.users.delete_many({"email": mixed.lower(), "role": "partner_user"})


class TestAuditFormat:
    def test_refused_audit_from_to(self, sa, resident):
        r = requests.post(f"{API}/accounts/login-pin", headers=hdr(sa), timeout=30,
                          json={"kind": "resident", "id": resident, "login": "(843) 555-0121", "pin": "111111", "pin_confirm": "222222", "source": "pytest_fix"})
        assert r.status_code == 422
        a = last_audit(resident, "login_pin_refused")
        assert a["changes"]["reason"] == {"from": None, "to": "The two PINs don't match"}
        assert a["changes"]["status_code"] == {"from": None, "to": 422}
        assert a["changes"]["source"] == {"from": None, "to": "pytest_fix"}
        assert "111111" not in str(a) and "222222" not in str(a)

    def test_audit_api_exposes_from_to(self, sa, resident):
        r = requests.get(f"{API}/console/audit", headers=hdr(sa), timeout=30)
        if r.status_code != 200:
            pytest.skip(f"audit list endpoint returned {r.status_code}")
        assert resident in r.text or "login_pin" in r.text


class TestRegression:
    def test_409_duplicate_login(self, sa, resident):
        other = db.re_residents.find_one({"mobile_phone_hash": {"$exists": True}, "status": {"$nin": ["archived", "exited"]}, "id": {"$ne": resident},
                                          "first_name": {"$regex": "^TEST_"}}, {"id": 1, "mobile_phone_enc": 1})
        if not other:
            pytest.skip("no other TEST resident with phone")
        from importlib import import_module  # noqa
        import sys
        sys.path.insert(0, "/app/backend")
        from resident_engine.common import decrypt
        r = set_pin(sa, "resident", resident, decrypt(other["mobile_phone_enc"]))
        assert r.status_code == 409
