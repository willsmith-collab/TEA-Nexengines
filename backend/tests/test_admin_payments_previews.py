"""Backend tests for NEX Admin/Payments/Previews (iteration 2)."""
import os
import uuid
import pytest
import requests

BASE_URL = os.environ["REACT_APP_BACKEND_URL"].rstrip("/") if os.environ.get("REACT_APP_BACKEND_URL") else "https://flow-enterprise-1.preview.emergentagent.com"
ADMIN_EMAIL = "william@nexengines.com"
ADMIN_PASSWORD = "qz4CDXZirHsKDuMM9mHoLg"


@pytest.fixture(scope="module")
def session():
    s = requests.Session()
    s.headers.update({"Content-Type": "application/json"})
    return s


@pytest.fixture(scope="module")
def token(session):
    r = session.post(f"{BASE_URL}/api/auth/login", json={"email": ADMIN_EMAIL, "password": ADMIN_PASSWORD})
    assert r.status_code == 200, r.text
    data = r.json()
    assert "token" in data and "user" in data
    assert data["user"]["email"] == ADMIN_EMAIL
    return data["token"]


@pytest.fixture(scope="module")
def auth_headers(token):
    return {"Authorization": f"Bearer {token}", "Content-Type": "application/json"}


# ---------------- AUTH ----------------
class TestAuth:
    def test_login_bad_password(self, session):
        r = session.post(f"{BASE_URL}/api/auth/login", json={"email": ADMIN_EMAIL, "password": "wrong"})
        assert r.status_code == 401

    def test_me_no_token(self, session):
        r = requests.get(f"{BASE_URL}/api/auth/me")
        assert r.status_code == 401

    def test_me_with_token(self, auth_headers):
        r = requests.get(f"{BASE_URL}/api/auth/me", headers=auth_headers)
        assert r.status_code == 200
        u = r.json()
        assert u["email"] == ADMIN_EMAIL
        assert u.get("role") == "admin"
        assert "password_hash" not in u


# ---------------- ADMIN BRIEFS ----------------
class TestAdminBriefs:
    _brief_id = None

    def test_list_unauth(self):
        r = requests.get(f"{BASE_URL}/api/admin/briefs")
        assert r.status_code == 401

    def test_seed_and_list(self, auth_headers, session):
        # seed a brief via public friction-audit
        payload = {
            "business_name": "TEST_Admin Co",
            "industry": "Logistics",
            "team_size": "5-10",
            "bottleneck": "TEST admin brief creation for backend test iteration 2",
            "timeline": "asap",
            "full_name": "Test Admin",
            "email": "test_admin@example.com",
        }
        r = session.post(f"{BASE_URL}/api/friction-audit", json=payload)
        assert r.status_code == 200
        TestAdminBriefs._brief_id = r.json()["id"]

        r2 = requests.get(f"{BASE_URL}/api/admin/briefs", headers=auth_headers)
        assert r2.status_code == 200
        data = r2.json()
        assert "count" in data and "items" in data
        assert any(b["id"] == TestAdminBriefs._brief_id for b in data["items"])

    def test_get_brief(self, auth_headers):
        r = requests.get(f"{BASE_URL}/api/admin/briefs/{TestAdminBriefs._brief_id}", headers=auth_headers)
        assert r.status_code == 200
        assert r.json()["id"] == TestAdminBriefs._brief_id

    def test_get_brief_404(self, auth_headers):
        r = requests.get(f"{BASE_URL}/api/admin/briefs/nonexistent-{uuid.uuid4()}", headers=auth_headers)
        assert r.status_code == 404

    def test_patch_brief(self, auth_headers):
        r = requests.patch(
            f"{BASE_URL}/api/admin/briefs/{TestAdminBriefs._brief_id}",
            headers=auth_headers,
            json={"status": "reviewed", "notes": "TEST notes", "consultation_fee": 599},
        )
        assert r.status_code == 200
        d = r.json()
        assert d["status"] == "reviewed"
        assert d["notes"] == "TEST notes"
        assert d["consultation_fee"] == 599

        # verify GET
        r2 = requests.get(f"{BASE_URL}/api/admin/briefs/{TestAdminBriefs._brief_id}", headers=auth_headers)
        assert r2.json()["notes"] == "TEST notes"

    def test_accept_creates_stripe_session(self, auth_headers):
        r = requests.post(
            f"{BASE_URL}/api/admin/briefs/{TestAdminBriefs._brief_id}/accept",
            headers=auth_headers,
            json={"consultation_fee": 499, "origin_url": BASE_URL},
        )
        assert r.status_code == 200, r.text
        d = r.json()
        assert d["success"] is True
        assert d["checkout_url"].startswith("https://checkout.stripe.com")
        assert d["session_id"]
        TestAdminBriefs._session_id = d["session_id"]

        # brief marked accepted
        r2 = requests.get(f"{BASE_URL}/api/admin/briefs/{TestAdminBriefs._brief_id}", headers=auth_headers)
        assert r2.json()["status"] == "accepted"
        assert r2.json()["stripe_session_id"] == d["session_id"]

    def test_payment_status_pending(self, auth_headers):
        sid = TestAdminBriefs._session_id
        r = requests.get(f"{BASE_URL}/api/payments/status/{sid}")
        assert r.status_code == 200
        d = r.json()
        assert d["session_id"] == sid
        assert d["payment_status"] in ("pending", "unpaid", "no_payment_required")

    def test_payment_status_404(self):
        r = requests.get(f"{BASE_URL}/api/payments/status/nonexistent-sid-xyz")
        assert r.status_code == 404

    def test_reject_brief(self, auth_headers, session):
        # create a separate brief to reject
        r = session.post(f"{BASE_URL}/api/friction-audit", json={
            "business_name": "TEST_Reject Co",
            "industry": "Retail",
            "team_size": "2",
            "bottleneck": "TEST reject brief for backend test iteration 2 with enough length",
            "timeline": "later",
            "full_name": "R Man",
            "email": "test_reject@example.com",
        })
        bid = r.json()["id"]
        r2 = requests.post(f"{BASE_URL}/api/admin/briefs/{bid}/reject", headers=auth_headers)
        assert r2.status_code == 200
        r3 = requests.get(f"{BASE_URL}/api/admin/briefs/{bid}", headers=auth_headers)
        assert r3.json()["status"] == "rejected"


