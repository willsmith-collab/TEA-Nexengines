"""Backend tests for VEROOGLE tour voice/narration endpoints."""
import os
import requests
import pytest

BASE_URL = os.environ.get("REACT_APP_BACKEND_URL", "https://flow-enterprise-1.preview.emergentagent.com").rstrip("/")
ADMIN_EMAIL = "william@nexengines.com"
ADMIN_PASSWORD = "qz4CDXZirHsKDuMM9mHoLg"


@pytest.fixture(scope="module")
def admin_token():
    r = requests.post(f"{BASE_URL}/api/auth/login", json={"email": ADMIN_EMAIL, "password": ADMIN_PASSWORD}, timeout=30)
    assert r.status_code == 200, r.text
    return r.json()["token"]


@pytest.fixture(scope="module")
def auth_headers(admin_token):
    return {"Authorization": f"Bearer {admin_token}"}


# -- Tour lines (public) ---------------------------------------------------
def test_tour_lines_returns_12_items_including_summaries():
    r = requests.get(f"{BASE_URL}/api/demos/veroogle/tour-lines", timeout=30)
    assert r.status_code == 200, r.text
    data = r.json()
    items = data["items"]
    assert len(items) == 12, f"Expected 12 lines, got {len(items)}"
    steps = [i["step"] for i in items]
    for s in ("S1", "S2", "S3"):
        assert s in steps, f"Missing summary step {s}"
    # ensure 01..09 present too
    for s in ("01", "02", "03", "04", "05", "06", "07", "08", "09"):
        assert s in steps


# -- Voices admin endpoints -----------------------------------------------
def test_voices_requires_auth():
    r = requests.get(f"{BASE_URL}/api/admin/demos/veroogle/voices", timeout=30)
    assert r.status_code in (401, 403), f"Expected 401/403 unauthenticated, got {r.status_code}"


def test_voices_list_authed(auth_headers):
    r = requests.get(f"{BASE_URL}/api/admin/demos/veroogle/voices", headers=auth_headers, timeout=30)
    assert r.status_code == 200, r.text
    data = r.json()
    assert "active" in data and "voices" in data
    voice_ids = [v["voice_id"] for v in data["voices"]]
    # Expect at least the two voices
    assert "QAmlwgbPtjxpk7u98Qs9" in voice_ids or data["active"] == "QAmlwgbPtjxpk7u98Qs9"
    assert "jFQ4PlVU9MHGkgX18eAV" in voice_ids


def test_set_active_unknown_voice_returns_404(auth_headers):
    r = requests.put(
        f"{BASE_URL}/api/admin/demos/veroogle/voices/active",
        headers=auth_headers,
        json={"voice_id": "notarealvoiceid"},
        timeout=30,
    )
    assert r.status_code == 404, r.text


def test_delete_active_voice_returns_400(auth_headers):
    # Fetch current active
    r = requests.get(f"{BASE_URL}/api/admin/demos/veroogle/voices", headers=auth_headers, timeout=30)
    active = r.json()["active"]
    r2 = requests.delete(
        f"{BASE_URL}/api/admin/demos/veroogle/voices/{active}",
        headers=auth_headers,
        timeout=30,
    )
    assert r2.status_code == 400, r2.text


def test_add_invalid_voice_id_rejected(auth_headers):
    r = requests.post(
        f"{BASE_URL}/api/admin/demos/veroogle/voices",
        headers=auth_headers,
        json={"voice_id": "bogus123xyz"},
        timeout=30,
    )
    # Should be 400 (either lookup fails or validation)
    assert r.status_code == 400, r.text


def test_active_voice_is_adam_at_end(auth_headers):
    r = requests.get(f"{BASE_URL}/api/admin/demos/veroogle/voices", headers=auth_headers, timeout=30)
    assert r.status_code == 200
    # Spec says final state should be Adam voice ID
    assert r.json()["active"] == "QAmlwgbPtjxpk7u98Qs9"
