"""Backend tests for The Exchange Alliance demo template."""
import os
import pytest
import requests

def _load_base_url():
    v = os.environ.get("REACT_APP_BACKEND_URL")
    if not v:
        try:
            with open("/app/frontend/.env") as f:
                for line in f:
                    if line.startswith("REACT_APP_BACKEND_URL="):
                        v = line.split("=", 1)[1].strip()
                        break
        except Exception:
            pass
    assert v, "REACT_APP_BACKEND_URL not set"
    return v.rstrip("/")

BASE_URL = _load_base_url()
ADMIN_EMAIL = "william@nexengines.com"
ADMIN_PASSWORD = "qz4CDXZirHsKDuMM9mHoLg"
EXPECTED_NARRATION_01 = (
    "The Exchange Alliance is a full-spectrum platform built to move people from crisis to self-sufficiency. "
    "What you are about to see is how government agencies, faith organizations, employers, service providers, "
    "and residents all connect through one unified system and one digital identity — the UCMS Life Pass."
)


@pytest.fixture(scope="module")
def admin_token():
    r = requests.post(f"{BASE_URL}/api/auth/login",
                      json={"email": ADMIN_EMAIL, "password": ADMIN_PASSWORD}, timeout=30)
    assert r.status_code == 200, f"admin login failed: {r.status_code} {r.text}"
    return r.json()["token"]


# Public config / tour / cards
class TestExchangePublic:
    def test_config_template_is_exchange(self):
        r = requests.get(f"{BASE_URL}/api/demos/exchange-alliance/config", timeout=20)
        assert r.status_code == 200
        d = r.json()
        assert d["template"] == "exchange"
        assert d["business_name"] == "The Exchange Alliance"
        assert d["slug"] == "exchange-alliance"

    def test_tour_lines_6_items_01_rendered_rest_placeholder(self):
        r = requests.get(f"{BASE_URL}/api/demos/exchange-alliance/tour-lines", timeout=20)
        assert r.status_code == 200
        items = r.json()["items"]
        assert len(items) == 6, f"expected 6, got {len(items)}"
        by_step = {i["step"]: i for i in items}
        assert set(by_step) == {"01", "02", "03", "04", "05", "06"}
        # 01: rendered true, placeholder false, text == expected narration
        assert by_step["01"]["rendered"] is True
        assert by_step["01"]["placeholder"] is False
        assert by_step["01"]["text"] == EXPECTED_NARRATION_01
        # 02-06 placeholder true
        for s in ["02", "03", "04", "05", "06"]:
            assert by_step[s]["placeholder"] is True, f"{s} should be placeholder"
            assert by_step[s]["text"] == f"Beat {int(s)} is coming soon."

    def test_cards_empty_for_exchange(self):
        r = requests.get(f"{BASE_URL}/api/demos/exchange-alliance/cards", timeout=20)
        assert r.status_code == 200
        data = r.json()
        items = data.get("items", data) if isinstance(data, dict) else data
        assert len(items) == 0, f"expected 0 cards, got {len(items)}"

    def test_static_audio_step01_exists(self):
        r = requests.get(f"{BASE_URL}/api/static/audio/exchange-alliance-step-01.mp3", timeout=30)
        assert r.status_code == 200
        assert "audio" in r.headers.get("content-type", "").lower()
        assert len(r.content) > 1000


# Admin render status (does NOT trigger ElevenLabs billing — GET only)
class TestExchangeAdmin:
    def test_render_status_total_1_rendered_1(self, admin_token):
        h = {"Authorization": f"Bearer {admin_token}"}
        r = requests.get(f"{BASE_URL}/api/admin/demos/exchange-alliance/tour/render",
                         headers=h, timeout=20)
        assert r.status_code == 200
        d = r.json()
        assert d["total"] == 1, f"expected total 1 (placeholders excluded), got {d}"
        assert d["rendered"] == 1, f"expected rendered 1, got {d}"


# VEROOGLE independence regression
class TestVerooglIndependence:
    def test_veroogle_config_still_veroogle(self):
        r = requests.get(f"{BASE_URL}/api/demos/veroogle/config", timeout=20)
        assert r.status_code == 200
        assert r.json()["template"] == "veroogle"

    def test_veroogle_tour_lines_still_45(self):
        r = requests.get(f"{BASE_URL}/api/demos/veroogle/tour-lines", timeout=20)
        assert r.status_code == 200
        items = r.json()["items"]
        assert len(items) == 45, f"VEROOGLE should still have 45 lines, got {len(items)}"


# Demo directory listing
class TestDemoDirectoryListing:
    def test_directory_lists_exchange_and_veroogle(self):
        # Public directory endpoint
        for path in ["/api/demos", "/api/demo-directory"]:
            r = requests.get(f"{BASE_URL}{path}", timeout=20)
            if r.status_code == 200:
                data = r.json()
                items = data.get("items", data) if isinstance(data, dict) else data
                slugs = [i.get("slug") for i in items]
                if "exchange-alliance" in slugs and "veroogle" in slugs:
                    return
        pytest.fail("exchange-alliance and veroogle not both listed in public demos directory")