# ---------------- PREVIEWS ----------------
class TestPreviews:
    _pid = None
    _slug_locked = None

    def test_list_unauth(self):
        r = requests.get(f"{BASE_URL}/api/admin/previews")
        assert r.status_code == 401

    def test_create_auto_slug(self, auth_headers):
        r = requests.post(f"{BASE_URL}/api/admin/previews", headers=auth_headers, json={
            "client_name": "TEST Client A",
            "business_name": "TEST Business Alpha",
            "preview_url": "https://example.com/p1",
            "status": "in_progress",
        })
        assert r.status_code == 200
        d = r.json()
        assert d["slug"].startswith("test-business-alpha")
        assert d["id"]
        TestPreviews._pid = d["id"]
        TestPreviews._pid_slug = d["slug"]

    def test_create_with_slug_and_code(self, auth_headers):
        slug = f"test-locked-{uuid.uuid4().hex[:6]}"
        r = requests.post(f"{BASE_URL}/api/admin/previews", headers=auth_headers, json={
            "client_name": "TEST Locked",
            "business_name": "TEST Locked Biz",
            "slug": slug,
            "preview_url": "https://example.com/locked",
            "access_code": "SECRET123",
        })
        assert r.status_code == 200
        assert r.json()["slug"] == slug
        TestPreviews._slug_locked = slug
        TestPreviews._locked_id = r.json()["id"]

    def test_slug_uniqueness(self, auth_headers):
        # try to reuse same slug
        r = requests.post(f"{BASE_URL}/api/admin/previews", headers=auth_headers, json={
            "client_name": "TEST Dup",
            "business_name": "TEST Dup Biz",
            "slug": TestPreviews._slug_locked,
        })
        assert r.status_code == 200
        assert r.json()["slug"] != TestPreviews._slug_locked

    def test_list(self, auth_headers):
        r = requests.get(f"{BASE_URL}/api/admin/previews", headers=auth_headers)
        assert r.status_code == 200
        d = r.json()
        assert d["count"] >= 2

    def test_public_no_code_required(self):
        # first preview has no access_code
        r = requests.get(f"{BASE_URL}/api/previews/{TestPreviews._pid_slug}")
        assert r.status_code == 200
        d = r.json()
        assert d.get("requires_code") is False
        assert d["preview_url"] == "https://example.com/p1"

    def test_public_locked_no_code(self):
        r = requests.get(f"{BASE_URL}/api/previews/{TestPreviews._slug_locked}")
        assert r.status_code == 200
        d = r.json()
        assert d["requires_code"] is True
        # must not leak preview_url or access_code
        assert "preview_url" not in d or not d.get("preview_url")
        assert "access_code" not in d

    def test_public_locked_wrong_code(self):
        r = requests.get(f"{BASE_URL}/api/previews/{TestPreviews._slug_locked}?code=WRONG")
        assert r.status_code == 200
        assert r.json()["requires_code"] is True

    def test_public_locked_correct_code(self):
        r = requests.get(f"{BASE_URL}/api/previews/{TestPreviews._slug_locked}?code=SECRET123")
        assert r.status_code == 200
        d = r.json()
        assert d["requires_code"] is False
        assert d["preview_url"] == "https://example.com/locked"

    def test_public_404(self):
        r = requests.get(f"{BASE_URL}/api/previews/does-not-exist-{uuid.uuid4().hex[:6]}")
        assert r.status_code == 404

    def test_patch_preview(self, auth_headers):
        r = requests.patch(f"{BASE_URL}/api/admin/previews/{TestPreviews._pid}", headers=auth_headers, json={
            "status": "ready", "notes": "TEST updated"
        })
        assert r.status_code == 200
        assert r.json()["status"] == "ready"
        assert r.json()["notes"] == "TEST updated"

    def test_delete_previews_cleanup(self, auth_headers):
        r = requests.delete(f"{BASE_URL}/api/admin/previews/{TestPreviews._pid}", headers=auth_headers)
        assert r.status_code == 200
        r2 = requests.delete(f"{BASE_URL}/api/admin/previews/{TestPreviews._locked_id}", headers=auth_headers)
        assert r2.status_code == 200

    def test_delete_404(self, auth_headers):
        r = requests.delete(f"{BASE_URL}/api/admin/previews/nonexistent-{uuid.uuid4()}", headers=auth_headers)
        assert r.status_code == 404


# ---------------- WEBHOOK ----------------
class TestWebhook:
    def test_webhook_invalid_signature(self):
        r = requests.post(
            f"{BASE_URL}/api/webhook/stripe",
            data='{"type":"noop"}',
            headers={"stripe-signature": "invalid", "Content-Type": "application/json"},
        )
        assert r.status_code == 400
