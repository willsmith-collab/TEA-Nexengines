"""Auth feature tests: forgot-password / reset-password lifecycle, PIN lifecycle,
multi-admin seeding, TTL index, and password-login regression.

Runs against the public preview URL (REACT_APP_BACKEND_URL) and inspects MongoDB
directly via MONGO_URL for token/user document verification.
"""
import os
import re
from datetime import datetime, timezone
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
API = f"{BASE_URL}/api"

MONGO_URL = os.environ.get("MONGO_URL") or backend_env.get("MONGO_URL")
DB_NAME = os.environ.get("DB_NAME") or backend_env.get("DB_NAME")


# ---------- fixtures ----------
@pytest.fixture(scope="session")
def mongo():
    c = MongoClient(MONGO_URL)
    yield c[DB_NAME]
    c.close()


@pytest.fixture(scope="session")
def creds():
    p = Path("/app/memory/test_credentials.md")
    if not p.exists():
        pytest.skip("missing test_credentials.md")
    txt = p.read_text()
    e = re.search(r'(?im)^\s*[-*]?\s*\*\*Email:\*\*\s*`?([^`\s]+)', txt)
    pw = re.search(r'(?im)^\s*[-*]?\s*\*\*Password:\*\*\s*`?([^`\s]+)', txt)
    if not e or not pw:
        pytest.skip("credentials not parseable")
    return {"email": e.group(1), "password": pw.group(1)}


@pytest.fixture(scope="session")
def client():
    s = requests.Session()
    s.headers.update({"Content-Type": "application/json"})
    return s


@pytest.fixture
def token(client, creds):
    r = client.post(f"{API}/auth/login", json=creds, timeout=30)
    if r.status_code != 200:
        pytest.fail(f"login failed {r.status_code}: {r.text[:300]}")
    return r.json()["token"]


def bearer(t):
    return {"Authorization": f"Bearer {t}", "Content-Type": "application/json"}


def latest_token_doc(mongo, email):
    return mongo.password_reset_tokens.find_one({"email": email}, sort=[("created_at", -1)])


# ---------- health / regression ----------
class TestRegression:
    def test_password_login_ok(self, client, creds):
        r = client.post(f"{API}/auth/login", json=creds, timeout=30)
        assert r.status_code == 200, r.text
        d = r.json()
        assert isinstance(d["token"], str) and len(d["token"]) > 20
        assert d["user"]["email"] == creds["email"]
        assert "has_pin" in d["user"]

    def test_bad_password_401(self, client, creds):
        r = client.post(f"{API}/auth/login", json={"email": creds["email"], "password": "wrong-pass-xyz"}, timeout=30)
        assert r.status_code == 401

    def test_admin_requires_auth(self, client):
        r = client.get(f"{API}/admin/briefs", timeout=30)
        assert r.status_code == 401

    def test_admin_with_auth(self, client, token):
        r = client.get(f"{API}/admin/briefs", headers=bearer(token), timeout=30)
        assert r.status_code == 200
        assert "items" in r.json()

    def test_me_endpoint_no_password_hash(self, client, token):
        r = client.get(f"{API}/auth/me", headers=bearer(token), timeout=30)
        assert r.status_code == 200
        d = r.json()
        assert "password_hash" not in d
        assert "_id" not in d


# ---------- bcrypt / seeding (playbook) ----------
class TestSeedAndHashes:
    def test_bcrypt_format(self, mongo, creds):
        u = mongo.users.find_one({"email": creds["email"]})
        assert u is not None, "primary admin not seeded"
        assert u["password_hash"].startswith("$2b$"), u["password_hash"][:10]

    def test_ttl_index_on_reset_tokens(self, mongo):
        idx = mongo.password_reset_tokens.index_information()
        ttl = [v for v in idx.values() if v.get("expireAfterSeconds") == 0
               and v["key"][0][0] == "expires_at"]
        assert ttl, f"no TTL index on expires_at, got {idx}"

    def test_token_unique_index(self, mongo):
        idx = mongo.password_reset_tokens.index_information()
        assert any(v["key"][0][0] == "token" and v.get("unique") for v in idx.values()), idx

    def test_multi_admin_slots_seeded(self, mongo):
        """ADMIN_EMAIL_2..5 slots, if configured, must exist as users."""
        missing = []
        for i in range(2, 6):
            e = backend_env.get(f"ADMIN_EMAIL_{i}") or os.environ.get(f"ADMIN_EMAIL_{i}")
            if e:
                if not mongo.users.find_one({"email": e.lower()}):
                    missing.append(e)
        assert not missing, f"configured admin slots not seeded: {missing}"


