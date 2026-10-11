"""Backend tests for per-user board layout endpoints (GET/PUT /api/admin/ops/layout)."""
import os
import pytest
import requests

BASE_URL = os.environ.get("REACT_APP_BACKEND_URL").rstrip("/")
API = f"{BASE_URL}/api"

ADMIN_EMAIL = "william@nexengines.com"
ADMIN_PASSWORD = "qz4CDXZirHsKDuMM9mHoLg"


@pytest.fixture(scope="module")
def token():
    r = requests.post(f"{API}/auth/login", json={"email": ADMIN_EMAIL, "password": ADMIN_PASSWORD}, timeout=15)
    assert r.status_code == 200, r.text
    return r.json()["token"]


@pytest.fixture(scope="module")
def auth_headers(token):
    return {"Authorization": f"Bearer {token}", "Content-Type": "application/json"}


class TestLayout:
    def test_get_layout_requires_auth(self):
        r = requests.get(f"{API}/admin/ops/layout", timeout=10)
        assert r.status_code in (401, 403)

    def test_put_layout_requires_auth(self):
        r = requests.put(f"{API}/admin/ops/layout", json={"order": [], "hidden": []}, timeout=10)
        assert r.status_code in (401, 403)

    def test_get_layout_initial(self, auth_headers):
        r = requests.get(f"{API}/admin/ops/layout", headers=auth_headers, timeout=10)
        assert r.status_code == 200
        data = r.json()
        assert "order" in data and isinstance(data["order"], list)
        assert "hidden" in data and isinstance(data["hidden"], list)

    def test_put_layout_persists_and_round_trips(self, auth_headers):
        payload = {"order": ["cap_03", "cap_01", "cap_02"], "hidden": ["cap_07"]}
        r = requests.put(f"{API}/admin/ops/layout", headers=auth_headers, json=payload, timeout=10)
        assert r.status_code == 200, r.text
        data = r.json()
        assert data["order"] == payload["order"]
        assert data["hidden"] == payload["hidden"]

        # GET to verify persistence
        g = requests.get(f"{API}/admin/ops/layout", headers=auth_headers, timeout=10)
        assert g.status_code == 200
        gdata = g.json()
        assert gdata["order"] == payload["order"]
        assert gdata["hidden"] == payload["hidden"]

    def test_put_layout_update_overwrites(self, auth_headers):
        payload = {"order": ["cap_05", "cap_04"], "hidden": []}
        r = requests.put(f"{API}/admin/ops/layout", headers=auth_headers, json=payload, timeout=10)
        assert r.status_code == 200
        g = requests.get(f"{API}/admin/ops/layout", headers=auth_headers, timeout=10)
        assert g.json()["order"] == ["cap_05", "cap_04"]
        assert g.json()["hidden"] == []

    def test_cleanup_reset_layout_to_defaults(self, auth_headers):
        # Cleanup: reset to empty default
        r = requests.put(f"{API}/admin/ops/layout", headers=auth_headers, json={"order": [], "hidden": []}, timeout=10)
        assert r.status_code == 200
        g = requests.get(f"{API}/admin/ops/layout", headers=auth_headers, timeout=10)
        assert g.json()["order"] == []
        assert g.json()["hidden"] == []
