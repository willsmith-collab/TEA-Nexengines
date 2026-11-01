# Media voices (per-video narrator) + public commercial endpoints — iteration 281
import os
import pytest
import requests

BASE_URL = os.environ.get("REACT_APP_BACKEND_URL").rstrip("/")
VOICES = ["onyx", "echo", "ash", "coral", "sage", "alloy", "nova", "shimmer"]


@pytest.fixture(scope="module")
def sa():
    r = requests.post(f"{BASE_URL}/api/auth/sign-in", json={"identifier": "qa.sa@theexchangealliance.org", "pin": "246810"}, timeout=30)
    if r.status_code != 200:
        pytest.skip(f"SA sign-in failed {r.status_code}")
    d = r.json()
    tok = d.get("token") or d.get("access_token")
    s = requests.Session()
    s.headers["Authorization"] = f"Bearer {tok}"
    return s


# Status endpoint structure
def test_status(sa):
    r = sa.get(f"{BASE_URL}/api/sa/media-voices", timeout=30)
    assert r.status_code == 200
    d = r.json()
    assert d["voices"] == VOICES
    keys = {v["key"]: v for v in d["videos"]}
    assert set(keys) == {"commercial", "tour"}
    assert keys["commercial"]["label"] == "Homepage commercial"
    assert keys["tour"]["label"] == "Demo tour"
    assert keys["commercial"]["voice"] in VOICES and keys["tour"]["voice"] in VOICES


# Auth required
def test_status_requires_auth():
    r = requests.get(f"{BASE_URL}/api/sa/media-voices", timeout=30)
    assert r.status_code in (401, 403)
    r = requests.put(f"{BASE_URL}/api/sa/media-voices/commercial/ash", timeout=30)
    assert r.status_code in (401, 403)


# Validation
@pytest.mark.parametrize("path", ["bogus/ash", "commercial/bogus"])
def test_invalid(sa, path):
    r = sa.put(f"{BASE_URL}/api/sa/media-voices/{path}", timeout=30)
    assert r.status_code == 422


def test_sample_invalid(sa):
    assert sa.get(f"{BASE_URL}/api/sa/media-voices/sample/bogus", timeout=30).status_code == 422


# Sample preview returns mp3
@pytest.mark.parametrize("voice", ["onyx", "ash"])
def test_sample(sa, voice):
    r = sa.get(f"{BASE_URL}/api/sa/media-voices/sample/{voice}", timeout=90)
    assert r.status_code == 200
    assert r.headers["content-type"].startswith("audio/mpeg")
    assert len(r.content) > 5000


# Public commercial info
def test_public_info():
    r = requests.get(f"{BASE_URL}/api/public/commercial", timeout=30)
    assert r.status_code == 200
    d = r.json()
    assert d["voice"] in VOICES and isinstance(d["custom"], bool)
