"""System Console (Super Admin only) backend tests.
Covers /api/console/* (staff, partners, residents, audit), db manager edit endpoints,
disabled-login behavior, and legacy /api/admin/users SA-gated routes.

Cleans up all TEST_ prefixed data created in the run.
"""
import os
import uuid
import pytest
import requests

BASE_URL = os.environ.get("REACT_APP_BACKEND_URL", "https://dynamic-engine-1.preview.emergentagent.com").rstrip("/")
SA_EMAIL = "qa.sa@theexchangealliance.org"
SA_PASS = "QaSuper2026!x"


# ---------- fixtures ----------
@pytest.fixture(scope="session")
def sa_token():
    r = requests.post(f"{BASE_URL}/api/auth/login", json={"email": SA_EMAIL, "password": SA_PASS}, timeout=20)
    assert r.status_code == 200, r.text
    return r.json()["token"]


@pytest.fixture(scope="session")
def sa_headers(sa_token):
    return {"Authorization": f"Bearer {sa_token}", "Content-Type": "application/json"}


@pytest.fixture(scope="session")
def created_cleanup():
    """Track IDs to clean up at the very end."""
    ids = {"users": [], "partners": [], "residents": []}
    yield ids
    # best-effort cleanup
    try:
        r = requests.post(f"{BASE_URL}/api/auth/login",
                          json={"email": SA_EMAIL, "password": SA_PASS}, timeout=20)
        token = r.json()["token"]
        H = {"Authorization": f"Bearer {token}"}
        for uid in ids["users"]:
            try:
                requests.delete(f"{BASE_URL}/api/console/users/{uid}", headers=H, timeout=15)
            except Exception:
                pass
        # try to also clean the leftover user from previous run
        try:
            users = requests.get(f"{BASE_URL}/api/console/users", headers=H, timeout=15).json().get("users", [])
            for u in users:
                em = (u.get("email") or "").lower()
                if em.startswith("test_") or em == "test_console_1@example.com":
                    requests.delete(f"{BASE_URL}/api/console/users/{u['id']}", headers=H, timeout=15)
        except Exception:
            pass
    except Exception:
        pass


def _unique_email(prefix="test_sc"):
    return f"TEST_{prefix}_{uuid.uuid4().hex[:8]}@example.com".lower()


# ---------- /console/meta ----------
class TestMeta:
    def test_meta_returns_catalog(self, sa_headers):
        r = requests.get(f"{BASE_URL}/api/console/meta", headers=sa_headers, timeout=15)
        assert r.status_code == 200
        d = r.json()
        for k in ("roles", "user_statuses", "staff_permissions",
                  "partner_permissions", "partner_types", "partner_statuses", "resident_statuses"):
            assert k in d, f"missing {k}"
        assert set(d["roles"]) >= {"staff", "partner", "super_admin"}
        assert set(d["user_statuses"]) == {"active", "disabled"}
        assert "pmc" in d["staff_permissions"]

    def test_meta_requires_sa(self):
        r = requests.get(f"{BASE_URL}/api/console/meta", timeout=15)
        assert r.status_code == 401


