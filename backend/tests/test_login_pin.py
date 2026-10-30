# Set login & PIN (POST /api/accounts/login-pin) — staff/partner/resident, permissions, audit, PIN status columns, problems no_pin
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
ARCHIVED_RES = "1f499734-4569-4eea-8a11-2887209172be"
CREATED = {}


def sign_in(ident, pin, group=None):
    body = {"identifier": ident, "pin": pin}
    if group:
        body["group"] = group
    return requests.post(f"{API}/auth/sign-in", json=body, timeout=30)


def hdr(tok):
    return {"Authorization": f"Bearer {tok}"}


def phone():
    return f"(843) 555-01{random.randint(10, 99)}"


def set_pin(tok, kind, id_, login, pin="135790", confirm=None, source="pytest"):
    return requests.post(f"{API}/accounts/login-pin", headers=hdr(tok), timeout=60,
                         json={"kind": kind, "id": id_, "login": login, "pin": pin, "pin_confirm": pin if confirm is None else confirm, "source": source})


def last_audit(target_id, action):
    return db.sys_console_audit.find_one({"target_id": target_id, "action": action}, {"_id": 0}, sort=[("at", -1)])


@pytest.fixture(scope="module")
def sa():
    r = sign_in("qa.sa@theexchangealliance.org", "246810")
    assert r.status_code == 200, r.text
    return r.json()["token"]


@pytest.fixture(scope="module")
def resident(sa):
    r = requests.post(f"{API}/re/residents", headers=hdr(sa), json={"first_name": "TEST_LoginPin", "last_name": "Res"}, timeout=30)
    assert r.status_code in (200, 201), r.text
    d = r.json()
    rid = d.get("id") or (d.get("resident") or {}).get("id")
    assert rid
    CREATED["resident"] = rid
    return rid


@pytest.fixture(scope="module")
def staff(sa):
    email = f"test.loginpin+{uuid.uuid4().hex[:6]}@example.org"
    r = requests.post(f"{API}/console/users", headers=hdr(sa), timeout=30,
                      json={"name": "TEST LoginPin Staff", "email": email, "role": "staff", "staff_permissions": ["case_manager", "view_resident_pin"], "send_email": False})
    assert r.status_code == 201, r.text
    CREATED["staff"] = (r.json()["user"]["id"], email)
    return r.json()["user"]["id"], email


@pytest.fixture(scope="module")
def partners():
    out = {}
    for st in ("pending", "active"):
        pid = str(uuid.uuid4())
        email = f"test.loginpin.{st}+{uuid.uuid4().hex[:6]}@example.org"
        db.par_partners.insert_one({"id": pid, "first_name": "TEST_LoginPin", "last_name": f"Partner{st}", "email": email, "type": "agency_caseworker",
                                    "status": st, "created_at": "2026-01-01T00:00:00+00:00", "history": []})
        out[st] = (pid, email)
    CREATED["partners"] = out
    return out


class TestResident:
    def test_set_resident_pin_and_lifepass_signin(self, sa, resident):
        ph = phone()
        # seed a failed-attempt lockout on the login key to verify clearing
        e = "+1" + "".join(c for c in ph if c.isdigit())
        db.auth_pin_attempts.update_one({"key": f"pin:{e}"}, {"$set": {"count": 4, "until": None}}, upsert=True)
        r = set_pin(sa, "resident", resident, ph, "135790")
        assert r.status_code == 200, r.text
        d = r.json()
        assert d["has_pin"] is True and d["pin_label"] == "Set" and d["login"] == e
        assert "pin" not in d and "pin_hash" not in d and "pin_enc" not in d
        assert db.auth_pin_attempts.find_one({"key": f"pin:{e}"})["count"] == 0
        s = sign_in(ph, "135790")
        assert s.status_code == 200, s.text
        assert s.json()["kind"] == "resident" and s.json()["resident"]["id"] == resident
        CREATED["res_phone"] = ph
        a = last_audit(resident, "login_pin_set")
        assert a and a["changes"]["login"]["to"] == e and a["changes"]["source"] == {"from": None, "to": "pytest"}
        assert "135790" not in str(a)

    def test_reset_same_login_no_login_change_revokes_sessions(self, sa, resident):
        ph = CREATED["res_phone"]
        s = sign_in(ph, "135790")
        assert s.status_code == 200
        r = set_pin(sa, "resident", resident, ph, "246802")
        assert r.status_code == 200, r.text
        a = last_audit(resident, "login_pin_set")
        assert "login" not in a["changes"], a
        assert "246802" not in str(a)
        live = db.re_portal_tokens.count_documents({"resident_id": resident, "source": "pin_login", "revoked_at": None})
        assert live == 0
        assert sign_in(ph, "135790").status_code == 401
        assert sign_in(ph, "246802").status_code == 200

    def test_problems_no_pin_cleared(self, sa, resident):
        r = requests.get(f"{API}/problems", headers=hdr(sa), timeout=60)
        assert r.status_code == 200
        assert f"no_pin" not in str([p for p in str(r.json()).split("}") if resident in p and "no_pin" in p])

    def test_resident_status_endpoint(self, sa, resident):
        r = requests.get(f"{API}/accounts/login-pin/resident/{resident}", headers=hdr(sa), timeout=30)
        assert r.status_code == 200
        d = r.json()
        assert d["has_pin"] and d["can_set"] and d["login"].startswith("+1843555")
        assert "pin_hash" not in d and "pin_enc" not in d


