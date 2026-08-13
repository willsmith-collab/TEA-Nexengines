"""
Iteration 15 — Staff / User management CRUD tests for /api/admin/users.
Run serially: python -m pytest tests/test_admin_users.py -q -n 0
(the users collection is global state).
"""
import os
import re
from pathlib import Path

import pytest
import requests
from dotenv import dotenv_values

frontend_env = dotenv_values("/app/frontend/.env")
base_url = os.environ.get("REACT_APP_BACKEND_URL") or frontend_env.get("REACT_APP_BACKEND_URL")
if not base_url:
    raise RuntimeError("REACT_APP_BACKEND_URL missing")
BASE_URL = base_url.rstrip("/")
API = f"{BASE_URL}/api"

OWNER_EMAIL = "william@nexengines.com"
OWNER_PW = "qz4CDXZirHsKDuMM9mHoLg"
PARTNER_EMAIL = "RFH75@yahoo.com"
PARTNER_PW = "Nexengines2024!"

TEST_EMAIL_A = "testadmin@example.com"
TEST_EMAIL_B = "qa-reset-target@example.com"


def _login(email, password):
    return requests.post(f"{API}/auth/login", json={"email": email, "password": password}, timeout=30)


@pytest.fixture(scope="module")
def owner_token():
    r = _login(OWNER_EMAIL, OWNER_PW)
    if r.status_code != 200:
        pytest.fail(f"Owner login failed {r.status_code}: {r.text[:300]}")
    return r.json()["token"]


@pytest.fixture(scope="module")
def client(owner_token):
    s = requests.Session()
    s.headers.update({"Content-Type": "application/json", "Authorization": f"Bearer {owner_token}"})
    return s


@pytest.fixture(scope="module", autouse=True)
def cleanup(client):
    yield
    r = client.get(f"{API}/admin/users", timeout=30)
    if r.status_code == 200:
        for u in r.json().get("users", []):
            if u["email"] in (TEST_EMAIL_A, TEST_EMAIL_B, "qa-test-e2e@example.com", "test qa"):
                client.delete(f"{API}/admin/users/{u['id']}", timeout=30)
    # Restore Robert's password
    rob = None
    r = client.get(f"{API}/admin/users", timeout=30)
    for u in r.json().get("users", []):
        if u["email"] == PARTNER_EMAIL.lower():
            rob = u
    if rob and _login(PARTNER_EMAIL, PARTNER_PW).status_code != 200:
        client.post(f"{API}/admin/users/{rob['id']}/reset-password", json={"new_password": PARTNER_PW}, timeout=30)


# ---------- Auth: seeded partner account ----------
class TestPartnerLogin:
    def test_partner_login_case_insensitive(self):
        r = _login(PARTNER_EMAIL, PARTNER_PW)
        assert r.status_code == 200, r.text[:300]
        d = r.json()
        assert isinstance(d.get("token"), str) and len(d["token"]) > 10
        u = d["user"]
        assert u["email"] == "rfh75@yahoo.com"
        assert u["name"] == "Robert Hatch"
        assert u["role"] == "admin"
        assert "password_hash" not in u and "pin_hash" not in u

    def test_partner_login_lowercase_email(self):
        r = _login("rfh75@yahoo.com", PARTNER_PW)
        assert r.status_code == 200

    def test_partner_bcrypt_hash_format(self):
        # verify hash format via direct mongo read
        import asyncio
        from motor.motor_asyncio import AsyncIOMotorClient
        mongo_env = dotenv_values("/app/backend/.env")
        url = os.environ.get("MONGO_URL") or mongo_env.get("MONGO_URL")
        dbname = os.environ.get("DB_NAME") or mongo_env.get("DB_NAME")

        async def go():
            c = AsyncIOMotorClient(url)
            try:
                return await c[dbname].users.find_one({"email": "rfh75@yahoo.com"})
            finally:
                c.close()
        doc = asyncio.get_event_loop().run_until_complete(go()) if False else asyncio.run(go())
        assert doc is not None, "Robert Hatch not seeded in DB"
        assert doc["password_hash"].startswith("$2b$"), doc["password_hash"][:10]