# ---------- staff users ----------
class TestStaffUsers:
    def test_list_users(self, sa_headers):
        r = requests.get(f"{BASE_URL}/api/console/users", headers=sa_headers, timeout=15)
        assert r.status_code == 200
        users = r.json()["users"]
        owner = next((u for u in users if u["email"] == SA_EMAIL), None)
        assert owner is not None
        assert owner["is_owner"] is True
        assert owner["role"] == "super_admin"

    def test_create_user_returns_temp_pwd_and_login_works(self, sa_headers, created_cleanup):
        em = _unique_email("staff")
        body = {"name": "TEST Staff User", "email": em, "role": "staff",
                "title": "Tester", "staff_permissions": ["case_manager", "house_manager"]}
        r = requests.post(f"{BASE_URL}/api/console/users", headers=sa_headers, json=body, timeout=15)
        assert r.status_code == 201, r.text
        d = r.json()
        assert "temporary_password" in d and len(d["temporary_password"]) >= 8
        u = d["user"]
        assert u["email"] == em
        assert u["role"] == "staff"
        assert u["title"] == "Tester"
        assert set(u["staff_permissions"]) == {"case_manager", "house_manager"}
        created_cleanup["users"].append(u["id"])

        # Temp password works for login
        lr = requests.post(f"{BASE_URL}/api/auth/login",
                           json={"email": em, "password": d["temporary_password"]}, timeout=15)
        assert lr.status_code == 200, lr.text

    def test_create_user_bad_permission(self, sa_headers):
        em = _unique_email("badperm")
        r = requests.post(f"{BASE_URL}/api/console/users", headers=sa_headers,
                          json={"name": "X", "email": em, "role": "staff",
                                "staff_permissions": ["not_a_real_perm"]}, timeout=15)
        assert r.status_code == 422

    def test_create_user_email_collision(self, sa_headers):
        r = requests.post(f"{BASE_URL}/api/console/users", headers=sa_headers,
                          json={"name": "Collide", "email": SA_EMAIL, "role": "staff"}, timeout=15)
        assert r.status_code == 409

    def test_patch_user_name_and_phone(self, sa_headers, created_cleanup):
        uid = _make_user(sa_headers, created_cleanup, perms=["cao"])
        r = requests.patch(f"{BASE_URL}/api/console/users/{uid}", headers=sa_headers,
                           json={"name": "TEST Renamed", "mobile_phone_number": "+15125551234"}, timeout=15)
        assert r.status_code == 200
        u = r.json()["user"]
        assert u["name"] == "TEST Renamed"
        assert u["mobile_phone_number"] == "+15125551234"

    def test_patch_sms_requires_phone(self, sa_headers, created_cleanup):
        uid = _make_user(sa_headers, created_cleanup)
        r = requests.patch(f"{BASE_URL}/api/console/users/{uid}", headers=sa_headers,
                           json={"sms_alerts_enabled": True}, timeout=15)
        assert r.status_code == 422

    def test_patch_invalid_phone(self, sa_headers, created_cleanup):
        uid = _make_user(sa_headers, created_cleanup)
        r = requests.patch(f"{BASE_URL}/api/console/users/{uid}", headers=sa_headers,
                           json={"mobile_phone_number": "notaphone"}, timeout=15)
        assert r.status_code == 422

    def test_patch_nothing_changed(self, sa_headers, created_cleanup):
        uid = _make_user(sa_headers, created_cleanup)
        # Patch with no fields -> all unset -> changes dict empty
        r = requests.patch(f"{BASE_URL}/api/console/users/{uid}", headers=sa_headers,
                           json={"title": None}, timeout=15)
        # title is already None, so nothing changed
        assert r.status_code == 400

    def test_cannot_change_own_role(self, sa_headers):
        me = requests.get(f"{BASE_URL}/api/auth/me", headers=sa_headers, timeout=15).json()
        r = requests.patch(f"{BASE_URL}/api/console/users/{me['id']}", headers=sa_headers,
                           json={"role": "staff"}, timeout=15)
        assert r.status_code == 403

    def test_cannot_disable_self(self, sa_headers):
        me = requests.get(f"{BASE_URL}/api/auth/me", headers=sa_headers, timeout=15).json()
        r = requests.patch(f"{BASE_URL}/api/console/users/{me['id']}", headers=sa_headers,
                           json={"status": "disabled"}, timeout=15)
        assert r.status_code == 403

    def test_cannot_remove_self(self, sa_headers):
        me = requests.get(f"{BASE_URL}/api/auth/me", headers=sa_headers, timeout=15).json()
        r = requests.delete(f"{BASE_URL}/api/console/users/{me['id']}", headers=sa_headers, timeout=15)
        assert r.status_code == 403

    def test_owner_email_protected(self, sa_headers):
        users = requests.get(f"{BASE_URL}/api/console/users", headers=sa_headers, timeout=15).json()["users"]
        owner = next(u for u in users if u["email"] == SA_EMAIL)
        r = requests.patch(f"{BASE_URL}/api/console/users/{owner['id']}", headers=sa_headers,
                           json={"email": "someoneelse@example.com"}, timeout=15)
        assert r.status_code == 403

    def test_email_collision_on_patch(self, sa_headers, created_cleanup):
        uid1 = _make_user(sa_headers, created_cleanup)
        uid2 = _make_user(sa_headers, created_cleanup)
        u1 = requests.get(f"{BASE_URL}/api/console/users", headers=sa_headers, timeout=15).json()["users"]
        em1 = next(x["email"] for x in u1 if x["id"] == uid1)
        r = requests.patch(f"{BASE_URL}/api/console/users/{uid2}", headers=sa_headers,
                           json={"email": em1}, timeout=15)
        assert r.status_code == 409

    def test_reset_password(self, sa_headers, created_cleanup):
        uid = _make_user(sa_headers, created_cleanup)
        em = _get_user(sa_headers, uid)["email"]
        r = requests.post(f"{BASE_URL}/api/console/users/{uid}/reset-password",
                          headers=sa_headers, timeout=15)
        assert r.status_code == 200
        temp = r.json()["temporary_password"]
        lr = requests.post(f"{BASE_URL}/api/auth/login",
                           json={"email": em, "password": temp}, timeout=15)
        assert lr.status_code == 200

    def test_clear_pin_409_when_none(self, sa_headers, created_cleanup):
        uid = _make_user(sa_headers, created_cleanup)
        r = requests.delete(f"{BASE_URL}/api/console/users/{uid}/pin",
                            headers=sa_headers, timeout=15)
        assert r.status_code == 409


