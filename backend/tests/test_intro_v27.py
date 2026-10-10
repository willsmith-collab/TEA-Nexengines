"""Backend tests for cinematic intro — iteration 27.
Covers: VEROOGLE intro, generic demo (nexengines-internal) intro, narration endpoints,
music endpoints, auth gating, validation, audit-linked tagline/stats.
"""
import os
import pytest
import requests

BASE_URL = os.environ.get("REACT_APP_BACKEND_URL").rstrip("/")
ADMIN_EMAIL = "william@nexengines.com"
ADMIN_PASSWORD = "qz4CDXZirHsKDuMM9mHoLg"


@pytest.fixture(scope="module")
def token():
    r = requests.post(f"{BASE_URL}/api/auth/login", json={"email": ADMIN_EMAIL, "password": ADMIN_PASSWORD}, timeout=20)
    assert r.status_code == 200, r.text
    return r.json()["token"]


@pytest.fixture
def auth(token):
    return {"Authorization": f"Bearer {token}"}


# ---------- VEROOGLE intro ----------
class TestVerooglIntro:
    def test_get_intro(self):
        r = requests.get(f"{BASE_URL}/api/demos/veroogle/intro", timeout=20)
        assert r.status_code == 200
        data = r.json()
        assert data["slug"] == "veroogle"
        assert data["headline"]
        assert isinstance(data["stats"], list) and len(data["stats"]) == 3
        assert data["music_url"] is not None, "music_url should be set from default swell"
        self.music_url = data["music_url"]

    def test_default_swell_mp3(self):
        r = requests.get(f"{BASE_URL}/api/static/audio/intro-swell-default.mp3", timeout=20)
        assert r.status_code == 200
        assert "audio" in r.headers.get("content-type", "")


# ---------- Generic demo: nexengines-internal ----------
class TestNexengInternalIntro:
    def test_get_intro(self):
        r = requests.get(f"{BASE_URL}/api/demos/nexengines-internal/intro", timeout=20)
        assert r.status_code == 200
        d = r.json()
        assert d["slug"] == "nexengines-internal"
        assert "narration" in d
        assert d["narration"]["text"]
        assert d["narration"]["url"]

    def test_narration_audio_200(self):
        intro = requests.get(f"{BASE_URL}/api/demos/nexengines-internal/intro", timeout=30).json()
        url = intro["narration"]["url"]
        # may be relative /api/static/...
        full = url if url.startswith("http") else BASE_URL + url
        # Narration file may be lazily rendered on first fetch of /intro — retry a bit
        import time
        last = None
        for _ in range(8):
            r = requests.get(full, timeout=20)
            last = r
            if r.status_code == 200:
                break
            time.sleep(2)
        assert last.status_code == 200, f"narration audio not available: {last.status_code}"
        assert "audio" in last.headers.get("content-type", "")


# ---------- Auth gating ----------
class TestAuthGating:
    def test_music_requires_auth(self):
        r = requests.post(f"{BASE_URL}/api/admin/demos/veroogle/intro/music",
                          json={"prompt": "x" * 20}, timeout=20)
        assert r.status_code in (401, 403)

    def test_narration_put_requires_auth(self):
        r = requests.put(f"{BASE_URL}/api/admin/demos/veroogle/intro/narration",
                         json={"text": "hello"}, timeout=20)
        assert r.status_code in (401, 403)

    def test_music_reset_requires_auth(self):
        r = requests.delete(f"{BASE_URL}/api/admin/demos/veroogle/intro/music", timeout=20)
        assert r.status_code in (401, 403)


# ---------- Validation ----------
class TestValidation:
    def test_music_prompt_too_short(self, auth):
        r = requests.post(f"{BASE_URL}/api/admin/demos/nexengines-internal/intro/music",
                          headers=auth, json={"prompt": "abc"}, timeout=20)
        assert r.status_code == 422

    def test_narration_too_long(self, auth):
        long_text = "a" * 650
        r = requests.put(f"{BASE_URL}/api/admin/demos/nexengines-internal/intro/narration",
                         headers=auth, json={"text": long_text}, timeout=20)
        assert r.status_code == 400

    def test_intro_update_requires_at_least_one_stat(self, auth):
        # empty stats array should 422
        r = requests.put(f"{BASE_URL}/api/admin/demos/nexengines-internal/intro",
                         headers=auth,
                         json={"headline": "Test", "tagline": "Line", "stats": []},
                         timeout=20)
        assert r.status_code == 422


# ---------- Music reset (free, no ElevenLabs cost) ----------
class TestMusicReset:
    def test_delete_music_resets_to_default(self, auth):
        r = requests.delete(f"{BASE_URL}/api/admin/demos/nexengines-internal/intro/music",
                            headers=auth, timeout=20)
        assert r.status_code == 200
        data = r.json()
        # After reset, music_url should fall back to default swell
        assert data["music_url"] and "intro-swell-default" in data["music_url"]
