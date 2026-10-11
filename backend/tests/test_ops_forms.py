"""Backend tests for Ops Forms + Card Configs + Billing endpoints (iteration_45 B4/B5)."""
import os
import time
import pytest
import requests

BASE = os.environ.get("REACT_APP_BACKEND_URL", "").rstrip("/")
API = f"{BASE}/api"
ADMIN = {"email": "william@nexengines.com", "password": "qz4CDXZirHsKDuMM9mHoLg"}


@pytest.fixture(scope="session")
def tok():
    r = requests.post(f"{API}/auth/login", json=ADMIN, timeout=30)
    assert r.status_code == 200, r.text
    return r.json()["token"]


@pytest.fixture(scope="session")
def h(tok):
    return {"Authorization": f"Bearer {tok}"}


# --- Ops forms CRUD + validation ---
class TestFormsBuilder:
    def test_list_forms_includes_builtins(self, h):
        r = requests.get(f"{API}/admin/ops/forms", headers=h, timeout=30)
        assert r.status_code == 200
        data = r.json()
        ids = {f["id"] for f in data["forms"]}
        for b in ("builtin:credit_usage", "builtin:credit_topup", "builtin:add_project",
                  "builtin:add_contact", "builtin:send_sms", "builtin:pilot_request"):
            assert b in ids, f"missing {b}"

    def test_create_update_delete_custom_form(self, h):
        r = requests.post(f"{API}/admin/ops/forms", headers=h, json={
            "name": "TEST_ops_regress", "description": "regress",
            "fields": [
                {"label": "Location", "type": "text", "required": True},
                {"label": "Count", "type": "number"},
                {"label": "Kind", "type": "select", "options": ["A", "B"]},
            ],
        }, timeout=30)
        assert r.status_code in (200, 201), r.text
        fid = r.json()["id"]

        # Record missing required field -> 400
        rec = requests.post(f"{API}/admin/ops/forms/{fid}/records", headers=h,
                            json={"values": {"Count": 2}}, timeout=30)
        assert rec.status_code == 400, rec.text

        # Dropdown invalid value -> 400
        bad = requests.post(f"{API}/admin/ops/forms/{fid}/records", headers=h,
                            json={"values": {"location": "x", "kind": "Z"}}, timeout=30)
        assert bad.status_code == 400, bad.text

        # Clean up
        d = requests.delete(f"{API}/admin/ops/forms/{fid}", headers=h, timeout=30)
        assert d.status_code in (200, 204)

    def test_update_builtin_hide_optional(self, h):
        r = requests.put(f"{API}/admin/ops/forms/builtin:credit_usage", headers=h, json={
            "name": "Log Credit Usage",
            "fields": [
                {"key": "project_id", "label": "Project", "type": "project", "required": False},
                {"key": "actual_credits", "label": "Actual credits consumed", "type": "number", "required": True},
                {"key": "note", "label": "Memo", "type": "textarea", "required": False, "hidden": True},
            ],
        }, timeout=30)
        assert r.status_code == 200, r.text
        form = r.json()
        note = next(f for f in form["fields"] if f["key"] == "note")
        assert note["label"] == "Memo"
        assert note["hidden"] is True

        # Required cannot hide
        r2 = requests.put(f"{API}/admin/ops/forms/builtin:credit_usage", headers=h, json={
            "name": "Log Credit Usage",
            "fields": [
                {"key": "actual_credits", "label": "Actual credits consumed", "type": "number", "required": True, "hidden": True},
            ],
        }, timeout=30)
        assert r2.status_code == 200
        req_field = next(f for f in r2.json()["fields"] if f["key"] == "actual_credits")
        assert req_field["hidden"] is False, "required field must not be hideable"

        # Reset
        rst = requests.delete(f"{API}/admin/ops/forms/builtin:credit_usage", headers=h, timeout=30)
        assert rst.status_code in (200, 204)
        r3 = requests.get(f"{API}/admin/ops/forms", headers=h, timeout=30)
        cu = next(f for f in r3.json()["forms"] if f["id"] == "builtin:credit_usage")
        note = next(f for f in cu["fields"] if f["key"] == "note")
        assert note["label"] == "Note", "reset should restore label"
        assert not note.get("hidden")


