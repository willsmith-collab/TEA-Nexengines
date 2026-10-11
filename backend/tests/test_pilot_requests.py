"""Backend tests for Pilot Request endpoints (Exchange Alliance)."""
import os
import pytest
import requests

BASE_URL = os.environ.get("REACT_APP_BACKEND_URL", "https://flow-enterprise-1.preview.emergentagent.com").rstrip("/")
API = f"{BASE_URL}/api"
SLUG = "exchange-alliance"

ADMIN_EMAIL = "william@nexengines.com"
ADMIN_PASSWORD = "qz4CDXZirHsKDuMM9mHoLg"


@pytest.fixture(scope="module")
def admin_token():
    r = requests.post(f"{API}/auth/login", json={"email": ADMIN_EMAIL, "password": ADMIN_PASSWORD}, timeout=20)
    assert r.status_code == 200, r.text
    return r.json()["token"]


@pytest.fixture(scope="module")
def auth_headers(admin_token):
    return {"Authorization": f"Bearer {admin_token}"}


created_ids = []


def _valid_payload(suffix="a"):
    return {
        "full_name": f"TEST Pilot {suffix}",
        "organization": "TEST Org",
        "role": "Director",
        "email": f"test_pilot_{suffix}@example.com",
        "phone": "+15551234567",
        "region": "King County, WA",
    }


def test_create_pilot_valid():
    r = requests.post(f"{API}/demos/{SLUG}/pilot-request", json=_valid_payload("v1"), timeout=20)
    assert r.status_code == 200, r.text
    data = r.json()
    assert data["success"] is True
    assert "id" in data and len(data["id"]) > 0
    created_ids.append(data["id"])


def test_create_pilot_bad_email():
    p = _valid_payload("bad")
    p["email"] = "not-an-email"
    r = requests.post(f"{API}/demos/{SLUG}/pilot-request", json=p, timeout=20)
    assert r.status_code == 422


def test_create_pilot_short_phone():
    p = _valid_payload("sp")
    p["phone"] = "123"
    r = requests.post(f"{API}/demos/{SLUG}/pilot-request", json=p, timeout=20)
    assert r.status_code == 422


def test_create_pilot_missing_field():
    p = _valid_payload("miss")
    del p["organization"]
    r = requests.post(f"{API}/demos/{SLUG}/pilot-request", json=p, timeout=20)
    assert r.status_code == 422


def test_list_requires_auth():
    r = requests.get(f"{API}/admin/pilot-requests", timeout=20)
    assert r.status_code in (401, 403)


def test_list_returns_newest_first(auth_headers):
    # create another one
    r = requests.post(f"{API}/demos/{SLUG}/pilot-request", json=_valid_payload("v2"), timeout=20)
    assert r.status_code == 200
    created_ids.append(r.json()["id"])

    r = requests.get(f"{API}/admin/pilot-requests", headers=auth_headers, timeout=20)
    assert r.status_code == 200
    items = r.json()["items"]
    assert isinstance(items, list) and len(items) >= 2
    # newest first - our second insertion id should appear before first
    ids = [it["id"] for it in items]
    assert ids.index(created_ids[-1]) < ids.index(created_ids[-2])
    # Check fields
    latest = items[0]
    for k in ("full_name", "organization", "role", "email", "phone", "region", "demo_name"):
        assert k in latest
    assert "exchange" in latest["demo_name"].lower() or "Exchange" in latest["demo_name"]
    # ensure _id excluded
    assert "_id" not in latest


def test_delete_unknown_returns_404(auth_headers):
    r = requests.delete(f"{API}/admin/pilot-requests/does-not-exist-xyz", headers=auth_headers, timeout=20)
    assert r.status_code == 404


def test_delete_cleanup(auth_headers):
    for pid in created_ids:
        r = requests.delete(f"{API}/admin/pilot-requests/{pid}", headers=auth_headers, timeout=20)
        assert r.status_code == 200
