"""Backend tests for personal demo share-links (/api/admin/share-links, /api/share/*)."""
import os
import pytest
import requests

def _load_url():
    v = os.environ.get("REACT_APP_BACKEND_URL")
    if not v:
        # Load from frontend/.env
        envp = os.path.join(os.path.dirname(__file__), "..", "..", "frontend", ".env")
        with open(envp) as f:
            for line in f:
                if line.startswith("REACT_APP_BACKEND_URL="):
                    v = line.split("=", 1)[1].strip()
                    break
    return v.rstrip("/")

BASE_URL = _load_url()
API = f"{BASE_URL}/api"

ADMIN_EMAIL = "william@nexengines.com"
ADMIN_PASSWORD = "qz4CDXZirHsKDuMM9mHoLg"
DEMO_SLUG = "exchange-alliance"


@pytest.fixture(scope="module")
def token():
    r = requests.post(f"{API}/auth/login", json={"email": ADMIN_EMAIL, "password": ADMIN_PASSWORD})
    assert r.status_code == 200, r.text
    return r.json()["token"]


@pytest.fixture(scope="module")
def auth(token):
    return {"Authorization": f"Bearer {token}"}


# ---- Auth gating ----
def test_admin_endpoints_require_auth():
    assert requests.get(f"{API}/admin/share-links").status_code == 401
    assert requests.post(f"{API}/admin/share-links", json={"slug": DEMO_SLUG, "director_name": "X"}).status_code == 401
    assert requests.patch(f"{API}/admin/share-links/x", json={"active": False}).status_code == 401
    assert requests.delete(f"{API}/admin/share-links/x").status_code == 401


# ---- Create / List / Toggle / Open / Event / Pilot / Delete ----
_state = {}


def test_create_share_link(auth):
    r = requests.post(f"{API}/admin/share-links", json={
        "slug": DEMO_SLUG, "director_name": "TEST_Director Alpha", "organization": "TEST_Alpha Org"
    }, headers=auth)
    assert r.status_code == 200, r.text
    doc = r.json()
    assert doc["slug"] == DEMO_SLUG
    assert doc["director_name"] == "TEST_Director Alpha"
    assert doc["organization"] == "TEST_Alpha Org"
    assert doc["active"] is True
    assert doc["open_count"] == 0
    assert doc["first_opened_at"] is None
    assert doc["last_opened_at"] is None
    assert doc["finished_at"] is None
    assert doc["pilot_booked_at"] is None
    assert len(doc["token"]) >= 6
    _state["link"] = doc


def test_create_with_bad_slug(auth):
    r = requests.post(f"{API}/admin/share-links", json={
        "slug": "nonexistent-demo-xyz", "director_name": "X"
    }, headers=auth)
    assert r.status_code == 404


def test_list_share_links(auth):
    r = requests.get(f"{API}/admin/share-links", headers=auth)
    assert r.status_code == 200
    items = r.json()["items"]
    assert any(i["id"] == _state["link"]["id"] for i in items)


def test_deactivate_then_open_returns_404(auth):
    link = _state["link"]
    r = requests.patch(f"{API}/admin/share-links/{link['id']}", json={"active": False}, headers=auth)
    assert r.status_code == 200
    assert r.json()["active"] is False
    r2 = requests.post(f"{API}/share/{link['token']}/open")
    assert r2.status_code == 404


def test_reactivate_and_open_increments(auth):
    link = _state["link"]
    r = requests.patch(f"{API}/admin/share-links/{link['id']}", json={"active": True}, headers=auth)
    assert r.status_code == 200

    r1 = requests.post(f"{API}/share/{link['token']}/open")
    assert r1.status_code == 200
    body = r1.json()
    assert body["director_name"] == "TEST_Director Alpha"
    assert body["slug"] == DEMO_SLUG

    # Second open — count should increment; first_opened_at stays
    r2 = requests.post(f"{API}/share/{link['token']}/open")
    assert r2.status_code == 200

    lst = requests.get(f"{API}/admin/share-links", headers=auth).json()["items"]
    row = next(i for i in lst if i["id"] == link["id"])
    assert row["open_count"] == 2
    assert row["first_opened_at"] is not None
    assert row["last_opened_at"] is not None
    assert row["first_opened_at"] <= row["last_opened_at"]
    _state["first_opened_at"] = row["first_opened_at"]


def test_finished_event_sets_finished_at(auth):
    link = _state["link"]
    r = requests.post(f"{API}/share/{link['token']}/event", json={"kind": "finished"})
    assert r.status_code == 200
    row = next(i for i in requests.get(f"{API}/admin/share-links", headers=auth).json()["items"] if i["id"] == link["id"])
    assert row["finished_at"] is not None


def test_pilot_request_with_share_token(auth):
    link = _state["link"]
    r = requests.post(f"{API}/demos/{DEMO_SLUG}/pilot-request", json={
        "full_name": "TEST_Pilot Taker",
        "organization": "TEST_Alpha Org",
        "role": "Director",
        "email": "test_pilot_sharelinks@example.com",
        "phone": "+15125550123",
        "region": "TX",
        "share_token": link["token"],
    })
    assert r.status_code == 200, r.text
    pilot_id = r.json()["id"]
    _state["pilot_id"] = pilot_id

    # pilot_booked_at set on share link
    row = next(i for i in requests.get(f"{API}/admin/share-links", headers=auth).json()["items"] if i["id"] == link["id"])
    assert row["pilot_booked_at"] is not None

    # pilot request row has share_link embed
    reqs = requests.get(f"{API}/admin/pilot-requests", headers=auth).json()["items"]
    pr = next(p for p in reqs if p["id"] == pilot_id)
    assert pr.get("share_link", {}).get("director_name") == "TEST_Director Alpha"


def test_cleanup(auth):
    # Delete pilot request first
    if _state.get("pilot_id"):
        r = requests.delete(f"{API}/admin/pilot-requests/{_state['pilot_id']}", headers=auth)
        assert r.status_code == 200
    # Delete share link
    r2 = requests.delete(f"{API}/admin/share-links/{_state['link']['id']}", headers=auth)
    assert r2.status_code == 200
    # Verify deletion — open now 404
    r3 = requests.post(f"{API}/share/{_state['link']['token']}/open")
    assert r3.status_code == 404
