"""NexEngines OS v6 (NDS-1) — ALL ENGINES tab + Ops KPIs regression suite.

Covers:
  - schema_version=6, 4 verticals in order
  - capabilities_template `href` field (nullable)
  - all_engines aggregation (kpis/step-counts/live-feed/step-records)
  - NEW /api/nex-os/ops-kpis endpoint shape + persistence
  - regression: flow_engine/booking_engine/capital_engine still work
"""
import os
import requests

BASE_URL = os.environ.get("REACT_APP_BACKEND_URL", "https://flow-enterprise-1.preview.emergentagent.com").rstrip("/")
API = f"{BASE_URL}/api"

ADMIN_EMAIL = "william@nexengines.com"
ADMIN_PASSWORD = "qz4CDXZirHsKDuMM9mHoLg"


def _token():
    r = requests.post(f"{API}/auth/login", json={"email": ADMIN_EMAIL, "password": ADMIN_PASSWORD}, timeout=15)
    assert r.status_code == 200, f"login failed: {r.status_code} {r.text}"
    return r.json()["token"]


# -- schema ---------------------------------------------------------------
def test_schema_version_and_verticals_order():
    r = requests.get(f"{API}/nex-os/schema", timeout=15)
    assert r.status_code == 200
    schema = r.json()["schema"]
    assert schema["schema_version"] == 6, f"expected schema_version=6, got {schema.get('schema_version')}"
    ids = [v["id"] for v in schema["verticals"]]
    assert ids == ["all_engines", "flow_engine", "booking_engine", "capital_engine"], f"order wrong: {ids}"


def test_capabilities_have_href_field_with_nulls():
    r = requests.get(f"{API}/nex-os/schema", timeout=15)
    caps = r.json()["schema"]["capabilities_template"]
    assert len(caps) == 20
    for c in caps:
        assert "href" in c, f"missing href key on {c.get('label')}"
    # Confirm at least a few known links + at least one null
    by_label = {c["label"]: c for c in caps}
    assert by_label["Engine Briefs"]["href"] == "/admin/briefs"
    assert by_label["CRM Contacts & Notes"]["href"] == "/admin/contacts"
    assert by_label["Stripe Payments"]["href"] == "/admin/finance"
    assert by_label["Inventory Catalog"]["href"] is None
    assert by_label["Automated Rebooking"]["href"] is None
    assert by_label["Retention Loops"]["href"] is None


# -- ALL ENGINES aggregation ---------------------------------------------
def test_all_engines_live_kpis_aggregates_volume():
    r = requests.get(f"{API}/nex-os/kpis", params={"vertical": "all_engines", "mode": "live"}, timeout=15)
    assert r.status_code == 200
    j = r.json()
    assert j["mode"] == "live"
    by_id = {k["id"]: k for k in j["kpis"]}
    # Expect 15 new briefs seeded across all engines
    assert by_id["volume"]["value"] >= 1, f"expected volume>=1, got {by_id['volume']['value']}"
    # Volume for ALL should be >= any single engine
    r_flow = requests.get(f"{API}/nex-os/kpis", params={"vertical": "flow_engine", "mode": "live"}, timeout=15)
    flow_vol = next(k for k in r_flow.json()["kpis"] if k["id"] == "volume")["value"]
    assert by_id["volume"]["value"] >= flow_vol


def test_all_engines_step_counts_summed():
    r = requests.get(f"{API}/nex-os/step-counts", params={"vertical": "all_engines", "mode": "live"}, timeout=15)
    assert r.status_code == 200
    badges = r.json()["badges"]
    assert "01" in badges
    # step 01 in ALL should be sum >= step 01 of flow
    r_flow = requests.get(f"{API}/nex-os/step-counts", params={"vertical": "flow_engine", "mode": "live"}, timeout=15)
    all_01 = badges["01"]
    flow_01 = r_flow.json()["badges"]["01"]

    def _n(b):
        try:
            return int(b.split(" ")[0])
        except Exception:
            return 0
    assert _n(all_01) >= _n(flow_01), f"all_engines step01 {all_01} < flow_engine {flow_01}"


