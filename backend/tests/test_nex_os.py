"""Backend tests for NexEngines OS (NDS-1) schema + KPI + live-feed endpoints."""
import os
import pytest
import requests

BASE_URL = os.environ.get("REACT_APP_BACKEND_URL", "").rstrip("/") or "https://flow-enterprise-1.preview.emergentagent.com"
ADMIN_EMAIL = "william@nexengines.com"
ADMIN_PASSWORD = "qz4CDXZirHsKDuMM9mHoLg"


@pytest.fixture(scope="module")
def token():
    r = requests.post(f"{BASE_URL}/api/auth/login", json={"email": ADMIN_EMAIL, "password": ADMIN_PASSWORD}, timeout=15)
    assert r.status_code == 200, r.text
    return r.json()["token"]


@pytest.fixture
def auth_headers(token):
    return {"Authorization": f"Bearer {token}"}


# ---- SCHEMA ----
def test_public_schema_shape():
    r = requests.get(f"{BASE_URL}/api/nex-os/schema", timeout=15)
    assert r.status_code == 200, r.text
    schema = r.json()["schema"]
    assert schema["version"] == 1
    verts = schema["verticals"]
    ids = [v["id"] for v in verts]
    assert set(ids) == {"field_services", "legal_finance", "health_wellness"}
    for v in verts:
        assert len(v["kpis"]) == 4, f"{v['id']} kpis"
        assert len(v["steps"]) == 10, f"{v['id']} steps"
        assert len(v["capabilities"]) == 20, f"{v['id']} caps"
        # Step ids '01'..'10'
        assert [s["id"] for s in v["steps"]] == [f"{i+1:02d}" for i in range(10)]
        # Capability ids cap_01..cap_20
        assert [c["id"] for c in v["capabilities"]] == [f"cap_{i+1:02d}" for i in range(20)]


# ---- KPIs ----
def test_kpis_field_services_is_live():
    r = requests.get(f"{BASE_URL}/api/nex-os/kpis", params={"vertical": "field_services"}, timeout=15)
    assert r.status_code == 200
    data = r.json()
    assert data["vertical"] == "field_services"
    assert len(data["kpis"]) == 4
    # At least one KPI should be live (real data): volume=crm_contacts, capacity=users count
    live_flags = [k["is_live"] for k in data["kpis"]]
    assert any(live_flags), f"Expected at least one live KPI, got {data['kpis']}"


def test_kpis_legal_finance_demo():
    r = requests.get(f"{BASE_URL}/api/nex-os/kpis", params={"vertical": "legal_finance"}, timeout=15)
    assert r.status_code == 200
    kpis = {k["id"]: k for k in r.json()["kpis"]}
    for kid in ("revenue", "volume", "capacity", "unit_econ"):
        assert kpis[kid]["is_live"] is False
    assert kpis["revenue"]["value"] == 384210
    assert kpis["volume"]["value"] == 63
    assert kpis["capacity"]["value"] == 8
    assert kpis["unit_econ"]["value"] == 92


def test_kpis_health_wellness_demo():
    r = requests.get(f"{BASE_URL}/api/nex-os/kpis", params={"vertical": "health_wellness"}, timeout=15)
    assert r.status_code == 200
    for k in r.json()["kpis"]:
        assert k["is_live"] is False


# ---- LIVE FEED ----
def test_live_feed_field_services():
    r = requests.get(f"{BASE_URL}/api/nex-os/live-feed", params={"vertical": "field_services"}, timeout=15)
    assert r.status_code == 200
    events = r.json()["events"]
    assert isinstance(events, list) and len(events) > 0


def test_live_feed_legal_demo():
    r = requests.get(f"{BASE_URL}/api/nex-os/live-feed", params={"vertical": "legal_finance"}, timeout=15)
    assert r.status_code == 200
    events = r.json()["events"]
    assert len(events) == 5
    assert any("Whitmore" in e["message"] or "Retainer" in e["message"] for e in events)


# ---- STEP RECORDS ----
def test_step_records_field_step_01():
    r = requests.get(f"{BASE_URL}/api/nex-os/step-records", params={"vertical": "field_services", "step": "01"}, timeout=15)
    assert r.status_code == 200
    body = r.json()
    assert body["step"] == "01"
    assert isinstance(body["records"], list) and len(body["records"]) >= 1
    assert "coaching" in body and "step_title" in body


def test_step_records_other_step_demo():
    r = requests.get(f"{BASE_URL}/api/nex-os/step-records", params={"vertical": "legal_finance", "step": "05"}, timeout=15)
    assert r.status_code == 200
    body = r.json()
    assert len(body["records"]) == 3


def test_step_records_bad_step_404():
    r = requests.get(f"{BASE_URL}/api/nex-os/step-records", params={"vertical": "field_services", "step": "99"}, timeout=15)
    assert r.status_code == 404


# ---- ADMIN AUTH ----
def test_admin_schema_put_requires_auth():
    r = requests.put(f"{BASE_URL}/api/admin/nex-os/schema", json={"schema": {"verticals": []}}, timeout=15)
    assert r.status_code in (401, 403)


def test_admin_schema_get_requires_auth():
    r = requests.get(f"{BASE_URL}/api/admin/nex-os/schema", timeout=15)
    assert r.status_code in (401, 403)


def test_admin_schema_edit_and_reset(auth_headers):
    # GET current
    r = requests.get(f"{BASE_URL}/api/admin/nex-os/schema", headers=auth_headers, timeout=15)
    assert r.status_code == 200, r.text
    schema = r.json()["schema"]

    # Modify a label
    schema["verticals"][0]["kpis"][0]["label"] = "TEST_REVENUE_LABEL"
    put = requests.put(f"{BASE_URL}/api/admin/nex-os/schema", headers=auth_headers, json={"schema": schema}, timeout=15)
    assert put.status_code == 200, put.text
    saved = put.json()["schema"]
    assert saved["verticals"][0]["kpis"][0]["label"] == "TEST_REVENUE_LABEL"

    # Verify via public GET
    pub = requests.get(f"{BASE_URL}/api/nex-os/schema", timeout=15).json()["schema"]
    assert pub["verticals"][0]["kpis"][0]["label"] == "TEST_REVENUE_LABEL"

    # RESET
    rst = requests.post(f"{BASE_URL}/api/admin/nex-os/schema/reset", headers=auth_headers, timeout=15)
    assert rst.status_code == 200
    after = requests.get(f"{BASE_URL}/api/nex-os/schema", timeout=15).json()["schema"]
    assert after["verticals"][0]["kpis"][0]["label"] != "TEST_REVENUE_LABEL"
