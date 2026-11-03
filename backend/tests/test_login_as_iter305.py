# Super admin "Login As" (partner + contract vendor): start/authz, acting session, audit trail, exit, preview regression
import os
import uuid

import pytest
import requests
from dotenv import dotenv_values
from pymongo import MongoClient

BE = dotenv_values("/app/backend/.env")
API = os.environ.get("REACT_APP_BACKEND_URL", dotenv_values("/app/frontend/.env")["REACT_APP_BACKEND_URL"]).rstrip("/") + "/api"
VID = "36ac21d9-eb26-42bb-b8a8-11a05e759629"
RES = "5ce83c84-1d8b-4ac1-9df5-59031d1645f6"
STAFF_ID = "test-staff-docs-0001"
db = MongoClient(BE["MONGO_URL"])[BE["DB_NAME"]]


def h(t):
    return {"Authorization": f"Bearer {t}"}


def sign(identifier, pin, group=None):
    body = {"identifier": identifier, "pin": pin, **({"group": group} if group else {})}
    r = requests.post(f"{API}/auth/sign-in", json=body, timeout=30)
    if r.status_code != 200:
        pytest.skip(f"sign-in failed {identifier}: {r.status_code}")
    d = r.json()
    return d.get("token") or d.get("access_token")


@pytest.fixture(scope="module")
def sa():
    return sign("qa.sa@theexchangealliance.org", "246810")


@pytest.fixture(scope="module")
def partner():
    pid = f"test-las-{uuid.uuid4()}"
    db.par_partners.insert_one({"id": pid, "first_name": "TEST_LoginAs", "last_name": "Partner", "email": f"{pid}@example.com",
                                "type": "volunteer_mentor", "status": "active", "created_at": "2026-11-03T00:00:00+00:00"})
    yield pid
    db.par_partners.delete_one({"id": pid})
    db.users.delete_one({"id": f"par-{pid}"})
    db.nex_user_prefs.delete_many({"user_id": f"par-{pid}"})


@pytest.fixture(scope="module")
def p_las(sa, partner):
    r = requests.post(f"{API}/access/login-as/partner/{partner}", headers=h(sa), timeout=30)
    assert r.status_code == 200, r.text
    return r.json()


@pytest.fixture(scope="module")
def v_las(sa):
    r = requests.post(f"{API}/access/login-as/contract_vendor/{VID}", headers=h(sa), timeout=30)
    assert r.status_code == 200, r.text
    return r.json()


# --- start / authz ---
def test_partner_start_shape(p_las):
    assert isinstance(p_las["token"], str) and p_las["name"] == "TEST_LoginAs Partner" and p_las["kind"] == "partner"
    s = db.sys_login_as.find_one({"target_label": "TEST_LoginAs Partner", "ended_at": None})
    assert s and s["by"]["email"] == "qa.sa@theexchangealliance.org"
    assert db.sys_console_audit.find_one({"action": "login_as_start", "changes.session_id": s["id"]})


def test_vendor_start_shape(v_las):
    assert v_las["token"].startswith("cv_") and v_las["kind"] == "contract_vendor" and v_las["name"]


def test_staff_forbidden(partner):
    st = sign("test.staffdocs@theexchangealliance.org", "975310")
    for path in (f"partner/{partner}", f"contract_vendor/{VID}"):
        r = requests.post(f"{API}/access/login-as/{path}", headers=h(st), timeout=30)
        assert r.status_code == 403, (path, r.status_code, r.text)


def test_unknown_404_and_bad_kind(sa):
    for k in ("partner", "contract_vendor"):
        assert requests.post(f"{API}/access/login-as/{k}/nope-{uuid.uuid4()}", headers=h(sa), timeout=30).status_code == 404
    assert requests.post(f"{API}/access/login-as/staff/{STAFF_ID}", headers=h(sa), timeout=30).status_code == 422


def test_no_chaining(p_las, v_las, partner):
    r = requests.post(f"{API}/access/login-as/partner/{partner}", headers=h(p_las["token"]), timeout=30)
    assert r.status_code in (401, 403), r.text
    r = requests.post(f"{API}/access/login-as/contract_vendor/{VID}", headers=h(v_las["token"]), timeout=30)
    assert r.status_code in (401, 403), r.text


def test_unauthenticated_401(partner):
    assert requests.post(f"{API}/access/login-as/partner/{partner}", timeout=30).status_code == 401


# --- partner acting session ---
def test_partner_me(p_las, partner):
    d = requests.get(f"{API}/auth/me", headers=h(p_las["token"]), timeout=30).json()
    assert d["id"] == f"par-{partner}" and d["role"] == "partner_user"
    assert d["login_as_by"]["email"] == "qa.sa@theexchangealliance.org" and d["login_as_name"] == "TEST_LoginAs Partner"
    assert not d.get("preview_by")


def test_partner_write_allowed_and_audited(p_las, partner):
    r = requests.put(f"{API}/me/prefs", json={"key": "test_las_key", "value": "x1"}, headers=h(p_las["token"]), timeout=30)
    assert r.status_code == 200, r.text
    g = requests.get(f"{API}/me/prefs", headers=h(p_las["token"]), timeout=30).json()
    assert g["prefs"].get("test_las_key") == "x1"
    a = db.sys_console_audit.find_one({"action": "login_as_action", "target_label": "TEST_LoginAs Partner", "changes.path": "/api/me/prefs"})
    assert a and a["changes"]["method"] == "PUT" and a["changes"]["status"] == 200
    assert a["summary"].startswith("Done by ") and a["summary"].endswith(" as TEST_LoginAs Partner")
    assert a["actor"]["email"] == "qa.sa@theexchangealliance.org"