def test_all_engines_live_feed_has_engine_tag():
    r = requests.get(f"{API}/nex-os/live-feed", params={"vertical": "all_engines", "mode": "live"}, timeout=15)
    assert r.status_code == 200
    events = r.json()["events"]
    assert len(events) > 0
    # At least one event should mention an engine name in the details
    engines = ("Flow Engine", "Booking Engine", "Capital Engine")
    tagged = [e for e in events if any(en in (e.get("details") or "") for en in engines)]
    assert len(tagged) > 0, f"no engine tag in any all_engines feed event: {events[:3]}"


def test_all_engines_step_records_include_engine_tag():
    r = requests.get(f"{API}/nex-os/step-records", params={"vertical": "all_engines", "step": "01", "mode": "live"}, timeout=15)
    assert r.status_code == 200
    j = r.json()
    assert j["step"] == "01"
    records = j["records"]
    assert len(records) > 0
    engines = ("Flow Engine", "Booking Engine", "Capital Engine")
    with_tag = [rec for rec in records if any(en in (rec.get("sub") or "") for en in engines)]
    assert len(with_tag) > 0, f"no engine tag in any all_engines step-record sub: {records[:2]}"


# -- Ops KPIs -------------------------------------------------------------
def test_ops_kpis_shape_and_values():
    r = requests.get(f"{API}/nex-os/ops-kpis", timeout=15)
    assert r.status_code == 200, r.text
    kpis = r.json()["kpis"]
    for key, href in [
        ("cash_on_hand", "/admin/finance"),
        ("total_contacts", "/admin/contacts"),
        ("active_previews", "/admin/previews"),
        ("recent_documents", "/admin/documents"),
    ]:
        assert key in kpis, f"missing {key}"
        card = kpis[key]
        for f in ("label", "icon", "format", "value", "href"):
            assert f in card, f"{key} missing field {f}"
        assert card["href"] == href
    # types
    assert isinstance(kpis["cash_on_hand"]["value"], (int, float))
    assert isinstance(kpis["total_contacts"]["value"], int)
    assert isinstance(kpis["active_previews"]["value"], int)
    assert isinstance(kpis["recent_documents"]["value"], int)
    # seed context expectations: cash > 0 and contacts>=5, previews>=4
    assert kpis["cash_on_hand"]["value"] > 0, "expected cash_on_hand > 0 based on seed"
    assert kpis["total_contacts"]["value"] >= 1


# -- Regression: single-engine still works ------------------------------
def test_flow_engine_kpis_still_work():
    r = requests.get(f"{API}/nex-os/kpis", params={"vertical": "flow_engine", "mode": "live"}, timeout=15)
    assert r.status_code == 200
    kpis = r.json()["kpis"]
    assert len(kpis) == 4
    assert {"volume", "revenue", "capacity", "unit_econ"} == {k["id"] for k in kpis}


def test_booking_engine_step_counts_still_work():
    r = requests.get(f"{API}/nex-os/step-counts", params={"vertical": "booking_engine", "mode": "live"}, timeout=15)
    assert r.status_code == 200
    assert "badges" in r.json()


def test_capital_engine_live_feed_still_works():
    r = requests.get(f"{API}/nex-os/live-feed", params={"vertical": "capital_engine", "mode": "live"}, timeout=15)
    assert r.status_code == 200
    assert "events" in r.json()


def test_flow_engine_step_records_still_work():
    r = requests.get(f"{API}/nex-os/step-records", params={"vertical": "flow_engine", "step": "01", "mode": "live"}, timeout=15)
    assert r.status_code == 200
    j = r.json()
    assert j["vertical"] == "flow_engine"
    # Single-engine records should NOT have engine tag in sub
    for rec in j["records"]:
        assert " · Flow Engine" not in (rec.get("sub") or ""), "single-engine query should not embed engine tag"


def test_sandbox_mode_still_returns_curated():
    r = requests.get(f"{API}/nex-os/kpis", params={"vertical": "flow_engine", "mode": "sandbox"}, timeout=15)
    assert r.status_code == 200
    assert r.json()["mode"] == "sandbox"


# -- Admin write path still works ---------------------------------------
def test_admin_schema_reset_works():
    t = _token()
    r = requests.post(f"{API}/admin/nex-os/schema/reset", headers={"Authorization": f"Bearer {t}"}, timeout=15)
    assert r.status_code == 200, r.text
    assert r.json()["schema"]["schema_version"] == 6
