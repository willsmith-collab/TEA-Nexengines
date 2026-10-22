# PIN sign-in (passwords retired): 410s, /auth/sign-in, pin-code request/verify, lockout, resident/partner sessions, people move w/o temp_password
import hashlib
import os
import random
import time
import uuid
import sys
from datetime import datetime, timedelta, timezone

import bcrypt
import pytest
import requests
from dotenv import load_dotenv
from pymongo import MongoClient

load_dotenv("/app/backend/.env")
load_dotenv("/app/frontend/.env")
sys.path.insert(0, "/app/backend")
from resident_engine.lifepass_pin import phone_hash  # noqa: E402

BASE_URL = os.environ.get("REACT_APP_BACKEND_URL").rstrip("/")
API = f"{BASE_URL}/api"
QA_EMAIL, QA_PIN = "qa.sa@theexchangealliance.org", "246810"
mdb = MongoClient(os.environ["MONGO_URL"])[os.environ["DB_NAME"]]
SFX = uuid.uuid4().hex[:6]
P_EMAIL = f"ztest.partner.{SFX}@example.com"
R_EMAIL = f"ztest.resident.{SFX}@example.com"
SHARED = f"ztest.shared.{SFX}@example.com"
S_EMAIL = f"ztest.staff.{SFX}@example.com"
LOCK_EMAIL = f"ztest.lock.{SFX}@example.com"
R_PHONE = f"+1555{random.randint(1000000, 9999999)}"
S_PHONE = f"+1555{random.randint(1000000, 9999999)}"
IDS = {k: f"ztest-{k}-{SFX}" for k in ("partner", "resident", "spartner", "sresident", "staff", "mvres")}
MOVED = []


def _set_code(email, code="123456", **extra):
    mdb.auth_pin_codes.update_one({"email": email}, {"$set": {"code_hash": hashlib.sha256(code.encode()).hexdigest(), **extra}})


def _sign_in(ident, pin):
    return requests.post(f"{API}/auth/sign-in", json={"identifier": ident, "pin": pin}, timeout=30)


@pytest.fixture(scope="module", autouse=True)
def seed():
    now = datetime.now(timezone.utc).isoformat()
    base_p = {"first_name": "Z-TEST", "last_name": "Partner", "phone": "", "type": list(__import__("partner_engine.common", fromlist=["TYPES"]).TYPES)[0],
              "organization": "", "status": "active", "password_hash": None, "created_at": now}
    mdb.par_partners.insert_many([{**base_p, "id": IDS["partner"], "email": P_EMAIL}, {**base_p, "id": IDS["spartner"], "email": SHARED}])
    base_r = {"first_name": "Z-TEST", "last_name": "Resident", "status": "active", "current_phase": "I", "created_at": now}
    mdb.re_residents.insert_many([
        {**base_r, "id": IDS["resident"], "email": R_EMAIL.upper(), "mobile_phone_hash": phone_hash(R_PHONE), "mobile_phone_last4": R_PHONE[-4:]},
        {**base_r, "id": IDS["sresident"], "email": SHARED},
        {**base_r, "id": IDS["mvres"], "email": f"ztest.mv.{SFX}@example.com", "mobile_phone_hash": phone_hash(f"+1555{random.randint(1000000, 9999999)}")},
    ])
    mdb.users.insert_one({"id": IDS["staff"], "email": S_EMAIL, "name": "Z-TEST Staff", "role": "staff", "status": "active", "staff_permissions": [],
                          "mobile_phone_number": S_PHONE, "pin_hash": bcrypt.hashpw(b"135790", bcrypt.gensalt()).decode(), "created_at": now})
    yield
    emails = [P_EMAIL, R_EMAIL, SHARED, S_EMAIL, LOCK_EMAIL, f"ztest.mv.{SFX}@example.com"]
    mdb.par_partners.delete_many({"$or": [{"id": {"$in": list(IDS.values())}}, {"email": {"$in": emails}}]})
    mdb.re_residents.delete_many({"id": {"$in": list(IDS.values())}})
    mdb.users.delete_many({"$or": [{"id": {"$in": [IDS["staff"], f"par-{IDS['partner']}", f"par-{IDS['spartner']}"] + [f"par-{m}" for m in MOVED]}},
                                   {"email": {"$in": emails}}]})
    mdb.re_portal_tokens.delete_many({"resident_id": {"$in": list(IDS.values())}})
    mdb.auth_pin_codes.delete_many({"email": {"$in": emails}})
    mdb.auth_pin_attempts.delete_many({"key": {"$in": [f"pin:{e}" for e in emails] + [f"pin:{R_PHONE}", f"pin:{S_PHONE}", "pin:qa.sa@theexchangealliance.org"]}})