def test_partner_path_limits(p_las):
    r = requests.get(f"{API}/console/users", headers=h(p_las["token"]), timeout=30)
    assert r.status_code == 403, (r.status_code, r.text[:200])
    r = requests.post(f"{API}/admin/previews", json={"name": "TEST_x"}, headers=h(p_las["token"]), timeout=30)
    assert r.status_code == 403, (r.status_code, r.text[:200])


def test_partner_preview_still_readonly(sa, partner):
    r = requests.post(f"{API}/access/preview/partner/{partner}", headers=h(sa), timeout=30)
    assert r.status_code == 200
    w = requests.put(f"{API}/me/prefs", json={"key": "test_las_key", "value": "x2"}, headers=h(r.json()["token"]), timeout=30)
    assert w.status_code == 403 and "read-only" in w.text


def test_staff_preview_readonly(sa):
    r = requests.post(f"{API}/access/preview/staff/{STAFF_ID}", headers=h(sa), timeout=30)
    assert r.status_code == 200, r.text
    me = requests.get(f"{API}/auth/me", headers=h(r.json()["token"]), timeout=30).json()
    assert me["id"] == STAFF_ID and me.get("preview_by")
    w = requests.put(f"{API}/me/prefs", json={"key": "test_las_key", "value": "x"}, headers=h(r.json()["token"]), timeout=30)
    assert w.status_code == 403


def test_sa_token_unaffected(sa):
    d = requests.get(f"{API}/auth/me", headers=h(sa), timeout=30).json()
    assert d["email"] == "qa.sa@theexchangealliance.org" and d["role"] == "super_admin" and not d.get("login_as_by")


# --- vendor acting session ---
def test_vendor_me(v_las):
    r = requests.get(f"{API}/cv/portal/me", headers=h(v_las["token"]), timeout=30)
    assert r.status_code == 200, r.text
    d = r.json()
    assert d["vendor"]["id"] == VID and d["login_as_by"]["email"] == "qa.sa@theexchangealliance.org"


def test_vendor_timesheet_and_audit(v_las):
    wk = "2026-08-03"
    db.cv_timesheets.delete_many({"vendor_id": VID, "resident_id": RES, "week_start": wk, "notes": "TEST_login_as"})
    body = {"resident_id": RES, "week_start": wk, "days": [{"date": wk, "hours": 2}], "hourly_wage": 15, "notes": "TEST_login_as"}
    r = requests.post(f"{API}/cv/portal/timesheets", json=body, headers=h(v_las["token"]), timeout=30)
    try:
        assert r.status_code == 201, r.text
        a = db.sys_console_audit.find_one({"action": "login_as_action", "changes.path": "/api/cv/portal/timesheets", "changes.status": 201},
                                          sort=[("at", -1)])
        assert a and a["target_kind"] == "contract_vendor" and a["actor"]["email"] == "qa.sa@theexchangealliance.org"
        assert " as " in a["summary"]
    finally:
        tid = (r.json() or {}).get("id") if r.status_code == 201 else None
        if tid:
            db.cv_timesheets.delete_one({"id": tid})


def test_real_vendor_login_unaffected(v_las):
    t = sign("8435550177", "445566", "contract_vendor")
    d = requests.get(f"{API}/cv/portal/me", headers=h(t), timeout=30).json()
    assert d["vendor"]["id"] == VID and not d.get("login_as_by")
    pytest.real_vendor = t


# --- exit ---
def test_partner_exit(p_las, partner):
    r = requests.post(f"{API}/access/login-as/exit", headers=h(p_las["token"]), timeout=30)
    assert r.status_code == 200 and r.json()["ok"] is True
    assert requests.get(f"{API}/auth/me", headers=h(p_las["token"]), timeout=30).status_code == 401
    assert db.sys_console_audit.find_one({"action": "login_as_exit", "target_id": partner})
    # exit not itself audited as an action
    assert not db.sys_console_audit.find_one({"action": "login_as_action", "target_label": "TEST_LoginAs Partner", "changes.path": "/api/access/login-as/exit"})


def test_vendor_exit_keeps_real_session(v_las):
    r = requests.post(f"{API}/access/login-as/exit", headers=h(v_las["token"]), timeout=30)
    assert r.status_code == 200
    assert requests.get(f"{API}/cv/portal/me", headers=h(v_las["token"]), timeout=30).status_code == 401
    real = getattr(pytest, "real_vendor", None)
    if real:
        assert requests.get(f"{API}/cv/portal/me", headers=h(real), timeout=30).status_code == 200


def test_exit_with_normal_token_noop(sa):
    r = requests.post(f"{API}/access/login-as/exit", headers=h(sa), timeout=30)
    assert r.status_code == 200
    assert requests.get(f"{API}/auth/me", headers=h(sa), timeout=30).status_code == 200


# --- iteration 306: 422 for inactive partner or desk_login=false ---
@pytest.mark.parametrize("fields", [{"status": "inactive"}, {"status": "active", "desk_login": False}])
def test_partner_not_signable_422(sa, fields):
    pid = f"test-las-422-{uuid.uuid4()}"
    db.par_partners.insert_one({"id": pid, "first_name": "TEST_LA422", "last_name": "P", "email": f"{pid}@example.com",
                                "type": "volunteer_mentor", "created_at": "2026-11-03T00:00:00+00:00", **fields})
    try:
        r = requests.post(f"{API}/access/login-as/partner/{pid}", headers=h(sa), timeout=30)
        assert r.status_code == 422, r.text
        assert not db.sys_login_as.find_one({"account_id": pid})
    finally:
        db.par_partners.delete_one({"id": pid})
        db.users.delete_one({"id": f"par-{pid}"})
