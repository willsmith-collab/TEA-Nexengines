"""Backend tests for VEROOGLE Book-a-Call + Voice Sample endpoints (iteration 24)."""
import os
import pytest
import requests

BASE_URL = os.environ["REACT_APP_BACKEND_URL"].rstrip("/")
ADMIN_EMAIL = "william@nexengines.com"
ADMIN_PASSWORD = "qz4CDXZirHsKDuMM9mHoLg"


@pytest.fixture(scope="module")
def admin_token():
    r = requests.post(f"{BASE_URL}/api/auth/login",
                      json={"email": ADMIN_EMAIL, "password": ADMIN_PASSWORD}, timeout=15)
    assert r.status_code == 200, r.text
    return r.json()["token"]


@pytest.fixture(scope="module")
def admin_headers(admin_token):
    return {"Authorization": f"Bearer {admin_token}"}


# ---- Voice sample endpoint ----
class TestVoiceSample:
    def test_sample_requires_auth(self):
        r = requests.post(f"{BASE_URL}/api/admin/demos/veroogle/voices/anything/sample", timeout=15)
        assert r.status_code in (401, 403), f"expected 401/403, got {r.status_code}"

    def test_sample_unknown_voice_404(self, admin_headers):
        r = requests.post(f"{BASE_URL}/api/admin/demos/veroogle/voices/nope_not_a_voice/sample",
                          headers=admin_headers, timeout=20)
        assert r.status_code == 404

    def test_sample_cached_voice_returns_url(self, admin_headers):
        # Fetch the voice list, pick first voice (should be cached per agent note).
        vr = requests.get(f"{BASE_URL}/api/admin/demos/veroogle/voices",
                          headers=admin_headers, timeout=15)
        assert vr.status_code == 200, vr.text
        voices = vr.json().get("voices", [])
        assert voices, "No voices configured"
        vid = voices[0]["voice_id"]
        r = requests.post(f"{BASE_URL}/api/admin/demos/veroogle/voices/{vid}/sample",
                          headers=admin_headers, timeout=60)
        assert r.status_code == 200, r.text
        data = r.json()
        assert data["voice_id"] == vid
        assert data["url"].startswith("/api/static/audio/samples/")
        # Fetch audio file
        a = requests.get(f"{BASE_URL}{data['url']}", timeout=20)
        assert a.status_code == 200
        assert len(a.content) > 1000


# ---- Book a call endpoint ----
class TestBookCall:
    created_ids = []

    def test_book_call_public_success(self, admin_headers):
        payload = {
            "full_name": "QA Prospect One",
            "email": "qa+bookcall1@example.com",
            "phone": "555-123-4567",
            "preferred_time": "Weekdays 2-4pm PT",
            "business_name": "QA Co",
        }
        r = requests.post(f"{BASE_URL}/api/demos/veroogle/book-call", json=payload, timeout=15)
        assert r.status_code == 200, r.text
        assert r.json().get("success") is True

        # Verify via CRM search (requires auth)
        s = requests.get(f"{BASE_URL}/api/crm/contacts",
                         params={"search": payload["email"]},
                         headers=admin_headers, timeout=15)
        assert s.status_code == 200, s.text
        items = s.json().get("items") or s.json().get("contacts") or s.json()
        if isinstance(items, dict):
            items = items.get("items", [])
        matches = [c for c in items if c.get("email") == payload["email"]]
        assert matches, f"contact not found via search: {s.json()}"
        c = matches[0]
        assert c["full_name"] == payload["full_name"]
        assert c["business_name"] == payload["business_name"]
        assert c["phone"] == payload["phone"]
        assert "veroogle-demo" in c["tags"]
        assert "call-request" in c["tags"]
        assert c["source"] == "veroogle_demo"
        TestBookCall.created_ids.append(c["id"])

    def test_book_call_duplicate_no_duplicate_contact(self, admin_headers):
        email = "qa+bookcall2@example.com"
        p1 = {"full_name": "QA Dup", "email": email, "phone": "555-000-1111",
              "preferred_time": "Mornings", "business_name": "DupCo"}
        r1 = requests.post(f"{BASE_URL}/api/demos/veroogle/book-call", json=p1, timeout=15)
        assert r1.status_code == 200
        p2 = {**p1, "full_name": "QA Dup2", "preferred_time": "Afternoons"}
        r2 = requests.post(f"{BASE_URL}/api/demos/veroogle/book-call", json=p2, timeout=15)
        assert r2.status_code == 200

        s = requests.get(f"{BASE_URL}/api/crm/contacts",
                         params={"search": email}, headers=admin_headers, timeout=15)
        items = s.json().get("items") or s.json().get("contacts") or s.json()
        if isinstance(items, dict):
            items = items.get("items", [])
        matches = [c for c in items if c.get("email") == email]
        assert len(matches) == 1, f"duplicate contacts: {matches}"
        c = matches[0]
        assert "veroogle-demo" in c["tags"] and "call-request" in c["tags"]
        TestBookCall.created_ids.append(c["id"])

    def test_book_call_invalid_email_422(self):
        r = requests.post(f"{BASE_URL}/api/demos/veroogle/book-call",
                          json={"full_name": "x", "email": "not-an-email",
                                "phone": "555-0000", "preferred_time": "now"}, timeout=15)
        assert r.status_code == 422

    def test_book_call_missing_fields_422(self):
        r = requests.post(f"{BASE_URL}/api/demos/veroogle/book-call",
                          json={"email": "x@y.com"}, timeout=15)
        assert r.status_code == 422

    def test_cleanup(self, admin_headers):
        # Delete created contacts + any lingering test.prospect@example.com
        for email in ("test.prospect@example.com",):
            s = requests.get(f"{BASE_URL}/api/crm/contacts",
                             params={"search": email}, headers=admin_headers, timeout=15)
            if s.status_code == 200:
                items = s.json().get("items") or []
                if isinstance(items, dict):
                    items = items.get("items", [])
                for c in items:
                    if c.get("email") == email:
                        TestBookCall.created_ids.append(c["id"])
        for cid in set(TestBookCall.created_ids):
            d = requests.delete(f"{BASE_URL}/api/crm/contacts/{cid}",
                                headers=admin_headers, timeout=15)
            assert d.status_code in (200, 204, 404), f"delete {cid}: {d.status_code} {d.text}"
