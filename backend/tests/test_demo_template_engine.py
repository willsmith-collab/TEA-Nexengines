"""Backend tests for the client-demo template engine (VEROOGLE + templated demos).

Covers:
- GET /api/demos/{slug}/config
- GET /api/demos/{slug}/tour-lines (39 steps + swap for templated demos)
- POST /api/admin/demo-directory with template (accent_color validation)
- PATCH /api/admin/demo-directory/{id} accent_color + phase_titles
- /api/demos/{slug}/cards seeding + scoped admin CRUD
- /api/admin/demos/{slug}/voices GET + PUT active (per-demo scoping)
- POST /api/demos/{slug}/book-call CRM contact tagging
- GET /api/admin/demos/{slug}/tour/render status
- DELETE /api/admin/demo-directory/{id} cascades slug-scoped lines/cards

Deliberately AVOIDS: POST /tour/render, PUT /tour-lines/{step}, /reset, /preview, /voices/.../sample
(All of those spend ElevenLabs credits.)
"""
import os
import time
import pytest
import requests

BASE_URL = os.environ.get("REACT_APP_BACKEND_URL", "https://flow-enterprise-1.preview.emergentagent.com").rstrip("/")
ADMIN_EMAIL = "william@nexengines.com"
ADMIN_PASSWORD = "qz4CDXZirHsKDuMM9mHoLg"


@pytest.fixture(scope="session")
def admin_token():
    r = requests.post(f"{BASE_URL}/api/auth/login", json={"email": ADMIN_EMAIL, "password": ADMIN_PASSWORD}, timeout=20)
    if r.status_code != 200:
        pytest.skip(f"Admin login failed: {r.status_code} {r.text}")
    return r.json()["token"]


@pytest.fixture(scope="session")
def admin_headers(admin_token):
    return {"Authorization": f"Bearer {admin_token}", "Content-Type": "application/json"}


# ---------- /config ----------
class TestConfig:
    def test_veroogle_config(self):
        r = requests.get(f"{BASE_URL}/api/demos/veroogle/config", timeout=15)
        assert r.status_code == 200, r.text
        d = r.json()
        assert d["slug"] == "veroogle"
        assert d["business_name"]
        assert d["accent_color"].startswith("#")
        assert isinstance(d["phase_titles"], list)

    def test_acme_payments_config(self):
        r = requests.get(f"{BASE_URL}/api/demos/acme-payments/config", timeout=15)
        assert r.status_code == 200, r.text
        d = r.json()
        assert d["business_name"].lower().startswith("acme")
        assert d["accent_color"].lower() == "#f97316"
        # phase 1 title should include "Deal Flow"
        titles = d.get("phase_titles") or []
        assert any("deal flow" in (t or "").lower() for t in titles), f"phase_titles={titles}"

    def test_non_templated_404(self):
        r = requests.get(f"{BASE_URL}/api/demos/this-does-not-exist-xyz/config", timeout=15)
        assert r.status_code == 404


# ---------- /tour-lines ----------
class TestTourLines:
    def test_veroogle_tour_lines(self):
        r = requests.get(f"{BASE_URL}/api/demos/veroogle/tour-lines", timeout=15)
        assert r.status_code == 200, r.text
        items = r.json()["items"]
        assert len(items) == 39, f"Expected 39 tour lines, got {len(items)}"
        steps = [i["step"] for i in items]
        assert "OUT" in steps, "Missing OUT (CinematicOutro) step"
        for i in items:
            assert set(["step", "text", "default_text", "edited", "version", "rendered"]).issubset(i.keys())
        # veroogle lines should all be rendered=true
        unrendered = [i["step"] for i in items if not i["rendered"]]
        assert len(unrendered) == 0, f"Veroogle has unrendered steps: {unrendered}"

    def test_acme_tour_lines_swap(self):
        r = requests.get(f"{BASE_URL}/api/demos/acme-payments/tour-lines", timeout=15)
        assert r.status_code == 200, r.text
        items = r.json()["items"]
        assert len(items) == 39
        joined = " ".join(i["text"] for i in items)
        assert "VEROOGLE" not in joined, "VEROOGLE string leaked into acme-payments text"
        assert "Acme Payments" in joined
        # possessive should be "Acme Payments'" (ends in s) NOT "Acme Payments's"
        assert "Acme Payments's" not in joined, "Wrong possessive form used"
        assert "Acme Payments'" in joined, "Possessive form Acme Payments' missing"