class TestValidation:
    def test_mismatch_422(self, sa, resident):
        r = set_pin(sa, "resident", resident, CREATED["res_phone"], "111111", "222222")
        assert r.status_code == 422
        assert last_audit(resident, "login_pin_refused")["changes"]["status_code"]["to"] == 422

    @pytest.mark.parametrize("pin", ["12345", "1234567", "12a456", ""])
    def test_not_six_digits_422(self, sa, resident, pin):
        assert set_pin(sa, "resident", resident, CREATED["res_phone"], pin, pin).status_code == 422

    def test_archived_resident_409(self, sa):
        r = set_pin(sa, "resident", ARCHIVED_RES, phone())
        assert r.status_code == 409, r.text
        assert last_audit(ARCHIVED_RES, "login_pin_refused")["changes"]["status_code"]["to"] == 409

    def test_login_taken_other_staff_email_case_insensitive(self, sa, staff):
        sid, _ = staff
        r = set_pin(sa, "staff", sid, "QA.SA@TheExchangeAlliance.org")
        assert r.status_code == 409, r.text
        assert last_audit(sid, "login_pin_refused")["changes"]["status_code"]["to"] == 409

    def test_resident_phone_taken_409(self, sa, staff):
        # a second resident trying to use the first one's phone
        r = requests.post(f"{API}/re/residents", headers=hdr(sa), json={"first_name": "TEST_LoginPin2", "last_name": "Res"}, timeout=30)
        d = r.json()
        rid2 = d.get("id") or (d.get("resident") or {}).get("id")
        CREATED["resident2"] = rid2
        assert set_pin(sa, "resident", rid2, CREATED["res_phone"]).status_code == 409


class TestStaffAndPermissions:
    def test_staff_set_and_signin(self, sa, staff):
        sid, email = staff
        r = set_pin(sa, "staff", sid, email.upper(), "975310")
        assert r.status_code == 200, r.text
        assert r.json()["pin_label"] == "Set"
        a = last_audit(sid, "login_pin_set")
        assert "login" not in a["changes"]
        s = sign_in(email, "975310")
        assert s.status_code == 200 and s.json()["kind"] == "staff"
        CREATED["staff_tok"] = s.json()["token"]

    def test_staff_without_perm_403(self, staff, resident):
        tok = CREATED["staff_tok"]
        r = set_pin(tok, "resident", resident, CREATED["res_phone"])
        assert r.status_code == 403, r.text
        a = last_audit(resident, "login_pin_refused")
        assert a["changes"]["status_code"]["to"] == 403 and a["actor"]["id"] == staff[0]
        st = requests.get(f"{API}/accounts/login-pin/resident/{resident}", headers=hdr(tok), timeout=30)
        if st.status_code == 200:
            assert st.json()["can_set"] is False and st.json()["login"] is None

    def test_console_lists_have_pin_fields(self, sa, staff, resident, partners):
        u = requests.get(f"{API}/console/users", headers=hdr(sa), timeout=30).json()["users"]
        p = requests.get(f"{API}/console/partners", headers=hdr(sa), timeout=30).json()["partners"]
        rs = requests.get(f"{API}/console/residents", headers=hdr(sa), timeout=60).json()["residents"]
        for rows in (u, p, rs):
            assert rows
            for x in rows:
                assert {"has_pin", "pin_label", "pin_changed_at"} <= set(x), x
                assert "pin_hash" not in x and "pin_enc" not in x
        me = next(x for x in u if x["id"] == staff[0])
        assert me["has_pin"] and me["pin_label"] == "Set" and me["pin_changed_at"]
        assert any(x["pin_label"] == "Google sign-in" for x in u if not x["has_pin"]) or all(x["has_pin"] for x in u)
        rr = next(x for x in rs if x["id"] == resident)
        assert rr["has_pin"] and rr["pin_label"] == "Set"


class TestPartners:
    def test_pending_partner_set_stays_pending_cannot_signin(self, sa, partners):
        pid, email = partners["pending"]
        r = set_pin(sa, "partner", pid, email, "864200")
        assert r.status_code == 200, r.text
        doc = db.par_partners.find_one({"id": pid})
        assert doc["status"] == "pending" and doc.get("pin_hash")
        assert sign_in(email, "864200").status_code == 401
        assert db.par_assignments.count_documents({"partner_id": pid}) == 0

    def test_active_partner_signin_and_partner_user_403(self, sa, partners, resident):
        pid, email = partners["active"]
        assert set_pin(sa, "partner", pid, email, "864211").status_code == 200
        s = sign_in(email, "864211")
        assert s.status_code == 200, s.text
        assert s.json()["user"]["role"] == "partner_user"
        r = set_pin(s.json()["token"], "resident", resident, CREATED["res_phone"])
        assert r.status_code == 403


def teardown_module(module):
    try:
        sa = sign_in("qa.sa@theexchangealliance.org", "246810").json()["token"]
        if CREATED.get("resident2"):
            db.re_residents.update_one({"id": CREATED["resident2"]}, {"$set": {"status": "archived"}})
        if CREATED.get("staff"):
            requests.delete(f"{API}/console/users/{CREATED['staff'][0]}", headers=hdr(sa), timeout=30)
        for pid, _ in (CREATED.get("partners") or {}).values():
            db.par_partners.delete_one({"id": pid})
            db.users.delete_one({"id": f"par-{pid}"})
    except Exception as e:  # noqa: BLE001
        print("cleanup failed", e)
    print("CREATED", {k: v for k, v in CREATED.items() if k != "staff_tok"})
