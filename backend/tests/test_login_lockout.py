"""Iteration 13: brute-force lockout tests for /api/auth/login and /api/auth/pin/login."""
import os
import re
import uuid
from pathlib import Path

import pytest
import requests
from dotenv import dotenv_values
from pymongo import MongoClient

frontend_env = dotenv_values("/app/frontend/.env")
backend_env = dotenv_values("/app/backend/.env")
base_url = os.environ.get("REACT_APP_BACKEND_URL") or frontend_env.get("REACT_APP_BACKEND_URL")
if not base_url:
    raise RuntimeError("REACT_APP_BACKEND_URL missing")
BASE_URL = base_url.rstrip("/")

MONGO_URL = os.environ.get("MONGO_URL") or backend_env.get("MONGO_URL")
DB_NAME = os.environ.get("DB_NAME") or backend_env.get("DB_NAME")


@pytest.fixture(scope="session")
def mongo_db():
    c = MongoClient(MONGO_URL)
    yield c[DB_NAME]
    c.close()


@pytest.fixture(scope="session")
def creds():
    p = Path("/app/memory/test_credentials.md")
    if not p.exists():
        pytest.skip("missing test_credentials.md")
    t = p.read_text()
    e = re.search(r'(?im)^\s*(?:[-*]\s*)?\**Email\**\s*:\s*\**\s*`?([^`\s*]+)', t)
    pw = re.search(r'(?im)^\s*(?:[-*]\s*)?\**Password\**\s*:\s*\**\s*`?([^`\s*]+)', t)
    if not e or not pw:
        pytest.skip("no creds parsed")
    return {"email": e.group(1), "password": pw.group(1)}


@pytest.fixture
def client():
    s = requests.Session()
    s.headers.update({"Content-Type": "application/json"})
    return s


@pytest.fixture
def throwaway(mongo_db):
    """Random email; cleans its login_attempts doc afterwards."""
    email = f"lockout-test-{uuid.uuid4().hex[:10]}@example.com"
    yield email
    mongo_db.login_attempts.delete_one({"email": email})


def _login(client, email, password):
    return client.post(f"{BASE_URL}/api/auth/login", json={"email": email, "password": password})


def _pin_login(client, email, pin):
    return client.post(f"{BASE_URL}/api/auth/pin/login", json={"email": email, "pin": pin})


# ---------- health ----------
def test_health(client):
    r = client.get(f"{BASE_URL}/api/")
    assert r.status_code == 200, r.text


# ---------- password login lockout ----------
class TestPasswordLockout:
    def test_five_401_then_423(self, client, throwaway):
        for i in range(5):
            r = _login(client, throwaway, "wrong-pass")
            assert r.status_code == 401, f"attempt {i+1}: {r.status_code} {r.text}"
            assert r.json()["detail"] == "Invalid credentials"
        r6 = _login(client, throwaway, "wrong-pass")
        assert r6.status_code == 423, f"expected 423, got {r6.status_code} {r6.text}"
        detail = r6.json()["detail"]
        assert "Account locked" in detail, detail
        assert "minutes" in detail, detail

    def test_correct_password_still_locked(self, client, creds, mongo_db):
        email = creds["email"]
        try:
            for _ in range(5):
                assert _login(client, email, "definitely-wrong").status_code == 401
            r6 = _login(client, email, "definitely-wrong")
            assert r6.status_code == 423, r6.text
            # Correct password must ALSO be rejected with 423
            r_ok = _login(client, email, creds["password"])
            assert r_ok.status_code == 423, f"lockout bypassed with correct password: {r_ok.status_code} {r_ok.text}"
            assert "Account locked" in r_ok.json()["detail"]
        finally:
            mongo_db.login_attempts.delete_one({"email": email.lower()})
        # after cleanup real login works again
        r = _login(client, email, creds["password"])
        assert r.status_code == 200, r.text
        assert r.json()["user"]["email"] == email.lower()

    def test_success_resets_counter(self, client, creds, mongo_db):
        email = creds["email"]
        try:
            mongo_db.login_attempts.delete_one({"email": email.lower()})
            for _ in range(3):
                assert _login(client, email, "nope-nope").status_code == 401
            doc = mongo_db.login_attempts.find_one({"email": email.lower()})
            assert doc and doc["count"] == 3, doc
            ok = _login(client, email, creds["password"])
            assert ok.status_code == 200, ok.text
            assert mongo_db.login_attempts.find_one({"email": email.lower()}) is None, "counter not cleared"
            # 5 more failures -> all 401 (no premature lockout)
            for i in range(5):
                r = _login(client, email, "nope-nope")
                assert r.status_code == 401, f"attempt {i+1} got {r.status_code}"
        finally:
            mongo_db.login_attempts.delete_one({"email": email.lower()})

    def test_lockout_document_shape(self, client, throwaway, mongo_db):
        for _ in range(5):
            _login(client, throwaway, "wrong-pass")
        doc = mongo_db.login_attempts.find_one({"email": throwaway})
        assert doc is not None
        for field in ("email", "count", "last_attempt_at", "locked_until"):
            assert field in doc, f"{field} missing from {doc}"
        assert doc["count"] == 5
        assert isinstance(doc["locked_until"], str)
        assert isinstance(doc["last_attempt_at"], str)


