"""Backend tests for /api/admin/billing/projects delete flow (iteration 44)."""
import os
import pytest
import requests

BASE_URL = os.environ.get("REACT_APP_BACKEND_URL", "https://flow-enterprise-1.preview.emergentagent.com").rstrip("/")
API = f"{BASE_URL}/api"

ADMIN_EMAIL = "william@nexengines.com"
ADMIN_PASS  = "qz4CDXZirHsKDuMM9mHoLg"


@pytest.fixture(scope="module")
def auth_headers():
    r = requests.post(f"{API}/auth/login", json={"email": ADMIN_EMAIL, "password": ADMIN_PASS}, timeout=15)
    assert r.status_code == 200, f"login failed: {r.status_code} {r.text}"
    return {"Authorization": f"Bearer {r.json()['token']}"}


def _create_project(h, name):
    r = requests.post(f"{API}/admin/billing/projects", json={"name": name}, headers=h, timeout=15)
    assert r.status_code == 200, r.text
    return r.json()["project"]


def _log_usage(h, project_id, credits=5):
    r = requests.post(f"{API}/admin/billing/usage", json={"actual_credits": credits, "project_id": project_id, "note": "TEST_usage"}, headers=h, timeout=15)
    assert r.status_code == 200, r.text
    return r.json()


def _delete(h, pid, **params):
    return requests.delete(f"{API}/admin/billing/projects/{pid}", params=params, headers=h, timeout=15)


def _list(h):
    r = requests.get(f"{API}/admin/billing/projects", headers=h, timeout=15)
    assert r.status_code == 200
    return {p["id"]: p for p in r.json()["projects"]}


class TestBillingDeleteProject:
    def test_empty_project_deletes_cleanly(self, auth_headers):
        p = _create_project(auth_headers, "TEST_empty_del")
        try:
            r = _delete(auth_headers, p["id"])
            assert r.status_code == 200, r.text
            data = r.json()
            assert data["success"] is True
            assert data["moved"] == 0 and data["deleted"] == 0
            # Verify gone
            assert p["id"] not in _list(auth_headers)
        except Exception:
            _delete(auth_headers, p["id"], usage="delete")
            raise

    def test_404_on_unknown_id(self, auth_headers):
        r = _delete(auth_headers, "non-existent-id-xxx")
        assert r.status_code == 404

    def test_409_when_usage_without_params(self, auth_headers):
        a = _create_project(auth_headers, "TEST_del_409")
        try:
            _log_usage(auth_headers, a["id"], 3)
            # usage_count visible via list
            lst = _list(auth_headers)
            assert lst[a["id"]]["usage_count"] >= 1
            r = _delete(auth_headers, a["id"])
            assert r.status_code == 409, r.text
        finally:
            _delete(auth_headers, a["id"], usage="delete")

    def test_400_when_move_target_missing_or_same(self, auth_headers):
        a = _create_project(auth_headers, "TEST_del_400")
        try:
            _log_usage(auth_headers, a["id"], 2)
            r1 = _delete(auth_headers, a["id"], usage="move")  # no target
            assert r1.status_code == 400
            r2 = _delete(auth_headers, a["id"], usage="move", target_id=a["id"])  # same
            assert r2.status_code == 400
        finally:
            _delete(auth_headers, a["id"], usage="delete")

    def test_move_usage_to_another_project(self, auth_headers):
        a = _create_project(auth_headers, "TEST_mv_src")
        b = _create_project(auth_headers, "TEST_mv_dst")
        try:
            _log_usage(auth_headers, a["id"], 7)
            _log_usage(auth_headers, a["id"], 3)
            r = _delete(auth_headers, a["id"], usage="move", target_id=b["id"])
            assert r.status_code == 200, r.text
            data = r.json()
            assert data["moved"] >= 2
            # a is gone, b now carries those entries
            lst = _list(auth_headers)
            assert a["id"] not in lst
            assert lst[b["id"]]["usage_count"] >= 2
        finally:
            _delete(auth_headers, b["id"], usage="delete")

    def test_delete_usage_too(self, auth_headers):
        c = _create_project(auth_headers, "TEST_del_usage_too")
        _log_usage(auth_headers, c["id"], 4)
        r = _delete(auth_headers, c["id"], usage="delete")
        assert r.status_code == 200, r.text
        data = r.json()
        assert data["deleted"] >= 1
        assert c["id"] not in _list(auth_headers)