def _make_user(sa_headers, cleanup, perms=None):
    em = _unique_email("x")
    body = {"name": "TEST U", "email": em, "role": "staff", "staff_permissions": perms or []}
    r = requests.post(f"{BASE_URL}/api/console/users", headers=sa_headers, json=body, timeout=15)
    assert r.status_code == 201, r.text
    uid = r.json()["user"]["id"]
    cleanup["users"].append(uid)
    return uid


def _get_user(sa_headers, uid):
    users = requests.get(f"{BASE_URL}/api/console/users", headers=sa_headers, timeout=15).json()["users"]
    return next(u for u in users if u["id"] == uid)


# ---------- disabled login ----------
class TestDisabledLogin:
    def test_disabled_blocks_login_and_token_invalid(self, sa_headers, created_cleanup):
        em = _unique_email("disabled")
        body = {"name": "TEST Dis", "email": em, "role": "staff"}
        r = requests.post(f"{BASE_URL}/api/console/users", headers=sa_headers, json=body, timeout=15)
        assert r.status_code == 201
        uid = r.json()["user"]["id"]
        temp = r.json()["temporary_password"]
        created_cleanup["users"].append(uid)

        # Login works initially
        lr = requests.post(f"{BASE_URL}/api/auth/login",
                           json={"email": em, "password": temp}, timeout=15)
        assert lr.status_code == 200
        user_token = lr.json()["token"]
        # /auth/me works
        me = requests.get(f"{BASE_URL}/api/auth/me",
                          headers={"Authorization": f"Bearer {user_token}"}, timeout=15)
        assert me.status_code == 200

        # Disable
        pr = requests.patch(f"{BASE_URL}/api/console/users/{uid}", headers=sa_headers,
                            json={"status": "disabled"}, timeout=15)
        assert pr.status_code == 200
        assert pr.json()["user"]["status"] == "disabled"

        # Login returns 403
        lr2 = requests.post(f"{BASE_URL}/api/auth/login",
                            json={"email": em, "password": temp}, timeout=15)
        assert lr2.status_code == 403, lr2.text
        assert "disabled" in lr2.text.lower()

        # Existing JWT -> 401 on /auth/me
        me2 = requests.get(f"{BASE_URL}/api/auth/me",
                           headers={"Authorization": f"Bearer {user_token}"}, timeout=15)
        assert me2.status_code == 401

        # Re-enable restores login
        pr3 = requests.patch(f"{BASE_URL}/api/console/users/{uid}", headers=sa_headers,
                             json={"status": "active"}, timeout=15)
        assert pr3.status_code == 200
        lr3 = requests.post(f"{BASE_URL}/api/auth/login",
                            json={"email": em, "password": temp}, timeout=15)
        assert lr3.status_code == 200


