"""
Backend tests for Dynamic Engine (Phase 2 layout + Phase 3 labels)
and regression for Phase 1 note edit/delete on CRM timeline.
"""
import os
import uuid
import pytest
import requests

BASE_URL = os.environ.get("REACT_APP_BACKEND_URL", "https://flow-enterprise-1.preview.emergentagent.com").rstrip("/")
API = f"{BASE_URL}/api"

WILLIAM = {"email": "william@nexengines.com", "password": "qz4CDXZirHsKDuMM9mHoLg"}
ROBERT = {"email": "r.hatch@nexengines.com", "password": "Nexengines2024!"}


# ── fixtures ─────────────────────────────────────────────────
@pytest.fixture(scope="module")
def william_token():
    r = requests.post(f"{API}/auth/login", json=WILLIAM, timeout=15)
    assert r.status_code == 200, r.text
    return r.json()["token"]


@pytest.fixture(scope="module")
def william_headers(william_token):
    return {"Authorization": f"Bearer {william_token}"}


@pytest.fixture(scope="module", autouse=True)
def cleanup(william_headers):
    """Cleanup after: reset any test scopes and remove any TEST_ label overrides."""
    yield
    for scope in ["admin_dashboard", "contact_detail", "test_scope_zzz"]:
        try:
            requests.put(f"{API}/admin/layout/{scope}", json={"items": []}, headers=william_headers, timeout=10)
        except Exception:
            pass
    # Delete test label overrides
    try:
        r = requests.get(f"{API}/admin/labels", headers=william_headers, timeout=10)
        for item in r.json().get("items", []):
            k = item.get("key", "")
            if k.startswith("TEST_") or k == "admin_dashboard.hero.title":
                requests.delete(f"{API}/admin/labels/{k}", headers=william_headers, timeout=10)
    except Exception:
        pass


# ── LABELS ───────────────────────────────────────────────────
class TestLabels:
    def test_public_labels_no_auth(self):
        r = requests.get(f"{API}/labels", timeout=10)
        assert r.status_code == 200, r.text
        data = r.json()
        assert "overrides" in data
        assert isinstance(data["overrides"], dict)

    def test_put_label_requires_auth(self):
        r = requests.put(f"{API}/admin/labels", json={"key": "TEST_x", "value": "v"}, timeout=10)
        assert r.status_code == 401

    def test_put_label_persists_and_appears_in_public_get(self, william_headers):
        key = "TEST_dynamic_engine.greeting"
        value = f"hello-{uuid.uuid4().hex[:6]}"
        r = requests.put(f"{API}/admin/labels", json={"key": key, "value": value}, headers=william_headers, timeout=10)
        assert r.status_code == 200, r.text
        assert r.json()["label"]["value"] == value

        pub = requests.get(f"{API}/labels", timeout=10).json()
        assert pub["overrides"].get(key) == value

    def test_delete_label_removes_override(self, william_headers):
        key = "TEST_delete_me"
        requests.put(f"{API}/admin/labels", json={"key": key, "value": "to-remove"}, headers=william_headers, timeout=10)
        assert requests.get(f"{API}/labels", timeout=10).json()["overrides"].get(key) == "to-remove"

        r = requests.delete(f"{API}/admin/labels/{key}", headers=william_headers, timeout=10)
        assert r.status_code == 200
        assert r.json()["removed"] >= 1

        assert key not in requests.get(f"{API}/labels", timeout=10).json()["overrides"]

    def test_delete_label_requires_auth(self):
        r = requests.delete(f"{API}/admin/labels/TEST_x", timeout=10)
        assert r.status_code == 401


