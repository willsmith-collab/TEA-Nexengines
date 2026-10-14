"""Backend tests for Super-Admin content_labels inline-edit feature."""
import os
import pytest
import requests

BASE_URL = os.environ.get("REACT_APP_BACKEND_URL", "").rstrip("/") or "https://dynamic-engine-1.preview.emergentagent.com"
SA_EMAIL = "qa.sa@theexchangealliance.org"
SA_PASSWORD = "QaSuper2026!x"
TEST_KEY = "home.hero.subline"
TEST_TEXT = "Edited by SA test"


@pytest.fixture(scope="module")
def sa_token():
    r = requests.post(f"{BASE_URL}/api/auth/login", json={"email": SA_EMAIL, "password": SA_PASSWORD})
    assert r.status_code == 200, f"SA login failed: {r.status_code} {r.text}"
    data = r.json()
    return data.get("token") or data.get("access_token")


@pytest.fixture(scope="module")
def sa_login_response():
    r = requests.post(f"{BASE_URL}/api/auth/login", json={"email": SA_EMAIL, "password": SA_PASSWORD})
    return r


def test_sa_login_returns_super_admin_flags(sa_login_response):
    assert sa_login_response.status_code == 200
    data = sa_login_response.json()
    user = data.get("user") or data
    assert user.get("role") == "super_admin", f"role={user.get('role')}"
    assert user.get("is_super_admin") is True
    assert user.get("is_partner") is True


def test_public_get_labels():
    r = requests.get(f"{BASE_URL}/api/content/labels")
    assert r.status_code == 200
    data = r.json()
    assert "labels" in data
    assert isinstance(data["labels"], dict)


def test_patch_requires_auth():
    r = requests.patch(f"{BASE_URL}/api/content/labels/{TEST_KEY}", json={"text": "nope"})
    assert r.status_code in (401, 403), f"expected 401/403, got {r.status_code}"


def test_patch_with_sa_persists_and_public_read_reflects(sa_token):
    headers = {"Authorization": f"Bearer {sa_token}"}
    r = requests.patch(f"{BASE_URL}/api/content/labels/{TEST_KEY}", json={"text": TEST_TEXT}, headers=headers)
    assert r.status_code == 200, f"PATCH failed: {r.status_code} {r.text}"
    body = r.json()
    assert body.get("text") == TEST_TEXT
    assert body.get("key") == TEST_KEY

    # public GET sees the override
    r2 = requests.get(f"{BASE_URL}/api/content/labels")
    assert r2.status_code == 200
    labels = r2.json().get("labels", {})
    assert labels.get(TEST_KEY) == TEST_TEXT


def test_delete_label_removes_override(sa_token):
    headers = {"Authorization": f"Bearer {sa_token}"}
    r = requests.delete(f"{BASE_URL}/api/content/labels/{TEST_KEY}", headers=headers)
    assert r.status_code == 200
    r2 = requests.get(f"{BASE_URL}/api/content/labels")
    labels = r2.json().get("labels", {})
    assert TEST_KEY not in labels