# ---------- GET /admin/users ----------
class TestListUsers:
    def test_requires_auth(self):
        r = requests.get(f"{API}/admin/users", timeout=30)
        assert r.status_code in (401, 403), r.status_code

    def test_list_users(self, client):
        r = client.get(f"{API}/admin/users", timeout=30)
        assert r.status_code == 200, r.text[:300]
        d = r.json()
        assert "users" in d and isinstance(d["users"], list)
        assert len(d["users"]) >= 2
        emails = [u["email"] for u in d["users"]]
        assert OWNER_EMAIL in emails
        assert "rfh75@yahoo.com" in emails
        for u in d["users"]:
            for k in ("id", "email", "name", "role", "has_pin", "created_at"):
                assert k in u, f"missing {k} in {u}"
            assert "password_hash" not in u
            assert "pin_hash" not in u
            assert "_id" not in u
        names = [u["name"] for u in d["users"]]
        assert "William O. Smith" in names
        assert "Robert Hatch" in names

    def test_has_pin_reflects_db_state(self, client):
        """has_pin must be True for a user that actually has pin_hash in DB."""
        import asyncio
        from motor.motor_asyncio import AsyncIOMotorClient
        mongo_env = dotenv_values("/app/backend/.env")
        url = os.environ.get("MONGO_URL") or mongo_env.get("MONGO_URL")
        dbname = os.environ.get("DB_NAME") or mongo_env.get("DB_NAME")

        async def go():
            c = AsyncIOMotorClient(url)
            try:
                return await c[dbname].users.find({}, {"_id": 0, "id": 1, "pin_hash": 1}).to_list(50)
            finally:
                c.close()
        docs = asyncio.run(go())
        db_pins = {d["id"]: bool(d.get("pin_hash")) for d in docs}
        api_users = client.get(f"{API}/admin/users", timeout=30).json()["users"]
        mismatches = [(u["id"], u["has_pin"], db_pins.get(u["id"])) for u in api_users
                      if u["has_pin"] != db_pins.get(u["id"])]
        assert not mismatches, f"has_pin mismatch (api, db): {mismatches}"


# ---------- POST /admin/users ----------
class TestCreateUser:
    def test_requires_auth(self):
        r = requests.post(f"{API}/admin/users", json={"name": "X", "email": "x@x.com", "password": "abcdefgh"}, timeout=30)
        assert r.status_code in (401, 403)

    def test_short_password_400(self, client):
        r = client.post(f"{API}/admin/users", json={"name": "Test Admin", "email": TEST_EMAIL_A, "password": "ShortPw"}, timeout=30)
        assert r.status_code == 400, r.text[:300]
        assert "at least 8 characters" in r.json()["detail"]

    def test_invalid_email_422(self, client):
        r = client.post(f"{API}/admin/users", json={"name": "Test", "email": "not-an-email", "password": "TestPass123"}, timeout=30)
        assert r.status_code == 422

    def test_create_and_verify_persistence(self, client):
        r = client.post(f"{API}/admin/users", json={"name": "Test Admin", "email": TEST_EMAIL_A, "password": "TestPass123"}, timeout=30)
        assert r.status_code == 200, r.text[:300]
        d = r.json()
        assert d["success"] is True
        u = d["user"]
        assert u["email"] == TEST_EMAIL_A
        assert u["name"] == "Test Admin"
        assert u["role"] == "admin"
        assert isinstance(u["id"], str)
        assert "password_hash" not in u

        listed = client.get(f"{API}/admin/users", timeout=30).json()["users"]
        match = [x for x in listed if x["email"] == TEST_EMAIL_A]
        assert len(match) == 1
        assert match[0]["name"] == "Test Admin"

        # new user can log in
        lr = _login(TEST_EMAIL_A, "TestPass123")
        assert lr.status_code == 200, lr.text[:300]

    def test_duplicate_email_409(self, client):
        r = client.post(f"{API}/admin/users", json={"name": "Dup", "email": TEST_EMAIL_A, "password": "TestPass123"}, timeout=30)
        assert r.status_code == 409, r.text[:300]
        assert "already exists" in r.json()["detail"]

    def test_duplicate_email_different_case_409(self, client):
        r = client.post(f"{API}/admin/users", json={"name": "Dup", "email": TEST_EMAIL_A.upper(), "password": "TestPass123"}, timeout=30)
        assert r.status_code == 409, f"case-variant duplicate not blocked: {r.status_code} {r.text[:200]}"


