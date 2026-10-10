"""Backend regression tests for VEROOGLE Nexengines savings tile.

Covers:
- Public GET /api/demos/{slug}/nex-savings (veroogle linked, computed, 404 unknown)
- Admin PATCH /api/admin/demo-directory/{id} for savings_override set + clear
- Admin PATCH to link/unlink brief_id (restoring state at the end)
"""
import os
import pytest
import requests

BASE_URL = os.environ.get("REACT_APP_BACKEND_URL", "").rstrip("/")
API = f"{BASE_URL}/api"

ADMIN_EMAIL = "william@nexengines.com"
ADMIN_PASSWORD = "qz4CDXZirHsKDuMM9mHoLg"


# ----------------- fixtures -----------------

@pytest.fixture(scope="module")
def admin_token():
    r = requests.post(f"{API}/auth/login", json={"email": ADMIN_EMAIL, "password": ADMIN_PASSWORD})
    assert r.status_code == 200, f"login failed: {r.status_code} {r.text}"
    return r.json()["token"]


@pytest.fixture(scope="module")
def admin_headers(admin_token):
    return {"Authorization": f"Bearer {admin_token}"}


@pytest.fixture(scope="module")
def veroogle_demo(admin_headers):
    r = requests.get(f"{API}/admin/demo-directory", headers=admin_headers)
    assert r.status_code == 200
    data = r.json()
    demos = data.get("items", data) if isinstance(data, dict) else data
    v = next((d for d in demos if d.get("slug") == "veroogle"), None)
    assert v is not None, "veroogle demo must exist"
    return v


@pytest.fixture(scope="module")
def nex_internal_demo(admin_headers):
    r = requests.get(f"{API}/admin/demo-directory", headers=admin_headers)
    assert r.status_code == 200
    data = r.json()
    demos = data.get("items", data) if isinstance(data, dict) else data
    v = next((d for d in demos if d.get("slug") == "nexengines-internal"), None)
    return v  # may be None; tests will skip


# ----------------- public endpoint -----------------

class TestPublicNexSavings:
    def test_veroogle_public_linked_computed(self):
        r = requests.get(f"{API}/demos/veroogle/nex-savings")
        assert r.status_code == 200, r.text
        d = r.json()
        assert d["linked"] is True
        assert d["annual"] == 98240, f"expected 98240 got {d['annual']}"
        assert d["labor_rate"] == 35
        b = d["breakdown"]
        assert b["labor_annual"] == 94640
        assert b["tools_annual"] == 3600
        assert len(b["tools_replaced"]) == 6
        assert b["hours_per_year"] == 2704
        assert b["computed_annual"] == 98240

    def test_unknown_slug_404(self):
        r = requests.get(f"{API}/demos/does-not-exist-xyz/nex-savings")
        assert r.status_code == 404

    def test_public_no_auth_required(self):
        s = requests.Session()
        r = s.get(f"{API}/demos/veroogle/nex-savings")
        assert r.status_code == 200
        assert "annual" in r.json()


# ----------------- admin override set / clear -----------------

class TestVerooglOverride:
    def test_set_override_150000_then_clear(self, admin_headers, veroogle_demo):
        demo_id = veroogle_demo["id"]
        original_brief_id = veroogle_demo.get("brief_id")
        # SET override
        r = requests.patch(
            f"{API}/admin/demo-directory/{demo_id}",
            headers=admin_headers,
            json={"brief_id": original_brief_id or "", "savings_override": 150000},
        )
        assert r.status_code == 200, r.text
        # Verify public endpoint reflects override
        pub = requests.get(f"{API}/demos/veroogle/nex-savings").json()
        assert pub["override"] == 150000
        assert pub["annual"] == 150000
        # CLEAR override (send 0 -> code treats as None via `demo.get('savings_override') or None`)
        r2 = requests.patch(
            f"{API}/admin/demo-directory/{demo_id}",
            headers=admin_headers,
            json={"brief_id": original_brief_id or "", "savings_override": 0},
        )
        assert r2.status_code == 200, r2.text
        pub2 = requests.get(f"{API}/demos/veroogle/nex-savings").json()
        assert pub2.get("override") in (None, 0, "")
        assert pub2["annual"] == 98240, f"after clear expected 98240 got {pub2['annual']}"
        # Verify brief still linked to the sample audit
        assert pub2["linked"] is True


# ----------------- nex-internal link / unlink -----------------

class TestInternalLinkUnlink:
    def test_link_then_unlink_nex_internal(self, admin_headers, nex_internal_demo):
        if not nex_internal_demo:
            pytest.skip("nexengines-internal demo not seeded")
        demo_id = nex_internal_demo["id"]
        original_brief_id = nex_internal_demo.get("brief_id") or ""
        # Pick any available audit (prefer VEROOGLE sample)
        briefs_r = requests.get(f"{API}/admin/briefs", headers=admin_headers)
        assert briefs_r.status_code == 200
        briefs = briefs_r.json().get("items", [])
        if not briefs:
            pytest.skip("no friction audits available to link")
        pick = briefs[0]["id"]
        # LINK
        r = requests.patch(
            f"{API}/admin/demo-directory/{demo_id}",
            headers=admin_headers,
            json={"brief_id": pick, "savings_override": 0},
        )
        assert r.status_code == 200, r.text
        pub = requests.get(f"{API}/demos/nexengines-internal/nex-savings").json()
        assert pub["linked"] is True
        assert pub["annual"] > 0
        # UNLINK (restore)
        r2 = requests.patch(
            f"{API}/admin/demo-directory/{demo_id}",
            headers=admin_headers,
            json={"brief_id": original_brief_id, "savings_override": 0},
        )
        assert r2.status_code == 200, r2.text