# Retired password endpoints
class TestRetired:
    @pytest.mark.parametrize("path,body", [("/auth/login", {"email": QA_EMAIL, "password": "x"}), ("/par/auth/login", {"email": QA_EMAIL, "password": "x"}),
                                           ("/auth/forgot-password", {"email": QA_EMAIL}), ("/auth/reset-password", {"token": "x", "new_password": "Abcdef12!"})])
    def test_410(self, path, body):
        r = requests.post(f"{API}{path}", json=body, timeout=30)
        assert r.status_code == 410, (path, r.status_code, r.text)
        assert "retired" in r.json()["detail"].lower()


# Staff sign-in
class TestStaff:
    def test_qa_sa_sign_in(self):
        r = _sign_in(QA_EMAIL.upper(), QA_PIN)
        assert r.status_code == 200, r.text
        d = r.json()
        assert d["kind"] == "staff" and d["user"]["email"] == QA_EMAIL and d["user"]["role"] == "super_admin"
        me = requests.get(f"{API}/auth/me", headers={"Authorization": f"Bearer {d['token']}"}, timeout=30)
        assert me.status_code == 200 and me.json()["email"] == QA_EMAIL

    def test_staff_by_mobile(self):
        r = _sign_in("(" + S_PHONE[2:5] + ") " + S_PHONE[5:8] + "-" + S_PHONE[8:], "135790")
        assert r.status_code == 200, r.text
        assert r.json()["kind"] == "staff" and r.json()["user"]["email"] == S_EMAIL

    def test_wrong_pin_401(self):
        r = _sign_in(S_EMAIL, "000000")
        assert r.status_code == 401


# Lockout: 5 wrong -> 6th 429 -> after wait correct PIN works
class TestLockout:
    def test_lockout_then_recover(self):
        mdb.auth_pin_attempts.delete_many({"key": f"pin:{S_EMAIL}"})
        codes = [_sign_in(S_EMAIL, "111111").status_code for _ in range(5)]
        assert codes == [401] * 5, codes
        r6 = _sign_in(S_EMAIL, "135790")
        assert r6.status_code == 429 and "Wait 1 minute" in r6.json()["detail"], r6.text
        time.sleep(62)
        r = _sign_in(S_EMAIL, "135790")
        assert r.status_code == 200, r.text
        assert mdb.auth_pin_attempts.find_one({"key": f"pin:{S_EMAIL}"}) is None


