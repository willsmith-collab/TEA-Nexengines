"""Memo assist: /api/memo-assist/polish (Claude grammar fix) + /transcribe (Whisper) for staff JWT, vendor cv_ and resident rp_ tokens."""
import os
import subprocess

import pytest
import requests

BASE_URL = os.environ["REACT_APP_BACKEND_URL"].rstrip("/")
API = f"{BASE_URL}/api"
SLOPPY = "um so she was late tuesday the bus didnt come at 7:15 we need talk friday"
CLEAN = "The meeting is on Friday at 3 PM."
WEBM = "/tmp/memo_test.webm"


@pytest.fixture(scope="module", autouse=True)
def audio():
    if not os.path.exists(WEBM):
        subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-f", "lavfi", "-i", "sine=frequency=440:duration=2", "-c:a", "libopus", WEBM], check=True)


@pytest.fixture(scope="module")
def staff():
    r = requests.post(f"{API}/auth/sign-in", json={"identifier": "qa.sa@theexchangealliance.org", "pin": "246810"}, timeout=30)
    assert r.status_code == 200, r.text
    return {"Authorization": f"Bearer {r.json()['token']}"}


@pytest.fixture(scope="module")
def vendor():
    r = requests.post(f"{API}/auth/sign-in", json={"identifier": "(843) 555-0177", "pin": "445566", "group": "contract_vendor"}, timeout=30)
    if r.status_code != 200:
        pytest.skip(f"vendor sign-in failed {r.status_code}")
    tok = r.json()["token"]
    assert tok.startswith("cv_")
    return {"Authorization": f"Bearer {tok}"}


@pytest.fixture(scope="module")
def resident(staff):
    r = requests.post(f"{API}/re/residents/5ce83c84-1d8b-4ac1-9df5-59031d1645f6/portal-token", headers=staff, timeout=30)
    if r.status_code not in (200, 201):
        pytest.skip(f"portal token failed {r.status_code}")
    tok = r.json()["token"]
    assert tok.startswith("rp_")
    return {"Authorization": f"Bearer {tok}"}


def _polish(h, text=SLOPPY):
    return requests.post(f"{API}/memo-assist/polish", json={"text": text}, headers=h, timeout=60)


# Polish
class TestPolish:
    @pytest.mark.parametrize("who", ["staff", "vendor", "resident"])
    def test_polish_fixes_and_keeps_facts(self, who, request):
        r = _polish(request.getfixturevalue(who))
        assert r.status_code == 200, r.text
        d = r.json()
        assert d["changed"] is True
        t = d["text"]
        assert "7:15" in t and "Tuesday" in t and "Friday" in t, t
        assert not t.lower().startswith("um"), t
        assert "didn't" in t.lower() or "did not" in t.lower(), t

    def test_already_clean_unchanged(self, staff):
        r = _polish(staff, CLEAN)
        assert r.status_code == 200, r.text
        assert r.json()["changed"] is False, r.json()

    def test_no_auth_401(self):
        r = requests.post(f"{API}/memo-assist/polish", json={"text": SLOPPY}, timeout=30)
        assert r.status_code == 401

    def test_bad_token_401(self):
        r = _polish({"Authorization": "Bearer garbage"})
        assert r.status_code == 401, r.status_code

    def test_bad_cv_token(self):
        r = _polish({"Authorization": "Bearer cv_garbage"})
        assert r.status_code in (401, 403), r.status_code

    def test_bad_rp_token(self):
        r = _polish({"Authorization": "Bearer rp_garbage"})
        assert r.status_code in (401, 403), r.status_code

    def test_empty_422(self, staff):
        assert _polish(staff, "   ").status_code == 422

    def test_too_long_422(self, staff):
        assert _polish(staff, "a" * 4001).status_code == 422


# Transcribe
class TestTranscribe:
    @pytest.mark.parametrize("who", ["staff", "vendor", "resident"])
    def test_transcribe_ok(self, who, request):
        with open(WEBM, "rb") as f:
            r = requests.post(f"{API}/memo-assist/transcribe", files={"audio": ("memo.webm", f, "audio/webm")},
                              headers=request.getfixturevalue(who), timeout=120)
        assert r.status_code == 200, r.text
        assert isinstance(r.json()["text"], str)

    def test_no_auth_401(self):
        with open(WEBM, "rb") as f:
            r = requests.post(f"{API}/memo-assist/transcribe", files={"audio": ("memo.webm", f, "audio/webm")}, timeout=30)
        assert r.status_code == 401

    def test_empty_audio_422(self, staff):
        r = requests.post(f"{API}/memo-assist/transcribe", files={"audio": ("memo.webm", b"", "audio/webm")}, headers=staff, timeout=30)
        assert r.status_code == 422

    def test_missing_field_422(self, staff):
        r = requests.post(f"{API}/memo-assist/transcribe", files={"file": ("memo.webm", b"x", "audio/webm")}, headers=staff, timeout=30)
        assert r.status_code == 422