# ---------- reset-password ----------
class TestResetPassword:
    @pytest.fixture(scope="class")
    def target(self, client):
        client_users = client.get(f"{API}/admin/users", timeout=30).json()["users"]
        for u in client_users:
            if u["email"] == TEST_EMAIL_B:
                return u
        r = client.post(f"{API}/admin/users", json={"name": "Reset Target", "email": TEST_EMAIL_B, "password": "OldPass123"}, timeout=30)
        assert r.status_code == 200, r.text[:300]
        return r.json()["user"]

    def test_requires_auth(self, target):
        r = requests.post(f"{API}/admin/users/{target['id']}/reset-password", json={"new_password": "abcdefgh"}, timeout=30)
        assert r.status_code in (401, 403)

    def test_short_password_400(self, client, target):
        r = client.post(f"{API}/admin/users/{target['id']}/reset-password", json={"new_password": "short"}, timeout=30)
        assert r.status_code == 400
        assert "at least 8 characters" in r.json()["detail"]

    def test_nonexistent_user_404(self, client):
        r = client.post(f"{API}/admin/users/nonexistent-id-xyz/reset-password", json={"new_password": "ValidPass123"}, timeout=30)
        assert r.status_code == 404, r.text[:300]

    def test_reset_changes_login(self, client, target):
        assert _login(TEST_EMAIL_B, "OldPass123").status_code == 200
        r = client.post(f"{API}/admin/users/{target['id']}/reset-password", json={"new_password": "BrandNew456"}, timeout=30)
        assert r.status_code == 200, r.text[:300]
        assert r.json()["success"] is True
        assert _login(TEST_EMAIL_B, "OldPass123").status_code == 401
        assert _login(TEST_EMAIL_B, "BrandNew456").status_code == 200


# ---------- DELETE ----------
class TestDeleteUser:
    def test_requires_auth(self, client):
        users = client.get(f"{API}/admin/users", timeout=30).json()["users"]
        uid = users[0]["id"]
        r = requests.delete(f"{API}/admin/users/{uid}", timeout=30)
        assert r.status_code in (401, 403)

    def test_self_delete_blocked_400(self, client):
        me = client.get(f"{API}/auth/me", timeout=30).json()
        r = client.delete(f"{API}/admin/users/{me['id']}", timeout=30)
        assert r.status_code == 400, r.text[:300]
        assert "your own account" in r.json()["detail"]
        # still present
        emails = [u["email"] for u in client.get(f"{API}/admin/users", timeout=30).json()["users"]]
        assert OWNER_EMAIL in emails

    def test_nonexistent_404(self, client):
        r = client.delete(f"{API}/admin/users/nonexistent-id-xyz", timeout=30)
        assert r.status_code == 404

    def test_delete_other_and_verify_removal(self, client):
        r = client.post(f"{API}/admin/users", json={"name": "Delete Me", "email": "qa-delete-me@example.com", "password": "TestPass123"}, timeout=30)
        assert r.status_code == 200
        uid = r.json()["user"]["id"]
        dr = client.delete(f"{API}/admin/users/{uid}", timeout=30)
        assert dr.status_code == 200, dr.text[:300]
        assert dr.json()["success"] is True
        emails = [u["email"] for u in client.get(f"{API}/admin/users", timeout=30).json()["users"]]
        assert "qa-delete-me@example.com" not in emails
        assert _login("qa-delete-me@example.com", "TestPass123").status_code == 401


# ---------- Regression: partner password still valid at end ----------
class TestRegression:
    def test_owner_and_partner_still_work(self):
        assert _login(OWNER_EMAIL, OWNER_PW).status_code == 200
        assert _login(PARTNER_EMAIL, PARTNER_PW).status_code == 200

    def test_cors_credentials_config(self):
        r = requests.options(f"{API}/admin/users", headers={
            "Origin": BASE_URL, "Access-Control-Request-Method": "GET",
        }, timeout=30)
        acao = r.headers.get("access-control-allow-origin")
        acac = r.headers.get("access-control-allow-credentials")
        # Wildcard origin + credentials is an invalid combo per spec
        assert not (acao == "*" and acac == "true"), f"invalid CORS: origin={acao} credentials={acac}"