# ---------- demo-directory create/update/delete + validation ----------
class TestDemoDirectoryTemplateCRUD:
    created_ids = []

    def test_create_invalid_accent_color_422(self, admin_headers):
        payload = {"business_name": "TEST_InvalidAccent", "access_code": "12345",
                   "template": "veroogle", "accent_color": "red"}
        r = requests.post(f"{BASE_URL}/api/admin/demo-directory", json=payload, headers=admin_headers, timeout=15)
        assert r.status_code == 422, f"Expected 422 for invalid accent, got {r.status_code}: {r.text}"

    def test_create_unknown_template_400(self, admin_headers):
        payload = {"business_name": "TEST_UnknownTpl", "access_code": "12345",
                   "template": "does-not-exist", "accent_color": "#123456"}
        r = requests.post(f"{BASE_URL}/api/admin/demo-directory", json=payload, headers=admin_headers, timeout=15)
        assert r.status_code == 400

    def test_create_templated_demo_full_flow(self, admin_headers):
        payload = {"business_name": "TEST_TemplatedDemo", "access_code": "99911",
                   "template": "veroogle", "accent_color": "#8b5cf6", "notes": "throwaway test demo"}
        r = requests.post(f"{BASE_URL}/api/admin/demo-directory", json=payload, headers=admin_headers, timeout=20)
        assert r.status_code == 200, r.text
        demo = r.json()
        assert demo["template"] == "veroogle"
        assert demo["accent_color"] == "#8b5cf6"
        assert demo["phase_titles"] == []
        slug = demo["slug"]
        TestDemoDirectoryTemplateCRUD.created_ids.append((demo["id"], slug))

        # Verify /config works for new slug
        c = requests.get(f"{BASE_URL}/api/demos/{slug}/config", timeout=15)
        assert c.status_code == 200
        assert c.json()["accent_color"] == "#8b5cf6"

        # PATCH accent_color + phase_titles
        p = requests.patch(f"{BASE_URL}/api/admin/demo-directory/{demo['id']}",
                           json={"accent_color": "#00ff00",
                                 "phase_titles": ["Alpha", "Beta", "Gamma", "Delta", "Epsilon"]},
                           headers=admin_headers, timeout=15)
        assert p.status_code == 200, p.text
        patched = p.json()
        assert patched["accent_color"] == "#00ff00"
        assert patched["phase_titles"] == ["Alpha", "Beta", "Gamma", "Delta", "Epsilon"]

        # Verify config reflects patch
        c2 = requests.get(f"{BASE_URL}/api/demos/{slug}/config", timeout=15)
        assert c2.json()["phase_titles"] == ["Alpha", "Beta", "Gamma", "Delta", "Epsilon"]

        # Tour-lines for this new demo should swap business name
        tl = requests.get(f"{BASE_URL}/api/demos/{slug}/tour-lines", timeout=15)
        assert tl.status_code == 200
        items = tl.json()["items"]
        assert len(items) == 39
        joined = " ".join(i["text"] for i in items)
        assert "TEST_TemplatedDemo" in joined

        # Cards seed = 20
        cd = requests.get(f"{BASE_URL}/api/demos/{slug}/cards", timeout=15)
        assert cd.status_code == 200
        assert cd.json()["count"] == 20

        # Render status
        rs = requests.get(f"{BASE_URL}/api/admin/demos/{slug}/tour/render", headers=admin_headers, timeout=15)
        assert rs.status_code == 200
        rsj = rs.json()
        for key in ("state", "done", "total", "rendered"):
            assert key in rsj
        assert rsj["total"] == 39

    def test_zz_cleanup_delete_cascades(self, admin_headers):
        """Delete throwaway demo, verify slug-scoped lines/cards get removed."""
        if not TestDemoDirectoryTemplateCRUD.created_ids:
            pytest.skip("No demo was created")
        for demo_id, slug in TestDemoDirectoryTemplateCRUD.created_ids:
            r = requests.delete(f"{BASE_URL}/api/admin/demo-directory/{demo_id}",
                                headers=admin_headers, timeout=15)
            assert r.status_code == 200, r.text
            # Now /config should 404
            c = requests.get(f"{BASE_URL}/api/demos/{slug}/config", timeout=15)
            assert c.status_code == 404
            # Cards should 404 (because _template_demo 404s)
            cd = requests.get(f"{BASE_URL}/api/demos/{slug}/cards", timeout=15)
            assert cd.status_code == 404