# ---------- forgot password ----------
class TestForgotPassword:
    def test_existing_email(self, client, creds):
        r = client.post(f"{API}/auth/forgot-password", json={"email": creds["email"]}, timeout=60)
        assert r.status_code == 200, r.text
        assert r.json() == {"success": True,
                            "message": "If that email is registered, a reset link has been sent."}

    def test_nonexistent_email_same_response(self, client):
        r = client.post(f"{API}/auth/forgot-password",
                        json={"email": "TEST_nobody_zzz@example.com"}, timeout=60)
        assert r.status_code == 200
        assert r.json() == {"success": True,
                            "message": "If that email is registered, a reset link has been sent."}

    def test_no_token_created_for_unknown_email(self, mongo):
        assert mongo.password_reset_tokens.find_one({"email": "TEST_nobody_zzz@example.com"}) is None

    def test_token_document_shape(self, client, creds, mongo):
        client.post(f"{API}/auth/forgot-password", json={"email": creds["email"]}, timeout=60)
        doc = latest_token_doc(mongo, creds["email"])
        assert doc is not None
        for f in ("token", "user_id", "email", "created_at", "expires_at", "used_at"):
            assert f in doc, f"missing field {f}"
        assert doc["used_at"] is None
        assert doc["email"] == creds["email"]
        exp = doc["expires_at"]
        if isinstance(exp, str):
            exp = datetime.fromisoformat(exp)
        if exp.tzinfo is None:
            exp = exp.replace(tzinfo=timezone.utc)
        delta_min = (exp - datetime.now(timezone.utc)).total_seconds() / 60
        assert 25 <= delta_min <= 31, f"expiry {delta_min} min ahead, expected ~30"
        assert isinstance(doc["expires_at"], datetime), \
            "expires_at must be a BSON date for the TTL index to work"

    def test_new_request_invalidates_prior_token(self, client, creds, mongo):
        client.post(f"{API}/auth/forgot-password", json={"email": creds["email"]}, timeout=60)
        old = latest_token_doc(mongo, creds["email"])["token"]
        client.post(f"{API}/auth/forgot-password", json={"email": creds["email"]}, timeout=60)
        assert mongo.password_reset_tokens.find_one({"token": old})["used_at"] is not None

    def test_invalid_email_format_422(self, client):
        r = client.post(f"{API}/auth/forgot-password", json={"email": "notanemail"}, timeout=30)
        assert r.status_code == 422


class TestResetPasswordValidation:
    def test_invalid_token(self, client):
        r = client.post(f"{API}/auth/reset-password",
                        json={"token": "BADTOKEN", "new_password": "longenough123"}, timeout=30)
        assert r.status_code == 400
        assert r.json()["detail"] == "Invalid or expired reset link"

    def test_short_password_with_valid_token(self, client, creds, mongo):
        client.post(f"{API}/auth/forgot-password", json={"email": creds["email"]}, timeout=60)
        tok = latest_token_doc(mongo, creds["email"])["token"]
        r = client.post(f"{API}/auth/reset-password", json={"token": tok, "new_password": "short"}, timeout=30)
        assert r.status_code == 400
        assert r.json()["detail"] == "Password must be at least 8 characters"
        # token must remain unused
        assert mongo.password_reset_tokens.find_one({"token": tok})["used_at"] is None


# ---------- full reset E2E (restores original password at the end) ----------
class TestResetE2E:
    def test_full_reset_cycle(self, client, creds, mongo):
        email = creds["email"]
        original = creds["password"]
        temp_pw = "TEST_tempPass123!"

        # (a) request reset
        r = client.post(f"{API}/auth/forgot-password", json={"email": email}, timeout=60)
        assert r.status_code == 200
        # (b) fetch token
        doc = latest_token_doc(mongo, email)
        tok = doc["token"]
        old_hash = mongo.users.find_one({"email": email})["password_hash"]

        # (c/d) reset
        r = client.post(f"{API}/auth/reset-password", json={"token": tok, "new_password": temp_pw}, timeout=30)
        assert r.status_code == 200, r.text
        assert r.json()["success"] is True

        # (e) hash updated
        new_hash = mongo.users.find_one({"email": email})["password_hash"]
        assert new_hash != old_hash
        assert new_hash.startswith("$2b$")

        # (f) used_at set
        assert mongo.password_reset_tokens.find_one({"token": tok})["used_at"] is not None

        # (g) reuse rejected
        r = client.post(f"{API}/auth/reset-password", json={"token": tok, "new_password": temp_pw}, timeout=30)
        assert r.status_code == 400
        assert r.json()["detail"] == "This reset link has already been used"

        # (h) new works, old fails
        assert client.post(f"{API}/auth/login", json={"email": email, "password": temp_pw}, timeout=30).status_code == 200
        assert client.post(f"{API}/auth/login", json={"email": email, "password": original}, timeout=30).status_code == 401

        # restore original password via the same flow
        client.post(f"{API}/auth/forgot-password", json={"email": email}, timeout=60)
        tok2 = latest_token_doc(mongo, email)["token"]
        r = client.post(f"{API}/auth/reset-password", json={"token": tok2, "new_password": original}, timeout=30)
        assert r.status_code == 200, f"RESTORE FAILED: {r.text}"
        assert client.post(f"{API}/auth/login", json={"email": email, "password": original}, timeout=30).status_code == 200, \
            "CRITICAL: original admin password not restored"