# ---------- pin login lockout ----------
class TestPinLockout:
    def test_wrong_pin_five_401_then_423(self, client, throwaway):
        for i in range(5):
            r = _pin_login(client, throwaway, "000000")
            assert r.status_code == 401, f"attempt {i+1}: {r.status_code} {r.text}"
            assert r.json()["detail"] == "Invalid PIN or email"
        r6 = _pin_login(client, throwaway, "000000")
        assert r6.status_code == 423, r6.text
        assert "Account locked" in r6.json()["detail"]

    @pytest.mark.parametrize("bad_pin", ["12345", "abcdef"])
    def test_malformed_pin_401_and_counts(self, client, mongo_db, bad_pin):
        email = f"lockout-test-{uuid.uuid4().hex[:10]}@example.com"
        try:
            r = _pin_login(client, email, bad_pin)
            assert r.status_code == 401, f"{bad_pin}: {r.status_code} {r.text}"
            assert r.json()["detail"] == "Invalid PIN or email"
            doc = mongo_db.login_attempts.find_one({"email": email})
            assert doc and doc["count"] == 1, f"malformed pin not counted: {doc}"
            for _ in range(4):
                assert _pin_login(client, email, bad_pin).status_code == 401
            assert _pin_login(client, email, bad_pin).status_code == 423
        finally:
            mongo_db.login_attempts.delete_one({"email": email})


# ---------- mongo index ----------
def test_login_attempts_unique_index(mongo_db):
    idx = mongo_db.login_attempts.index_information()
    assert any(
        v.get("key") == [("email", 1)] and v.get("unique") for v in idx.values()
    ), f"no unique index on email: {idx}"


# ---------- regressions ----------
class TestRegressions:
    def test_normal_login_and_me(self, client, creds, mongo_db):
        mongo_db.login_attempts.delete_one({"email": creds["email"].lower()})
        r = _login(client, creds["email"], creds["password"])
        assert r.status_code == 200, r.text
        token = r.json()["token"]
        assert isinstance(token, str) and token
        me = client.get(f"{BASE_URL}/api/auth/me", headers={"Authorization": f"Bearer {token}"})
        assert me.status_code == 200, me.text
        assert me.json()["email"] == creds["email"].lower()

    def test_bcrypt_hash_format(self, mongo_db, creds):
        user = mongo_db.users.find_one({"email": creds["email"].lower()})
        assert user is not None
        assert user["password_hash"].startswith("$2b$"), user["password_hash"][:10]

    def test_forgot_password_flow(self, client, mongo_db, creds):
        r = client.post(f"{BASE_URL}/api/auth/forgot-password", json={"email": creds["email"]})
        assert r.status_code == 200, r.text
        assert r.json().get("success") is True
        user = mongo_db.users.find_one({"email": creds["email"].lower()})
        tok = mongo_db.password_reset_tokens.find_one(
            {"user_id": user["id"], "used_at": None}, sort=[("created_at", -1)]
        )
        assert tok is not None, "no reset token persisted"
        # unknown email must not leak
        r2 = client.post(f"{BASE_URL}/api/auth/forgot-password", json={"email": f"nope-{uuid.uuid4().hex}@x.com"})
        assert r2.status_code == 200
        assert r2.json().get("success") is True

    def test_reset_password_invalid_token(self, client):
        r = client.post(f"{BASE_URL}/api/auth/reset-password", json={"token": "bogus", "new_password": "Whatever123!"})
        assert r.status_code in (400, 401, 404), r.status_code

    def test_pin_set_login_delete_cycle(self, client, creds, mongo_db):
        mongo_db.login_attempts.delete_one({"email": creds["email"].lower()})
        token = _login(client, creds["email"], creds["password"]).json()["token"]
        h = {"Authorization": f"Bearer {token}"}
        try:
            s = client.post(f"{BASE_URL}/api/auth/pin/set", json={"pin": "246813"}, headers=h)
            assert s.status_code == 200, s.text
            assert s.json()["has_pin"] is True
            st = client.get(f"{BASE_URL}/api/auth/pin/status", headers=h)
            assert st.status_code == 200 and st.json()["has_pin"] is True
            pl = _pin_login(client, creds["email"], "246813")
            assert pl.status_code == 200, pl.text
            assert pl.json()["user"]["has_pin"] is True
        finally:
            d = client.delete(f"{BASE_URL}/api/auth/pin", headers=h)
            assert d.status_code == 200, d.text
            assert d.json()["has_pin"] is False
            mongo_db.login_attempts.delete_one({"email": creds["email"].lower()})