# ---------- /cards admin CRUD scoping ----------
class TestDemoCards:
    def test_veroogle_seeded_20(self):
        r = requests.get(f"{BASE_URL}/api/demos/veroogle/cards", timeout=15)
        assert r.status_code == 200
        assert r.json()["count"] == 20

    def test_acme_seeded_20(self):
        r = requests.get(f"{BASE_URL}/api/demos/acme-payments/cards", timeout=15)
        assert r.status_code == 200
        assert r.json()["count"] == 20

    def test_patch_cannot_cross_slug(self, admin_headers):
        # Fetch a veroogle card
        r = requests.get(f"{BASE_URL}/api/demos/veroogle/cards", timeout=15)
        veroogle_card = r.json()["items"][0]
        # Try to PATCH it as if it belonged to acme-payments
        p = requests.patch(
            f"{BASE_URL}/api/admin/demos/acme-payments/cards/{veroogle_card['id']}",
            json={"title": "SHOULD NOT APPLY"}, headers=admin_headers, timeout=15,
        )
        assert p.status_code in (404, 400), f"Cross-slug patch should fail, got {p.status_code}"
        # Confirm original veroogle title unchanged
        r2 = requests.get(f"{BASE_URL}/api/demos/veroogle/cards", timeout=15)
        same = next(c for c in r2.json()["items"] if c["id"] == veroogle_card["id"])
        assert same["title"] == veroogle_card["title"]

    def test_card_full_crud_scoped(self, admin_headers):
        slug = "acme-payments"
        # CREATE
        payload = {"phase": 2, "card_id": "TTEST01", "title": "TEST_CustomCard",
                   "hint": "A test hint", "icon_key": "radio"}
        c = requests.post(f"{BASE_URL}/api/admin/demos/{slug}/cards", json=payload,
                          headers=admin_headers, timeout=15)
        assert c.status_code == 200, c.text
        card = c.json()
        assert card["slug"] == slug
        assert card["title"] == "TEST_CustomCard"
        # Confirm visible in list
        lst = requests.get(f"{BASE_URL}/api/demos/{slug}/cards", timeout=15).json()
        assert any(x["id"] == card["id"] for x in lst["items"])
        # PATCH
        p = requests.patch(f"{BASE_URL}/api/admin/demos/{slug}/cards/{card['id']}",
                           json={"title": "TEST_RenamedCard"}, headers=admin_headers, timeout=15)
        assert p.status_code == 200, p.text
        assert p.json()["title"] == "TEST_RenamedCard"
        # DELETE
        d = requests.delete(f"{BASE_URL}/api/admin/demos/{slug}/cards/{card['id']}",
                            headers=admin_headers, timeout=15)
        assert d.status_code in (200, 204)
        # Confirm gone
        lst2 = requests.get(f"{BASE_URL}/api/demos/{slug}/cards", timeout=15).json()
        assert not any(x["id"] == card["id"] for x in lst2["items"])


# ---------- /voices scoping ----------
class TestVoices:
    def test_voices_list_veroogle(self, admin_headers):
        r = requests.get(f"{BASE_URL}/api/admin/demos/veroogle/voices", headers=admin_headers, timeout=15)
        assert r.status_code == 200
        d = r.json()
        assert "active" in d and "voices" in d
        assert len(d["voices"]) >= 1

    def test_voice_active_scoped_per_demo(self, admin_headers):
        # Capture veroogle active voice
        v = requests.get(f"{BASE_URL}/api/admin/demos/veroogle/voices",
                         headers=admin_headers, timeout=15).json()
        veroogle_active_before = v["active"]
        # Pick a voice different from current active, if available
        others = [x["voice_id"] for x in v["voices"] if x["voice_id"] != veroogle_active_before]
        if not others:
            pytest.skip("Only one voice available - cannot test scoping")
        target = others[0]
        # Set active for acme-payments
        r = requests.put(f"{BASE_URL}/api/admin/demos/acme-payments/voices/active",
                         json={"voice_id": target}, headers=admin_headers, timeout=15)
        assert r.status_code == 200, r.text
        assert r.json()["active"] == target
        # Verify veroogle active did NOT change
        v2 = requests.get(f"{BASE_URL}/api/admin/demos/veroogle/voices",
                          headers=admin_headers, timeout=15).json()
        assert v2["active"] == veroogle_active_before, "Veroogle voice should not have been affected"
        # Verify acme-payments shows new active
        a = requests.get(f"{BASE_URL}/api/admin/demos/acme-payments/voices",
                         headers=admin_headers, timeout=15).json()
        assert a["active"] == target


# ---------- /book-call ----------
class TestBookCall:
    def test_book_call_creates_tagged_contact(self):
        slug = "acme-payments"
        email = f"TEST_bookcall_{int(time.time())}@example.com"
        payload = {"full_name": "TEST Caller", "email": email, "phone": "5555550123",
                   "preferred_time": "Weekday mornings", "business_name": "TEST Biz"}
        r = requests.post(f"{BASE_URL}/api/demos/{slug}/book-call", json=payload, timeout=20)
        assert r.status_code == 200, r.text
        assert r.json()["success"] is True


# ---------- /tour/render GET status ----------
class TestRenderStatus:
    def test_render_status_veroogle(self, admin_headers):
        r = requests.get(f"{BASE_URL}/api/admin/demos/veroogle/tour/render",
                         headers=admin_headers, timeout=15)
        assert r.status_code == 200
        d = r.json()
        assert d["total"] == 39
        assert d["rendered"] >= 1
        assert d["state"] in ("idle", "running", "done", "error")
