"""Backend tests for NexEngines OS v5 (LIVE/SANDBOX + Flow/Booking/Capital)."""
import os
import pytest
import requests

BASE_URL = os.environ.get("REACT_APP_BACKEND_URL", "").rstrip("/")
assert BASE_URL, "REACT_APP_BACKEND_URL missing"
ADMIN_EMAIL = "william@nexengines.com"
ADMIN_PASSWORD = "qz4CDXZirHsKDuMM9mHoLg"

VERTICALS = {"flow_engine", "booking_engine", "capital_engine"}


@pytest.fixture(scope="module")
def token():
    r = requests.post(f"{BASE_URL}/api/auth/login",
                      json={"email": ADMIN_EMAIL, "password": ADMIN_PASSWORD}, timeout=15)
    assert r.status_code == 200, r.text
    return r.json()["token"]


@pytest.fixture
def auth_headers(token):
    return {"Authorization": f"Bearer {token}"}


# ---- SCHEMA shape ----
def test_public_schema_v5():
    r = requests.get(f"{BASE_URL}/api/nex-os/schema", timeout=15)
    assert r.status_code == 200
    schema = r.json()["schema"]
    assert schema.get("schema_version") == 5, f"schema_version={schema.get('schema_version')}"
    ids = {v["id"] for v in schema["verticals"]}
    assert ids == VERTICALS, f"got {ids}"
    for v in schema["verticals"]:
        assert len(v["kpis"]) == 4
        assert len(v["steps"]) == 10
        assert len(v["capabilities"]) == 20


# ---- KPIs LIVE ----
def test_kpis_flow_engine_live():
    r = requests.get(f"{BASE_URL}/api/nex-os/kpis",
                     params={"vertical": "flow_engine", "mode": "live"}, timeout=15)
    assert r.status_code == 200
    data = r.json()
    assert data["mode"] == "live"
    assert len(data["kpis"]) == 4
    kpi_ids = [k["id"] for k in data["kpis"]]
    assert kpi_ids == ["revenue", "volume", "capacity", "unit_econ"]
    for k in data["kpis"]:
        assert k["is_live"] is True
        assert isinstance(k["value"], (int, float))


def test_kpis_flow_engine_sandbox():
    r = requests.get(f"{BASE_URL}/api/nex-os/kpis",
                     params={"vertical": "flow_engine", "mode": "sandbox"}, timeout=15)
    assert r.status_code == 200
    data = r.json()
    assert data["mode"] == "sandbox"
    # sandbox unit_econ set to 98 in schema
    kpis = {k["id"]: k for k in data["kpis"]}
    assert kpis["unit_econ"]["value"] == 98


def test_kpis_booking_capital_live():
    for vid in ("booking_engine", "capital_engine"):
        r = requests.get(f"{BASE_URL}/api/nex-os/kpis",
                         params={"vertical": vid, "mode": "live"}, timeout=15)
        assert r.status_code == 200, vid
        assert len(r.json()["kpis"]) == 4


# ---- STEP COUNTS ----
def test_step_counts_flow_live():
    r = requests.get(f"{BASE_URL}/api/nex-os/step-counts",
                     params={"vertical": "flow_engine", "mode": "live"}, timeout=15)
    assert r.status_code == 200
    data = r.json()
    assert data["mode"] == "live"
    badges = data["badges"]
    assert set(badges.keys()) == {f"{i+1:02d}" for i in range(10)}


def test_step_counts_flow_sandbox():
    r = requests.get(f"{BASE_URL}/api/nex-os/step-counts",
                     params={"vertical": "flow_engine", "mode": "sandbox"}, timeout=15)
    assert r.status_code == 200
    badges = r.json()["badges"]
    assert badges["01"] == "1 New"


# ---- LIVE FEED ----
def test_live_feed_flow_live_shape():
    r = requests.get(f"{BASE_URL}/api/nex-os/live-feed",
                     params={"vertical": "flow_engine", "mode": "live"}, timeout=15)
    assert r.status_code == 200
    events = r.json()["events"]
    assert isinstance(events, list) and len(events) >= 1
    for e in events:
        assert "event" in e and "details" in e and "time" in e
        # Guard against title/details duplicates
        assert e["event"].strip().lower() != e["details"].strip().lower(), e


def test_live_feed_sandbox():
    r = requests.get(f"{BASE_URL}/api/nex-os/live-feed",
                     params={"vertical": "flow_engine", "mode": "sandbox"}, timeout=15)
    assert r.status_code == 200
    events = r.json()["events"]
    assert len(events) >= 1


# ---- STEP RECORDS ----
def test_step_records_flow_step01_live_has_brief_id():
    r = requests.get(f"{BASE_URL}/api/nex-os/step-records",
                     params={"vertical": "flow_engine", "step": "01", "mode": "live"}, timeout=15)
    assert r.status_code == 200
    body = r.json()
    assert body["step"] == "01"
    records = body["records"]
    assert isinstance(records, list) and len(records) >= 1
    # In live mode with real briefs we expect brief_id populated
    real = [rec for rec in records if rec.get("brief_id")]
    assert len(real) >= 1, f"No brief_id populated: {records[:2]}"


def test_step_records_bad_step_404():
    r = requests.get(f"{BASE_URL}/api/nex-os/step-records",
                     params={"vertical": "flow_engine", "step": "99", "mode": "live"}, timeout=15)
    assert r.status_code == 404


# ---- ADMIN AUTH ----
def test_admin_schema_get_no_auth():
    r = requests.get(f"{BASE_URL}/api/admin/nex-os/schema", timeout=15)
    assert r.status_code in (401, 403)


def test_admin_schema_put_no_auth():
    r = requests.put(f"{BASE_URL}/api/admin/nex-os/schema",
                     json={"schema": {"verticals": []}}, timeout=15)
    assert r.status_code in (401, 403)


def test_admin_schema_reset_partner(auth_headers):
    r = requests.post(f"{BASE_URL}/api/admin/nex-os/schema/reset", headers=auth_headers, timeout=15)
    assert r.status_code == 200
    body = r.json()
    assert body["success"] is True
    assert body["schema"]["schema_version"] == 5
    ids = {v["id"] for v in body["schema"]["verticals"]}
    assert ids == VERTICALS


def test_admin_schema_get_and_put_roundtrip(auth_headers):
    g = requests.get(f"{BASE_URL}/api/admin/nex-os/schema", headers=auth_headers, timeout=15)
    assert g.status_code == 200
    schema = g.json()["schema"]
    original = schema["verticals"][0]["kpis"][0]["label"]
    schema["verticals"][0]["kpis"][0]["label"] = "TEST_V5_LABEL"
    p = requests.put(f"{BASE_URL}/api/admin/nex-os/schema", headers=auth_headers,
                     json={"schema": schema}, timeout=15)
    assert p.status_code == 200
    # verify
    pub = requests.get(f"{BASE_URL}/api/nex-os/schema", timeout=15).json()["schema"]
    assert pub["verticals"][0]["kpis"][0]["label"] == "TEST_V5_LABEL"
    # reset
    requests.post(f"{BASE_URL}/api/admin/nex-os/schema/reset", headers=auth_headers, timeout=15)
    after = requests.get(f"{BASE_URL}/api/nex-os/schema", timeout=15).json()["schema"]
    assert after["verticals"][0]["kpis"][0]["label"] != "TEST_V5_LABEL"
    assert after["schema_version"] == 5


# ---- REGRESSION ----
def test_admin_briefs_still_works(auth_headers):
    r = requests.get(f"{BASE_URL}/api/admin/briefs", headers=auth_headers, timeout=15)
    assert r.status_code == 200
