"""Backend regression for Veroogle cinematic intro endpoints."""
import io
import os
import pytest
import requests

BASE_URL = os.environ.get("REACT_APP_BACKEND_URL").rstrip("/")
ADMIN_EMAIL = "william@nexengines.com"
ADMIN_PASS = "qz4CDXZirHsKDuMM9mHoLg"


@pytest.fixture(scope="module")
def token():
    r = requests.post(f"{BASE_URL}/api/auth/login",
                      json={"email": ADMIN_EMAIL, "password": ADMIN_PASS}, timeout=15)
    assert r.status_code == 200, r.text
    return r.json()["token"]


@pytest.fixture(scope="module")
def auth(token):
    return {"Authorization": f"Bearer {token}"}


# ---- Public GET /api/demos/veroogle/intro ----
def test_get_intro_public_ok():
    r = requests.get(f"{BASE_URL}/api/demos/veroogle/intro", timeout=15)
    assert r.status_code == 200
    d = r.json()
    assert d["slug"] == "veroogle"
    assert isinstance(d["stats"], list) and 1 <= len(d["stats"]) <= 3
    assert "stats_custom" in d
    assert d["headline"]
    assert d["tagline"]


def test_get_intro_unknown_slug_404():
    r = requests.get(f"{BASE_URL}/api/demos/__does_not_exist__/intro", timeout=15)
    assert r.status_code == 404


# ---- PUT /api/admin/demos/veroogle/intro ----
def test_put_intro_unauth_401():
    payload = {"headline": "X", "tagline": "Y",
               "stats": [{"prefix": "$", "value": 1, "suffix": "", "label": "x"}]}
    r = requests.put(f"{BASE_URL}/api/admin/demos/veroogle/intro", json=payload, timeout=15)
    assert r.status_code in (401, 403)


def test_put_intro_empty_headline_422(auth):
    payload = {"headline": "", "tagline": "Y",
               "stats": [{"prefix": "", "value": 1, "suffix": "", "label": "x"}]}
    r = requests.put(f"{BASE_URL}/api/admin/demos/veroogle/intro",
                     json=payload, headers=auth, timeout=15)
    assert r.status_code == 422


def test_put_intro_four_stats_422(auth):
    payload = {"headline": "H", "tagline": "T",
               "stats": [{"prefix": "", "value": i, "suffix": "", "label": f"s{i}"} for i in range(4)]}
    r = requests.put(f"{BASE_URL}/api/admin/demos/veroogle/intro",
                     json=payload, headers=auth, timeout=15)
    assert r.status_code == 422


# ---- Logo endpoint ----
def test_post_logo_text_plain_415(auth):
    files = {"file": ("note.txt", io.BytesIO(b"hello"), "text/plain")}
    r = requests.post(f"{BASE_URL}/api/admin/demos/veroogle/intro/logo",
                      files=files, headers=auth, timeout=15)
    assert r.status_code == 415


# ---- Edit flow with sync-back (final state must match original) ----
def test_edit_then_sync_restores_defaults(auth):
    # Snapshot original
    orig = requests.get(f"{BASE_URL}/api/demos/veroogle/intro", timeout=15).json()
    assert orig["stats_custom"] is False, "pre-state: stats must be synced (not custom)"
    orig_tagline = orig["tagline"]

    # Mutate: tagline and stat 0 value
    payload = {
        "headline": orig["headline"],
        "tagline": "QA Tagline",
        "stats": [
            {"prefix": "$", "value": 123456, "suffix": "", "label": orig["stats"][0]["label"]},
            orig["stats"][1],
            orig["stats"][2],
        ],
    }
    # strip stats_custom field from items
    payload["stats"] = [{"prefix": s.get("prefix", ""), "value": int(s["value"]),
                         "suffix": s.get("suffix", ""), "label": s["label"]} for s in payload["stats"]]
    r = requests.put(f"{BASE_URL}/api/admin/demos/veroogle/intro",
                     json=payload, headers=auth, timeout=15)
    assert r.status_code == 200, r.text
    d = r.json()
    assert d["tagline"] == "QA Tagline"
    assert d["stats"][0]["value"] == 123456
    assert d["stats_custom"] is True

    # Verify via GET
    g = requests.get(f"{BASE_URL}/api/demos/veroogle/intro", timeout=15).json()
    assert g["tagline"] == "QA Tagline"
    assert g["stats"][0]["value"] == 123456

    # Sync to demo: clears stats
    r = requests.delete(f"{BASE_URL}/api/admin/demos/veroogle/intro/stats",
                        headers=auth, timeout=15)
    assert r.status_code == 200

    # Restore tagline to default
    payload2 = {
        "headline": orig["headline"],
        "tagline": "Your Custom Business Engine",
        "stats": [{"prefix": s.get("prefix", ""), "value": int(s["value"]),
                   "suffix": s.get("suffix", ""), "label": s["label"]} for s in orig["stats"]],
    }
    # But to make stats synced again we must call reset again AFTER put since put sets custom.
    # Instead: update only tagline+headline by saving (which forces custom), then reset stats again.
    r = requests.put(f"{BASE_URL}/api/admin/demos/veroogle/intro",
                     json=payload2, headers=auth, timeout=15)
    assert r.status_code == 200
    r = requests.delete(f"{BASE_URL}/api/admin/demos/veroogle/intro/stats",
                        headers=auth, timeout=15)
    assert r.status_code == 200

    final = requests.get(f"{BASE_URL}/api/demos/veroogle/intro", timeout=15).json()
    assert final["stats_custom"] is False
    assert final["tagline"] == orig_tagline == "Your Custom Business Engine"


# ---- Logo upload/remove round trip ----
_PNG_1x1 = (
    b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00\x01\x00\x00\x00\x01"
    b"\x08\x06\x00\x00\x00\x1f\x15\xc4\x89\x00\x00\x00\rIDATx\x9cc\xf8\xcf"
    b"\xc0\xf0\x1f\x00\x05\x00\x01\xff\xa7\xd1\xd1\xf3\x00\x00\x00\x00IEND\xaeB`\x82"
)


def test_logo_upload_then_remove(auth):
    files = {"file": ("logo.png", io.BytesIO(_PNG_1x1), "image/png")}
    r = requests.post(f"{BASE_URL}/api/admin/demos/veroogle/intro/logo",
                      files=files, headers=auth, timeout=20)
    assert r.status_code == 200, r.text
    d = r.json()
    assert d["logo_url"], "logo_url missing after upload"

    # Fetch logo via public GET
    logo_url = d["logo_url"]
    if logo_url.startswith("/"):
        logo_url = f"{BASE_URL}{logo_url}"
    rl = requests.get(logo_url, timeout=15)
    assert rl.status_code == 200
    assert "image/png" in rl.headers.get("Content-Type", "")

    # Remove
    r = requests.delete(f"{BASE_URL}/api/admin/demos/veroogle/intro/logo",
                        headers=auth, timeout=15)
    assert r.status_code == 200
    final = requests.get(f"{BASE_URL}/api/demos/veroogle/intro", timeout=15).json()
    assert final["logo_url"] is None