# ---------- non-SA 403 ----------
class TestNonSAForbidden:
    def test_non_sa_cannot_access_console(self, sa_headers, created_cleanup):
        em = _unique_email("nonsa")
        r = requests.post(f"{BASE_URL}/api/console/users", headers=sa_headers,
                          json={"name": "TEST NS", "email": em, "role": "staff"}, timeout=15)
        uid = r.json()["user"]["id"]
        temp = r.json()["temporary_password"]
        created_cleanup["users"].append(uid)
        tok = requests.post(f"{BASE_URL}/api/auth/login",
                            json={"email": em, "password": temp}, timeout=15).json()["token"]
        H = {"Authorization": f"Bearer {tok}"}

        for path in ["/api/console/meta", "/api/console/users", "/api/console/partners",
                     "/api/console/residents", "/api/console/audit"]:
            resp = requests.get(f"{BASE_URL}{path}", headers=H, timeout=15)
            assert resp.status_code == 403, f"{path} returned {resp.status_code}"

        # Legacy /api/admin/users POST should also be SA-only
        r2 = requests.post(f"{BASE_URL}/api/admin/users", headers=H,
                           json={"name": "x", "email": "y@z.com", "password": "zzzzzzzz"}, timeout=15)
        assert r2.status_code == 403


# ---------- partners ----------
class TestPartners:
    def test_list_partners(self, sa_headers):
        r = requests.get(f"{BASE_URL}/api/console/partners", headers=sa_headers, timeout=15)
        assert r.status_code == 200
        assert "partners" in r.json()

    def test_patch_partner_bad_type_and_status(self, sa_headers):
        plist = requests.get(f"{BASE_URL}/api/console/partners", headers=sa_headers, timeout=15).json()["partners"]
        if not plist:
            pytest.skip("No partners seeded")
        pid = plist[0]["id"]
        r = requests.patch(f"{BASE_URL}/api/console/partners/{pid}", headers=sa_headers,
                           json={"type": "bogus"}, timeout=15)
        assert r.status_code == 422
        r2 = requests.patch(f"{BASE_URL}/api/console/partners/{pid}", headers=sa_headers,
                            json={"status": "weird"}, timeout=15)
        assert r2.status_code == 422

    def test_partner_unknown_permission(self, sa_headers):
        plist = requests.get(f"{BASE_URL}/api/console/partners", headers=sa_headers, timeout=15).json()["partners"]
        if not plist:
            pytest.skip("No partners seeded")
        pid = plist[0]["id"]
        r = requests.patch(f"{BASE_URL}/api/console/partners/{pid}", headers=sa_headers,
                           json={"permissions": {"not_a_real_perm": True}}, timeout=15)
        assert r.status_code == 422


# ---------- residents ----------
class TestResidents:
    def test_list_residents(self, sa_headers):
        r = requests.get(f"{BASE_URL}/api/console/residents", headers=sa_headers, timeout=15)
        assert r.status_code == 200
        rows = r.json()["residents"]
        assert isinstance(rows, list)
        if rows:
            assert "portal_active" in rows[0]

    def test_status_change_requires_reason(self, sa_headers):
        rows = requests.get(f"{BASE_URL}/api/console/residents", headers=sa_headers, timeout=15).json()["residents"]
        if not rows:
            pytest.skip("No residents")
        rid = rows[0]["id"]
        cur_status = rows[0].get("status")
        # Pick a different status
        meta = requests.get(f"{BASE_URL}/api/console/meta", headers=sa_headers, timeout=15).json()
        other = next((s for s in meta["resident_statuses"] if s != cur_status), None)
        if not other:
            pytest.skip("No alternate status")
        r = requests.patch(f"{BASE_URL}/api/console/residents/{rid}", headers=sa_headers,
                           json={"status": other}, timeout=15)
        assert r.status_code == 422

    def test_revoke_portal_link_409_when_none(self, sa_headers):
        rows = requests.get(f"{BASE_URL}/api/console/residents", headers=sa_headers, timeout=15).json()["residents"]
        inactive = next((x for x in rows if not x.get("portal_active")), None)
        if not inactive:
            pytest.skip("All residents have active portal link")
        r = requests.delete(f"{BASE_URL}/api/console/residents/{inactive['id']}/portal-link",
                            headers=sa_headers, timeout=15)
        assert r.status_code == 409