# --- Card config validation (B4) ---
class TestCardConfig:
    def test_card_list(self, h):
        r = requests.get(f"{API}/admin/ops/cards", headers=h, timeout=30)
        assert r.status_code == 200
        assert "cards" in r.json()

    def test_bad_link_rejected(self, h):
        r = requests.put(f"{API}/admin/ops/cards/cap_21", headers=h, json={
            "link_href": "javascript:alert(1)", "link_target": "new", "forms": [], "counter": "none",
        }, timeout=30)
        assert r.status_code == 400, r.text

    def test_unknown_form_404(self, h):
        r = requests.put(f"{API}/admin/ops/cards/cap_21", headers=h, json={
            "link_href": "/admin/forms", "link_target": "same",
            "forms": ["form_does_not_exist_xyz"], "counter": "none",
        }, timeout=30)
        assert r.status_code == 404, r.text

    def test_save_valid_config_and_restore(self, h):
        # Create a test form to attach
        f = requests.post(f"{API}/admin/ops/forms", headers=h, json={
            "name": "TEST_card_attach", "fields": [{"label": "x", "type": "text"}],
        }, timeout=30)
        assert f.status_code in (200, 201)
        fid = f.json()["id"]
        try:
            r = requests.put(f"{API}/admin/ops/cards/cap_21", headers=h, json={
                "link_href": "/admin/forms", "link_target": "same",
                "forms": [fid], "label": "TEST Build A",
                "counter": "entries_week", "counter_form": fid,
            }, timeout=30)
            assert r.status_code == 200, r.text
            # Verify persisted
            lst = requests.get(f"{API}/admin/ops/cards", headers=h, timeout=30).json()["cards"]
            assert lst["cap_21"]["label"] == "TEST Build A"
            assert lst["cap_21"]["link_target"] == "same"
            assert fid in lst["cap_21"]["forms"]
        finally:
            # Restore cap_21 (B5)
            requests.put(f"{API}/admin/ops/cards/cap_21", headers=h, json={
                "link_href": "", "link_target": "new", "forms": [],
                "label": None, "description": None, "status": None, "counter": "none",
            }, timeout=30)
            requests.delete(f"{API}/admin/ops/forms/{fid}", headers=h, timeout=30)


# --- Billing usage + topup + undo (B1) ---
class TestBillingWithUndo:
    def test_log_usage_and_undo(self, h):
        r = requests.post(f"{API}/admin/billing/usage", headers=h,
                          json={"actual_credits": 1, "note": "TEST-ops-regress"}, timeout=30)
        assert r.status_code == 200, r.text
        entries = requests.get(f"{API}/admin/billing/entries?limit=20", headers=h, timeout=30).json()
        items = entries.get("entries") or entries.get("items") or []
        eid = None
        for e in items:
            if (e.get("note") or "").startswith("TEST-ops-regress"):
                eid = e.get("id"); break
        assert eid, f"entry not visible in list: {items[:3]}"
        d = requests.delete(f"{API}/admin/billing/entries/{eid}", headers=h, timeout=30)
        assert d.status_code in (200, 204)

    def test_topup_and_undo(self, h):
        r = requests.post(f"{API}/admin/billing/topup", headers=h,
                          json={"credits": 1, "note": "TEST-ops-topup"}, timeout=30)
        assert r.status_code == 200, r.text
        entries = requests.get(f"{API}/admin/billing/entries?limit=20", headers=h, timeout=30).json()
        items = entries.get("entries") or entries.get("items") or []
        eid = next((e.get("id") for e in items if (e.get("note") or "").startswith("TEST-ops-topup")), None)
        assert eid
        d = requests.delete(f"{API}/admin/billing/entries/{eid}", headers=h, timeout=30)
        assert d.status_code in (200, 204)


# --- Staff (non-partner) 403 (B6 implicit) ---
class TestStaffForbidden:
    def test_non_partner_cannot_save_card(self):
        # Try with second admin — role might be admin not partner.
        r = requests.post(f"{API}/auth/login",
                          json={"email": "r.hatch@nexengines.com", "password": "Nexengines2024!"}, timeout=30)
        if r.status_code != 200:
            pytest.skip("second account login unavailable")
        tok = r.json()["token"]
        role = r.json().get("user", {}).get("role")
        if role == "partner":
            pytest.skip("account is partner, cannot assert 403")
        h2 = {"Authorization": f"Bearer {tok}"}
        res = requests.put(f"{API}/admin/ops/cards/cap_21", headers=h2, json={
            "link_href": "", "link_target": "new", "forms": [], "counter": "none",
        }, timeout=30)
        assert res.status_code == 403