# ---------- PIN ----------
class TestPinValidation:
    def test_pin_login_no_pin_set(self, client, creds, mongo):
        mongo.users.update_one({"email": creds["email"]}, {"$unset": {"pin_hash": ""}})
        r = client.post(f"{API}/auth/pin/login", json={"email": creds["email"], "pin": "424242"}, timeout=30)
        assert r.status_code == 401
        assert r.json()["detail"] == "Invalid PIN or email"

    def test_pin_set_5_digits(self, client, token):
        r = client.post(f"{API}/auth/pin/set", json={"pin": "12345"}, headers=bearer(token), timeout=30)
        assert r.status_code == 400
        assert r.json()["detail"] == "PIN must be exactly 6 digits"

    def test_pin_set_alpha(self, client, token):
        r = client.post(f"{API}/auth/pin/set", json={"pin": "abcdef"}, headers=bearer(token), timeout=30)
        assert r.status_code == 400

    def test_pin_set_requires_auth(self, client):
        r = client.post(f"{API}/auth/pin/set", json={"pin": "424242"}, timeout=30)
        assert r.status_code == 401

    def test_pin_status_requires_auth(self, client):
        assert client.get(f"{API}/auth/pin/status", timeout=30).status_code == 401

    def test_pin_delete_requires_auth(self, client):
        assert client.delete(f"{API}/auth/pin", timeout=30).status_code == 401


class TestPinE2E:
    def test_pin_lifecycle(self, client, creds, token, mongo):
        email = creds["email"]
        # (b) set pin
        r = client.post(f"{API}/auth/pin/set", json={"pin": "424242"}, headers=bearer(token), timeout=30)
        assert r.status_code == 200, r.text
        assert r.json() == {"success": True, "has_pin": True}
        assert mongo.users.find_one({"email": email})["pin_hash"].startswith("$2b$")

        # (c/d) pin login
        r = client.post(f"{API}/auth/pin/login", json={"email": email, "pin": "424242"}, timeout=30)
        assert r.status_code == 200, r.text
        d = r.json()
        assert isinstance(d["token"], str) and len(d["token"]) > 20
        assert d["user"]["email"] == email
        assert d["user"]["has_pin"] is True
        # token from pin login must work on protected route
        assert client.get(f"{API}/auth/me", headers=bearer(d["token"]), timeout=30).status_code == 200

        # login response should now show has_pin true
        lr = client.post(f"{API}/auth/login", json=creds, timeout=30)
        assert lr.json()["user"]["has_pin"] is True

        # (e) wrong pin
        r = client.post(f"{API}/auth/pin/login", json={"email": email, "pin": "000000"}, timeout=30)
        assert r.status_code == 401
        assert r.json()["detail"] == "Invalid PIN or email"

        # (f) status
        r = client.get(f"{API}/auth/pin/status", headers=bearer(token), timeout=30)
        assert r.status_code == 200 and r.json() == {"has_pin": True}

        # (g) delete
        r = client.delete(f"{API}/auth/pin", headers=bearer(token), timeout=30)
        assert r.status_code == 200 and r.json() == {"success": True, "has_pin": False}
        assert "pin_hash" not in mongo.users.find_one({"email": email})

        # (h) pin login after delete
        r = client.post(f"{API}/auth/pin/login", json={"email": email, "pin": "424242"}, timeout=30)
        assert r.status_code == 401
        assert client.get(f"{API}/auth/pin/status", headers=bearer(token), timeout=30).json() == {"has_pin": False}


# ---------- playbook: brute force / CORS ----------
class TestPlaybookControls:
    def test_brute_force_lockout(self, client, creds):
        """Playbook expects lockout after 5 failed attempts."""
        codes = []
        for _ in range(6):
            codes.append(client.post(f"{API}/auth/login",
                                     json={"email": creds["email"], "password": "definitely-wrong"},
                                     timeout=30).status_code)
        assert 423 in codes or 429 in codes, f"no lockout/throttle after 6 failures: {codes}"

    def test_cors_credentials_explicit_origin(self, client):
        r = client.options(f"{API}/auth/login", headers={
            "Origin": BASE_URL,
            "Access-Control-Request-Method": "POST",
            "Access-Control-Request-Headers": "content-type",
        }, timeout=30)
        allow_origin = r.headers.get("access-control-allow-origin")
        assert allow_origin != "*", "wildcard origin with credentials is unsafe"
        assert allow_origin is not None
