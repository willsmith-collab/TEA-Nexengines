"""Backend tests for the /api/audio-mix endpoint (pre-attenuated mix files)."""
import os
import pytest
import requests

BASE_URL = os.environ.get("REACT_APP_BACKEND_URL", "https://flow-enterprise-1.preview.emergentagent.com").rstrip("/")


@pytest.fixture(scope="module")
def s():
    return requests.Session()


class TestAudioMix:
    def test_music_bed_14(self, s):
        r = s.get(f"{BASE_URL}/api/audio-mix/14/exchange-alliance-music-bed.mp3", timeout=30)
        assert r.status_code == 200, r.text
        assert r.headers.get("content-type", "").startswith("audio/mpeg")
        assert len(r.content) > 1000

    def test_music_bed_18(self, s):
        r = s.get(f"{BASE_URL}/api/audio-mix/18/exchange-alliance-music-bed.mp3", timeout=30)
        assert r.status_code == 200
        assert r.headers.get("content-type", "").startswith("audio/mpeg")

    def test_swoosh_in_45(self, s):
        r = s.get(f"{BASE_URL}/api/audio-mix/45/exchange-alliance-swoosh-in.mp3", timeout=30)
        assert r.status_code == 200
        assert r.headers.get("content-type", "").startswith("audio/mpeg")

    def test_swoosh_out_45(self, s):
        r = s.get(f"{BASE_URL}/api/audio-mix/45/exchange-alliance-swoosh-out.mp3", timeout=30)
        assert r.status_code == 200

    def test_intro_swell_55(self, s):
        r = s.get(f"{BASE_URL}/api/audio-mix/55/exchange-alliance-intro-swell.mp3", timeout=30)
        assert r.status_code == 200

    def test_outro_swell_50(self, s):
        r = s.get(f"{BASE_URL}/api/audio-mix/50/exchange-alliance-outro-swell.mp3", timeout=30)
        assert r.status_code == 200

    def test_outro_swell_60(self, s):
        r = s.get(f"{BASE_URL}/api/audio-mix/60/exchange-alliance-outro-swell.mp3", timeout=30)
        assert r.status_code == 200

    def test_veroogle_intro_bed_14(self, s):
        r = s.get(f"{BASE_URL}/api/audio-mix/14/intro-bed-default.mp3", timeout=30)
        assert r.status_code == 200

    def test_veroogle_intro_bed_18(self, s):
        r = s.get(f"{BASE_URL}/api/audio-mix/18/intro-bed-default.mp3", timeout=30)
        assert r.status_code == 200

    def test_pct_zero_rejected(self, s):
        r = s.get(f"{BASE_URL}/api/audio-mix/0/exchange-alliance-music-bed.mp3", timeout=10)
        assert r.status_code in (400, 422), r.status_code

    def test_pct_101_rejected(self, s):
        r = s.get(f"{BASE_URL}/api/audio-mix/101/exchange-alliance-music-bed.mp3", timeout=10)
        assert r.status_code in (400, 422), r.status_code

    def test_nonexistent_file_404(self, s):
        r = s.get(f"{BASE_URL}/api/audio-mix/50/nonexistent-file-xyz.mp3", timeout=10)
        assert r.status_code == 404, r.status_code

    def test_dotdot_rejected(self, s):
        # URL-encode .. so the ingress doesn't normalize it before reaching FastAPI
        r = s.get(f"{BASE_URL}/api/audio-mix/50/%2E%2E%2Fsecret.mp3", timeout=10)
        assert r.status_code in (400, 404), r.status_code

    def test_caching_headers(self, s):
        r = s.get(f"{BASE_URL}/api/audio-mix/14/exchange-alliance-music-bed.mp3", timeout=30)
        assert "max-age" in r.headers.get("cache-control", "")

    def test_static_step_audio(self, s):
        r = s.get(f"{BASE_URL}/api/static/audio/exchange-alliance-step-01.mp3", timeout=30)
        assert r.status_code == 200
        assert r.headers.get("content-type", "").startswith("audio/mpeg")
