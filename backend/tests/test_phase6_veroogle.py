"""Phase 6 regression tests for VEROOGLE / template engine."""
import os
import pytest
import requests

BASE = os.environ.get("REACT_APP_BACKEND_URL", "").rstrip("/")
ADMIN_EMAIL = "william@nexengines.com"
ADMIN_PASS = "qz4CDXZirHsKDuMM9mHoLg"

PHASE6_IDS = {"T7100cr", "T7200cr", "T7300cr", "T7400cr"}
NEW_STEPS = {"10", "V1", "V2", "V3", "V4", "S8"}


@pytest.fixture(scope="module")
def admin_headers():
    r = requests.post(f"{BASE}/api/auth/login",
                      json={"email": ADMIN_EMAIL, "password": ADMIN_PASS}, timeout=15)
    assert r.status_code == 200, r.text
    return {"Authorization": f"Bearer {r.json()['token']}"}


def _items(resp_json):
    if isinstance(resp_json, list):
        return resp_json
    return resp_json.get("items") or resp_json.get("cards") or []


# ---- Tour lines ----
def test_veroogle_tour_lines_has_45_items_with_phase6_steps():
    r = requests.get(f"{BASE}/api/demos/veroogle/tour-lines", timeout=15)
    assert r.status_code == 200
    data = _items(r.json())
    assert len(data) == 45, f"expected 45 got {len(data)}"
    steps = {d["step"] for d in data}
    missing = NEW_STEPS - steps
    assert not missing, f"missing phase6 steps: {missing}"
    for d in data:
        if d["step"] in NEW_STEPS:
            assert d.get("rendered") is True, f"step {d['step']} rendered={d.get('rendered')}"


def test_acme_tour_lines_has_45_items_rebranded():
    r = requests.get(f"{BASE}/api/demos/acme-payments/tour-lines", timeout=15)
    assert r.status_code == 200
    data = _items(r.json())
    assert len(data) == 45
    by_step = {d["step"]: d for d in data}
    assert "VEROOGLE" not in by_step["10"]["text"]
    assert "Acme Payments" in by_step["10"]["text"]
    assert "Acme Payments's" not in by_step["10"]["text"]


# ---- Cards include phase 6 ----
@pytest.mark.parametrize("slug", ["veroogle", "acme-payments"])
def test_cards_include_four_phase6_cards(slug):
    r = requests.get(f"{BASE}/api/demos/{slug}/cards", timeout=15)
    assert r.status_code == 200, r.text
    cards = _items(r.json())
    p6_ids = {c.get("card_id") for c in cards if c.get("phase") == 6}
    assert PHASE6_IDS.issubset(p6_ids), f"missing phase6 card ids: {PHASE6_IDS - p6_ids}"


# ---- Admin POST card: phase 6 accepted, phase 7 rejected ----
def test_admin_post_card_phase6_ok_phase7_rejected(admin_headers):
    # phase 7 rejected
    r7 = requests.post(f"{BASE}/api/admin/demos/veroogle/cards",
                       json={"phase": 7, "card_id": "TEST_P7cr", "title": "x"},
                       headers=admin_headers, timeout=15)
    assert r7.status_code in (400, 422), f"phase 7 should be rejected: {r7.status_code} {r7.text}"

    # phase 6 accepted
    r6 = requests.post(f"{BASE}/api/admin/demos/veroogle/cards",
                       json={"phase": 6, "card_id": "TEST_P6cr", "title": "TEST p6"},
                       headers=admin_headers, timeout=15)
    assert r6.status_code in (200, 201), r6.text
    created = r6.json()
    uuid_id = created["id"]
    assert created["phase"] == 6
    assert created["card_id"] == "TEST_P6cr"

    # verify in GET
    g = requests.get(f"{BASE}/api/demos/veroogle/cards", timeout=15)
    cards = _items(g.json())
    assert any(c.get("card_id") == "TEST_P6cr" for c in cards)

    # cleanup via uuid id (delete endpoint matches {"id": ...})
    d = requests.delete(f"{BASE}/api/admin/demos/veroogle/cards/{uuid_id}",
                        headers=admin_headers, timeout=15)
    assert d.status_code in (200, 204)


# ---- Admin PATCH demo-directory: 6 phase_titles OK, 7 rejected ----
def test_patch_demo_directory_phase_titles_6_ok_7_rejected(admin_headers):
    r = requests.get(f"{BASE}/api/admin/demo-directory", headers=admin_headers, timeout=15)
    assert r.status_code == 200
    rows = _items(r.json())
    acme = next((x for x in rows if x.get("slug") == "acme-payments"), None)
    assert acme, "acme-payments not seeded"
    acme_id = acme.get("id") or acme.get("_id")
    original = acme.get("phase_titles") or []

    six = [f"TEST{i}" for i in range(1, 7)]
    r6 = requests.patch(f"{BASE}/api/admin/demo-directory/{acme_id}",
                        json={"phase_titles": six}, headers=admin_headers, timeout=15)
    assert r6.status_code == 200, r6.text

    seven = [f"TEST{i}" for i in range(1, 8)]
    r7 = requests.patch(f"{BASE}/api/admin/demo-directory/{acme_id}",
                        json={"phase_titles": seven}, headers=admin_headers, timeout=15)
    assert r7.status_code in (400, 422), f"7 titles should reject: {r7.status_code}"

    # Restore
    requests.patch(f"{BASE}/api/admin/demo-directory/{acme_id}",
                   json={"phase_titles": original}, headers=admin_headers, timeout=15)


def test_demo_config_has_phase_titles_field():
    r = requests.get(f"{BASE}/api/demos/veroogle/config", timeout=15)
    assert r.status_code == 200
    assert "phase_titles" in r.json()