# PIN code request / verify
class TestPinCode:
    def test_request_unknown_is_ok_no_record(self):
        r = requests.post(f"{API}/auth/pin-code/request", json={"email": LOCK_EMAIL}, timeout=30)
        assert r.status_code == 200 and r.json()["ok"] is True
        assert mdb.auth_pin_codes.find_one({"email": LOCK_EMAIL}) is None

    def test_verify_errors(self):
        r = requests.post(f"{API}/auth/pin-code/request", json={"email": P_EMAIL}, timeout=30)
        assert r.status_code == 200 and r.json()["ok"] is True
        c = mdb.auth_pin_codes.find_one({"email": P_EMAIL})
        assert c and len(c["code_hash"]) == 64 and c["tries"] == 0
        _set_code(P_EMAIL)
        bad = requests.post(f"{API}/auth/pin-code/verify", json={"email": P_EMAIL, "code": "999999", "pin": "123123"}, timeout=30)
        assert bad.status_code == 400 and "isn't right" in bad.json()["detail"]
        short = requests.post(f"{API}/auth/pin-code/verify", json={"email": P_EMAIL, "code": "123456", "pin": "12ab"}, timeout=30)
        assert short.status_code == 422
        _set_code(P_EMAIL, tries=5)
        maxed = requests.post(f"{API}/auth/pin-code/verify", json={"email": P_EMAIL, "code": "123456", "pin": "123123"}, timeout=30)
        assert maxed.status_code == 400 and "expired" in maxed.json()["detail"]
        _set_code(P_EMAIL, tries=0, expires_at=(datetime.now(timezone.utc) - timedelta(minutes=1)).isoformat())
        exp = requests.post(f"{API}/auth/pin-code/verify", json={"email": P_EMAIL, "code": "123456", "pin": "123123"}, timeout=30)
        assert exp.status_code == 400 and "expired" in exp.json()["detail"]

    def test_partner_set_pin_and_sign_in(self):
        requests.post(f"{API}/auth/pin-code/request", json={"email": P_EMAIL}, timeout=30)
        _set_code(P_EMAIL)
        r = requests.post(f"{API}/auth/pin-code/verify", json={"email": P_EMAIL, "code": "123456", "pin": "424242"}, timeout=30)
        assert r.status_code == 200, r.text
        d = r.json()
        assert d["kind"] == "staff" and d["user"]["role"] == "partner_user"
        assert mdb.par_partners.find_one({"id": IDS["partner"]})["pin_hash"].startswith("$2b$")
        assert mdb.auth_pin_codes.find_one({"email": P_EMAIL}) is None
        s = _sign_in(P_EMAIL, "424242")
        assert s.status_code == 200 and s.json()["user"]["role"] == "partner_user"
        me = requests.get(f"{API}/auth/me", headers={"Authorization": f"Bearer {s.json()['token']}"}, timeout=30)
        assert me.status_code == 200 and me.json()["role"] == "partner_user"

    def test_resident_set_pin_email_and_mobile(self):
        requests.post(f"{API}/auth/pin-code/request", json={"email": R_EMAIL}, timeout=30)
        _set_code(R_EMAIL)
        r = requests.post(f"{API}/auth/pin-code/verify", json={"email": R_EMAIL, "code": "123456", "pin": "565656"}, timeout=30)
        assert r.status_code == 200, r.text
        d = r.json()
        assert d["kind"] == "resident" and d["token"].startswith("rp_") and d["resident"]["id"] == IDS["resident"]
        doc = mdb.re_residents.find_one({"id": IDS["resident"]})
        assert doc["pin_hash"] and doc.get("pin_enc")
        p = requests.get(f"{API}/re/portal", params={"token": d["token"]}, timeout=30)
        assert p.status_code == 200 and p.json()["resident"]["id"] == IDS["resident"], p.text
        e = _sign_in(R_EMAIL, "565656")
        assert e.status_code == 200 and e.json()["kind"] == "resident"
        m = _sign_in(R_PHONE[2:], "565656")
        assert m.status_code == 200 and m.json()["kind"] == "resident", m.text

    def test_shared_email_sets_all(self):
        requests.post(f"{API}/auth/pin-code/request", json={"email": SHARED}, timeout=30)
        _set_code(SHARED)
        r = requests.post(f"{API}/auth/pin-code/verify", json={"email": SHARED, "code": "123456", "pin": "787878"}, timeout=30)
        assert r.status_code == 200 and r.json()["kind"] == "staff" and r.json()["user"]["role"] == "partner_user"
        assert mdb.par_partners.find_one({"id": IDS["spartner"]}).get("pin_hash")
        assert mdb.re_residents.find_one({"id": IDS["sresident"]}).get("pin_hash")


# Google exchange basic guards (real Google not testable)
class TestGoogle:
    def test_missing_header(self):
        assert requests.post(f"{API}/auth/google/exchange", timeout=30).status_code == 400

    def test_bad_session(self):
        r = requests.post(f"{API}/auth/google/exchange", headers={"X-Session-ID": "bogus"}, timeout=30)
        assert r.status_code in (401, 502)


# People move no longer needs temp_password
class TestMove:
    def test_move_resident_to_partner_no_password(self):
        tok = _sign_in(QA_EMAIL, QA_PIN).json()["token"]
        r = requests.post(f"{API}/people/move", headers={"Authorization": f"Bearer {tok}"},
                          json={"from_kind": "resident", "from_id": IDS["mvres"], "to_kind": "partner",
                                "partner_type": mdb.par_partners.find_one({"id": IDS["partner"]})["type"]}, timeout=30)
        assert r.status_code == 201, r.text
        MOVED.append(r.json()["id"])
        IDS["moved"] = r.json()["id"]
        assert mdb.par_partners.find_one({"id": r.json()["id"]})["password_hash"] is None
