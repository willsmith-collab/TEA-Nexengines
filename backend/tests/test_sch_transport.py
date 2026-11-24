# Scheduler Transportation card (sch_transport) + resident portal van route — regression tests
import os
import pytest
import requests

BASE_URL = os.environ.get("REACT_APP_BACKEND_URL", "").rstrip("/") or open("/app/frontend/.env").read().split("REACT_APP_BACKEND_URL=")[1].split()[0].rstrip("/")
API = f"{BASE_URL}/api/sch/transport"
DAY = "2026-11-24"


@pytest.fixture(scope="module")
def s():
    r = requests.post(f"{BASE_URL}/api/auth/sign-in", json={"identifier": "qa.sa@theexchangealliance.org", "pin": "246810"})
    if r.status_code != 200:
        pytest.skip(f"login failed {r.status_code}")
    tok = r.json().get("token") or r.json().get("access_token")
    ses = requests.Session()
    ses.headers.update({"Authorization": f"Bearer {tok}"})
    return ses


@pytest.fixture(scope="module")
def ptok():
    return open("/root/ptok").read().strip()


# Day view
def test_day_view(s):
    r = s.get(f"{API}/day", params={"day": DAY})
    assert r.status_code == 200
    d = r.json()
    assert d["maps_ready"] is True and d["can_roster"] is True
    assert len(d["depots"]) == 2 and "211 1st Ave S" in d["depots"][1]
    am, pm = d["runs"]
    assert am["run"] == "am" and pm["run"] == "pm"
    assert am["stops"], "expected stops on 2026-11-24"
    assert any(c["name"] == "QA Super Admin" for c in am["coordinators"])
    assert "-05:00" in am["stops"][0]["time"]  # Eastern


def test_unauth_day_view():
    assert requests.get(f"{API}/day", params={"day": DAY}).status_code in (401, 403)


# Optimize
def test_optimize(s):
    r = s.post(f"{API}/{DAY}/am/optimize")
    assert r.status_code == 200, r.text
    d = r.json()
    assert d["optimized"] is True and d["optimized_at"]
    assert "google.com/maps/dir" in d["nav_url"] and "waypoints" in d["nav_url"]
    # persisted
    d2 = s.get(f"{API}/day", params={"day": DAY}).json()["runs"][0]
    assert d2["optimized"] is True


# Depot switch then restore
def test_depot(s):
    r = s.post(f"{API}/{DAY}/am/depot/1")
    assert r.status_code == 200 and r.json()["depot"] == 1 and "211 1st" in r.json()["depot_address"]
    assert r.json()["optimized"] is False
    assert s.post(f"{API}/{DAY}/am/depot/5").status_code == 422
    r = s.post(f"{API}/{DAY}/am/depot/0")
    assert r.json()["depot"] == 0


# Rider off / on
def test_rider_toggle(s):
    run = s.get(f"{API}/day", params={"day": DAY}).json()["runs"][0]
    x = run["stops"][0]["riders"][0]
    n = run["rider_count"]
    r = s.post(f"{API}/{DAY}/am/rider", json={"event_id": x["event_id"], "resident_id": x["resident_id"], "on": False}).json()
    assert any(e["resident_id"] == x["resident_id"] for e in r["excluded"]) and r["rider_count"] == n - 1
    r = s.post(f"{API}/{DAY}/am/rider", json={"event_id": x["event_id"], "resident_id": x["resident_id"], "on": True}).json()
    assert not any(e["resident_id"] == x["resident_id"] and e["event_id"] == x["event_id"] for e in r["excluded"]) and r["rider_count"] == n


# Roster
def test_people_groups(s):
    p = s.get(f"{API}/people").json()["people"]
    kinds = {x["kind"] for x in p}
    assert {"staff", "resident"} <= kinds


def test_roster_crud(s):
    staff = next(x for x in s.get(f"{API}/people").json()["people"] if x["kind"] == "staff")
    r = s.post(f"{API}/roster", json={"person_kind": "staff", "person_id": staff["id"], "date": "2026-11-25", "start": "06:00", "end": "10:00"})
    assert r.status_code == 201, r.text
    cid = r.json()["id"]
    try:
        rows = s.get(f"{API}/roster").json()["rows"]
        assert any(x["id"] == cid for x in rows)
    finally:
        assert s.delete(f"{API}/roster/{cid}").status_code == 200
    assert not any(x["id"] == cid for x in s.get(f"{API}/roster").json()["rows"])


def test_roster_validation(s):
    staff = next(x for x in s.get(f"{API}/people").json()["people"] if x["kind"] == "staff")
    assert s.post(f"{API}/roster", json={"person_kind": "staff", "person_id": staff["id"], "date": "2026-11-25", "start": "10:00", "end": "09:00"}).status_code == 422
    assert s.post(f"{API}/roster", json={"person_kind": "staff", "person_id": "nope", "date": "2026-11-25", "start": "06:00", "end": "09:00"}).status_code == 404


def test_roster_bad_date(s):
    staff = next(x for x in s.get(f"{API}/people").json()["people"] if x["kind"] == "staff")
    r = s.post(f"{API}/roster", json={"person_kind": "staff", "person_id": staff["id"], "date": "not-a-date", "start": "06:00", "end": "09:00"})
    assert r.status_code in (400, 422), f"bad date -> {r.status_code}"


# Portal
def test_portal_view(ptok):
    r = requests.get(f"{BASE_URL}/api/sch/portal/transport", params={"token": ptok, "day": DAY})
    assert r.status_code == 200, r.text
    d = r.json()
    assert [x["run"] for x in d["runs"]] == ["am", "pm"]
    for run in d["runs"]:
        assert "excluded" not in run and "mine_off" in run
        for st in run["stops"]:
            assert isinstance(st["riders"], int)
        for c in run["coordinators"]:
            assert set(c) == {"name", "start", "end"}


def test_portal_bad_token():
    r = requests.get(f"{BASE_URL}/api/sch/portal/transport", params={"token": "rp_bogus"})
    assert r.status_code in (401, 403, 404)


def test_portal_join_foreign_shift(ptok):
    r = requests.post(f"{BASE_URL}/api/sch/portal/transport/join", params={"token": ptok}, json={"event_id": "nope", "resident_id": "x", "on": True})
    assert r.status_code == 404