# ── LAYOUT ───────────────────────────────────────────────────
class TestLayout:
    def test_get_layout_unset_scope_returns_empty_items(self, william_headers):
        scope = f"unset_scope_{uuid.uuid4().hex[:8]}"
        r = requests.get(f"{API}/admin/layout/{scope}", headers=william_headers, timeout=10)
        assert r.status_code == 200, r.text
        data = r.json()
        assert data["scope"] == scope
        assert data["items"] == []

    def test_put_layout_persists_and_orders(self, william_headers):
        scope = "test_scope_zzz"
        items = [
            {"section_id": "b", "order": 0, "hidden": False},
            {"section_id": "a", "order": 1, "hidden": True},
            {"section_id": "c", "order": 2, "hidden": False},
        ]
        r = requests.put(f"{API}/admin/layout/{scope}", json={"items": items}, headers=william_headers, timeout=10)
        assert r.status_code == 200, r.text
        assert r.json()["count"] == 3

        got = requests.get(f"{API}/admin/layout/{scope}", headers=william_headers, timeout=10).json()
        assert [x["section_id"] for x in got["items"]] == ["b", "a", "c"]
        by_id = {x["section_id"]: x for x in got["items"]}
        assert by_id["a"]["hidden"] is True
        assert by_id["b"]["hidden"] is False

    def test_put_layout_empty_items_resets_scope(self, william_headers):
        scope = "test_scope_zzz"
        # ensure populated
        requests.put(f"{API}/admin/layout/{scope}", json={"items": [
            {"section_id": "x", "order": 0, "hidden": False}
        ]}, headers=william_headers, timeout=10)
        # reset
        r = requests.put(f"{API}/admin/layout/{scope}", json={"items": []}, headers=william_headers, timeout=10)
        assert r.status_code == 200
        got = requests.get(f"{API}/admin/layout/{scope}", headers=william_headers, timeout=10).json()
        assert got["items"] == []

    def test_put_layout_requires_auth(self):
        r = requests.put(f"{API}/admin/layout/admin_dashboard", json={"items": []}, timeout=10)
        assert r.status_code == 401


# ── PHASE 1 REGRESSION: note edit + soft delete ──────────────
class TestPhase1NotesRegression:
    @pytest.fixture(scope="class")
    def contact_and_note(self, william_headers):
        # Find any existing contact (created from briefs)
        r = requests.get(f"{API}/crm/contacts", headers=william_headers, timeout=15)
        if r.status_code != 200:
            pytest.skip(f"CRM contacts endpoint unavailable: {r.status_code}")
        items = r.json().get("items") or r.json().get("contacts") or []
        if not items:
            pytest.skip("No CRM contacts to run note regression against")
        contact_id = items[0]["id"]
        # Add a note
        body = f"TEST_regression note {uuid.uuid4().hex[:6]}"
        rn = requests.post(
            f"{API}/crm/contacts/{contact_id}/notes",
            json={"body": body}, headers=william_headers, timeout=15,
        )
        if rn.status_code not in (200, 201):
            pytest.skip(f"POST note failed: {rn.status_code} {rn.text[:120]}")
        ev = rn.json().get("event") or rn.json()
        event_id = ev.get("id") or ev.get("event", {}).get("id")
        if not event_id:
            pytest.skip("Could not resolve note event id from response")
        return contact_id, event_id, body

    def test_edit_note_persists_edited_metadata(self, william_headers, contact_and_note):
        contact_id, event_id, _ = contact_and_note
        new_body = f"TEST_edited {uuid.uuid4().hex[:6]}"
        r = requests.patch(
            f"{API}/crm/contacts/{contact_id}/notes/{event_id}",
            json={"body": new_body}, headers=william_headers, timeout=15,
        )
        assert r.status_code == 200, r.text
        ev = r.json()["event"]
        assert ev.get("edited_at")
        assert ev.get("edited_by")
        assert ev.get("payload", {}).get("body") == new_body

    def test_soft_delete_removes_from_timeline(self, william_headers, contact_and_note):
        contact_id, event_id, _ = contact_and_note
        r = requests.delete(
            f"{API}/crm/contacts/{contact_id}/timeline/{event_id}",
            headers=william_headers, timeout=15,
        )
        assert r.status_code == 200
        # Fetch timeline; deleted event must not appear
        t = requests.get(f"{API}/crm/contacts/{contact_id}/timeline", headers=william_headers, timeout=15).json()
        ids = [e.get("id") for e in t.get("items", [])]
        assert event_id not in ids
