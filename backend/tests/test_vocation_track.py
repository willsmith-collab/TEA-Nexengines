# Vocation Track feature: portal + staff endpoints (pick, phases, validation, auth, entered_by_staff)
import os
import pytest
import requests

BASE_URL = os.environ.get("REACT_APP_BACKEND_URL").rstrip("/")
API = f"{BASE_URL}/api/re"
RID = "a142a15d-3913-4c9c-820c-ed389613c8d9"  # Z-WILL SMITH (test resident)


@pytest.fixture(scope="module")
def staff():
    r = requests.post(f"{BASE_URL}/api/auth/login", json={"email": "qa.sa@theexchangealliance.org", "password": "QaSuper2026!x"})
    if r.status_code != 200:
        pytest.skip(f"staff login failed {r.status_code}")
    tok = r.json().get("token") or r.json().get("access_token")
    s = requests.Session()
    s.headers["Authorization"] = f"Bearer {tok}"
    return s


@pytest.fixture(scope="module")
def ptoken(staff):
    r = staff.post(f"{API}/residents/{RID}/portal-session")
    assert r.status_code in (200, 201), r.text
    return r.json()["token"]


# Catalog + shape
def test_staff_get_catalog(staff):
    r = staff.get(f"{API}/residents/{RID}/vocation-track")
    assert r.status_code == 200
    d = r.json()
    assert len(d["catalog"]) == 7
    counts = [len(c["tracks"]) for c in d["catalog"]]
    assert counts == [8, 5, 3, 3, 2, 3, 1] and sum(counts) == 25
    assert len(d["phases"]) == 4 and [p["phase"] for p in d["phases"]] == [1, 2, 3, 4]


# Auth
def test_portal_missing_token():
    assert requests.get(f"{API}/portal/resident/vocation-track").status_code == 401
    assert requests.post(f"{API}/portal/resident/vocation-track", json={"track_id": "cna"}).status_code == 401


def test_portal_bad_token():
    assert requests.get(f"{API}/portal/resident/vocation-track", params={"token": "rs_bogus"}).status_code == 401


def test_staff_no_auth():
    assert requests.get(f"{API}/residents/{RID}/vocation-track").status_code in (401, 403)
    assert requests.post(f"{API}/residents/{RID}/vocation-track", json={"track_id": "cna"}).status_code in (401, 403)
    assert requests.patch(f"{API}/residents/{RID}/vocation-track/phases/1", json={"done": True}).status_code in (401, 403)


# Phase before pick -> 409 (only valid if no track yet)
def test_phase_before_pick_409(staff):
    d = staff.get(f"{API}/residents/{RID}/vocation-track").json()
    if d["selected"]:
        pytest.skip("track already picked")
    assert staff.patch(f"{API}/residents/{RID}/vocation-track/phases/1", json={"done": True}).status_code == 409


def test_unknown_track_422(staff, ptoken):
    assert staff.post(f"{API}/residents/{RID}/vocation-track", json={"track_id": "astronaut"}).status_code == 422
    assert requests.post(f"{API}/portal/resident/vocation-track", params={"token": ptoken}, json={"track_id": "astronaut"}).status_code == 422


# Portal pick -> profile updated + entered_by_staff
def test_portal_pick_updates_profile(staff, ptoken):
    r = requests.post(f"{API}/portal/resident/vocation-track", params={"token": ptoken}, json={"track_id": "cna"})
    assert r.status_code == 200, r.text
    d = r.json()
    assert d["selected"]["id"] == "cna"
    assert d["selected"]["category"] == "Healthcare & Human Services"
    assert d["completed"] == 0
    g = requests.get(f"{API}/portal/resident/vocation-track", params={"token": ptoken}).json()
    assert g["selected"]["id"] == "cna"
    res = staff.get(f"{API}/residents/{RID}").json()
    res = res.get("resident", res)
    voc = res.get("vocation") or {}
    assert voc.get("trade_track") == d["selected"]["name"]
    assert voc.get("track_id") == "cna"
    last = voc["edits"][-1]
    assert last["changes"]["trade_track"]["to"] == d["selected"]["name"]
    assert last.get("entered_by_staff", {}).get("email") == "qa.sa@theexchangealliance.org"


def test_repick_same_is_noop(ptoken):
    r = requests.post(f"{API}/portal/resident/vocation-track", params={"token": ptoken}, json={"track_id": "cna"})
    assert r.status_code == 200 and r.json()["selected"]["id"] == "cna"


# Staff phases
def test_staff_phase_tick_and_portal_sees(staff, ptoken):
    r = staff.patch(f"{API}/residents/{RID}/vocation-track/phases/2", json={"done": True})
    assert r.status_code == 200
    d = r.json()
    p2 = d["phases"][1]
    assert p2["done"] is True and p2["done_by"]["name"] and p2["done_at"]
    assert d["completed"] == 1
    g = requests.get(f"{API}/portal/resident/vocation-track", params={"token": ptoken}).json()
    assert g["phases"][1]["done"] is True and g["completed"] == 1
    # untick
    r = staff.patch(f"{API}/residents/{RID}/vocation-track/phases/2", json={"done": False})
    assert r.json()["phases"][1]["done"] is False and r.json()["completed"] == 0


def test_unknown_phase_404(staff):
    assert staff.patch(f"{API}/residents/{RID}/vocation-track/phases/9", json={"done": True}).status_code == 404


def test_phase_bad_body_422(staff):
    assert staff.patch(f"{API}/residents/{RID}/vocation-track/phases/1", json={}).status_code == 422


# Switch resets phases
def test_switch_resets_phases(staff):
    staff.patch(f"{API}/residents/{RID}/vocation-track/phases/1", json={"done": True})
    r = staff.post(f"{API}/residents/{RID}/vocation-track", json={"track_id": "welder"})
    assert r.status_code == 200
    d = r.json()
    assert d["selected"]["id"] == "welder" and d["completed"] == 0
    assert all(not p["done"] for p in d["phases"])
    res = staff.get(f"{API}/residents/{RID}").json()
    res = res.get("resident", res)
    last = res["vocation"]["edits"][-1]
    assert "entered_by_staff" not in last
    assert last["actor"]["email"] == "qa.sa@theexchangealliance.org"