# ---------- audit ----------
class TestAudit:
    def test_audit_lists_recent_entries(self, sa_headers, created_cleanup):
        # Create a user to force an entry
        uid = _make_user(sa_headers, created_cleanup)
        r = requests.get(f"{BASE_URL}/api/console/audit?kind=staff&target_id={uid}",
                         headers=sa_headers, timeout=15)
        assert r.status_code == 200
        entries = r.json()["entries"]
        assert any(e["action"] == "created" for e in entries)
        # No raw password leak
        for e in entries:
            for k, v in (e.get("changes") or {}).items():
                if isinstance(v, dict):
                    assert "password" not in str(k).lower() or v.get("to") == "***" or v.get("from") == "***"


# ---------- db manager ----------
class TestDBManagerEdit:
    def test_raw_locked_field_blocked(self, sa_headers):
        # Pick any collection with at least one row
        colls = requests.get(f"{BASE_URL}/api/admin/db/collections", headers=sa_headers, timeout=15).json()["collections"]
        pick = next((c for c in colls if c["total"] > 0), None)
        if not pick:
            pytest.skip("No DB rows available")
        coll = pick["collection"]
        rows = requests.get(f"{BASE_URL}/api/admin/db/collections/{coll}?limit=1&include_archived=true",
                            headers=sa_headers, timeout=15).json()["rows"]
        if not rows:
            pytest.skip("No rows")
        rid = rows[0]["id"]
        raw = requests.get(f"{BASE_URL}/api/admin/db/collections/{coll}/{rid}/raw",
                           headers=sa_headers, timeout=15)
        assert raw.status_code == 200
        assert "id" in raw.json()["locked_fields"]
        # Try editing a locked field
        r = requests.patch(f"{BASE_URL}/api/admin/db/collections/{coll}/{rid}",
                           headers=sa_headers, json={"fields": {"id": "other"}}, timeout=15)
        assert r.status_code == 422

    def test_edit_nothing_changed(self, sa_headers):
        colls = requests.get(f"{BASE_URL}/api/admin/db/collections", headers=sa_headers, timeout=15).json()["collections"]
        pick = next((c for c in colls if c["total"] > 0), None)
        if not pick:
            pytest.skip("No DB rows")
        coll = pick["collection"]
        rows = requests.get(f"{BASE_URL}/api/admin/db/collections/{coll}?limit=1&include_archived=true",
                            headers=sa_headers, timeout=15).json()["rows"]
        if not rows:
            pytest.skip("No rows")
        rid = rows[0]["id"]
        raw = requests.get(f"{BASE_URL}/api/admin/db/collections/{coll}/{rid}/raw",
                           headers=sa_headers, timeout=15).json()["row"]
        # Pick an existing non-locked key to resend same value
        key = next((k for k in raw.keys() if k not in {"_id", "id", "archived", "archived_at",
                                                        "archived_by", "password_hash", "pin_hash"}), None)
        if not key:
            pytest.skip("No editable field")
        r = requests.patch(f"{BASE_URL}/api/admin/db/collections/{coll}/{rid}",
                           headers=sa_headers, json={"fields": {key: raw[key]}}, timeout=15)
        assert r.status_code == 400
