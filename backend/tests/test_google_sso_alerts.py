"""Iteration 17 — Google SSO exchange endpoint contract + dual-admin alert emails + auth regression."""
import os
import uuid

import pytest
import requests
from dotenv import dotenv_values

frontend_env = dotenv_values("/app/frontend/.env")
base_url = os.environ.get("REACT_APP_BACKEND_URL") or frontend_env.get("REACT_APP_BACKEND_URL")
if not base_url:
    raise RuntimeError("REACT_APP_BACKEND_URL missing")
BASE_URL = base_url.rstrip("/")
API = f"{BASE_URL}/api"

OWNER = {"email": "william@nexengines.com", "password": "qz4CDXZirHsKDuMM9mHoLg"}
YAHOO = {"email": "RFH75@yahoo.com", "password": "Nexengines2024!"}
WORKSPACE = {"email": "r.hatch@nexengines.com", "password": "Nexengines2024!"}


@pytest.fixture(scope="module")
def client():
    s = requests.Session()
    s.headers.update({"Content-Type": "application/json"})
    return s


def login(client, creds):
    return client.post(f"{API}/auth/login", json=creds, timeout=30)


@pytest.fixture(scope="module")
def owner_token(client):
    r = login(client, OWNER)
    if r.status_code != 200:
        pytest.fail(f"Owner login failed {r.status_code}: {r.text[:300]}")
    return r.json()["token"]


# ---------- Module: Google SSO exchange endpoint ----------
class TestGoogleExchange:
    def test_missing_session_header_400(self, client):
        r = client.post(f"{API}/auth/google/exchange", timeout=30)
        assert r.status_code == 400, r.text[:300]
        assert "session" in r.json().get("detail", "").lower()

    def test_empty_session_header_400(self, client):
        r = client.post(f"{API}/auth/google/exchange", headers={"X-Session-ID": ""}, timeout=30)
        assert r.status_code == 400, r.text[:300]

    def test_invalid_session_header_401(self, client):
        r = client.post(
            f"{API}/auth/google/exchange",
            headers={"X-Session-ID": f"fake-{uuid.uuid4()}"},
            timeout=40,
        )
        assert r.status_code == 401, f"expected 401, got {r.status_code}: {r.text[:300]}"
        assert "detail" in r.json()

    def test_missing_vs_invalid_differ_and_no_500(self, client):
        missing = client.post(f"{API}/auth/google/exchange", timeout=30)
        invalid = client.post(
            f"{API}/auth/google/exchange", headers={"X-Session-ID": "totally-bogus"}, timeout=40
        )
        assert missing.status_code == 400
        assert invalid.status_code == 401
        assert missing.status_code != invalid.status_code
        for r in (missing, invalid):
            assert r.status_code < 500

    def test_server_alive_after_bad_exchanges(self, client):
        r = client.get(f"{API}/", timeout=30)
        assert r.status_code == 200
        assert r.json().get("service") == "NEX"


# ---------- Module: Password / PIN login regression ----------
class TestPasswordLogin:
    @pytest.mark.parametrize("creds,expected_email", [
        (OWNER, "william@nexengines.com"),
        (YAHOO, "rfh75@yahoo.com"),
        (WORKSPACE, "r.hatch@nexengines.com"),
    ])
    def test_login_returns_jwt_and_user(self, client, creds, expected_email):
        r = login(client, creds)
        assert r.status_code == 200, f"{creds['email']} -> {r.status_code} {r.text[:300]}"
        data = r.json()
        assert isinstance(data.get("token"), str) and len(data["token"]) > 20
        assert data["token"].count(".") == 2  # JWT
        u = data["user"]
        assert u["email"] == expected_email
        assert u.get("role") == "admin"
        assert "has_pin" in u
        assert "_id" not in u and "password_hash" not in u

        # token works on /auth/me
        me = client.get(f"{API}/auth/me", headers={"Authorization": f"Bearer {data['token']}"}, timeout=30)
        assert me.status_code == 200, me.text[:300]
        assert me.json()["email"] == expected_email

    def test_wrong_password_401(self, client):
        r = client.post(f"{API}/auth/login",
                        json={"email": WORKSPACE["email"], "password": "definitely-wrong-x"}, timeout=30)
        assert r.status_code in (401, 429), r.text[:300]

    def test_me_requires_token(self, client):
        r = client.get(f"{API}/auth/me", timeout=30)
        assert r.status_code in (401, 403)


class TestPinLogin:
    def test_pin_set_login_and_remove(self, client, owner_token):
        h = {"Authorization": f"Bearer {owner_token}"}
        status = client.get(f"{API}/auth/pin/status", headers=h, timeout=30)
        assert status.status_code == 200
        had_pin = status.json().get("has_pin")

        set_r = client.post(f"{API}/auth/pin/set", json={"pin": "246813"}, headers=h, timeout=30)
        assert set_r.status_code == 200, set_r.text[:300]
        assert set_r.json().get("has_pin") is True

        pin_r = client.post(f"{API}/auth/pin/login",
                            json={"email": OWNER["email"], "pin": "246813"}, timeout=30)
        assert pin_r.status_code == 200, pin_r.text[:300]
        assert pin_r.json()["user"]["email"] == "william@nexengines.com"
        assert isinstance(pin_r.json().get("token"), str)

        bad = client.post(f"{API}/auth/pin/login",
                          json={"email": OWNER["email"], "pin": "000001"}, timeout=30)
        assert bad.status_code in (401, 429)

        if not had_pin:
            rm = client.delete(f"{API}/auth/pin", headers=h, timeout=30)
            assert rm.status_code == 200
            assert rm.json().get("has_pin") is False


# ---------- Module: friction-audit lead + dual-admin alert ----------
@pytest.fixture(scope="module")
def created_brief_ids():
    return []


@pytest.fixture(scope="module", autouse=True)
def cleanup_briefs(client, created_brief_ids, request):
    yield
    r = login(client, OWNER)
    if r.status_code != 200:
        return
    h = {"Authorization": f"Bearer {r.json()['token']}"}
    for bid in created_brief_ids:
        client.delete(f"{API}/admin/briefs/{bid}", headers=h, timeout=30)


def audit_payload(name):
    return {
        "business_name": name,
        "full_name": "TEST QA Person",
        "email": "qa.iter17@example.com",
        "phone": "555-0100",
        "industry": "Logistics",
        "team_size": "6-10",
        "bottleneck": "Manual dispatch spreadsheets cause missed deliveries every single week here.",
        "secondary_bottleneck": "No inventory visibility",
        "data_leakage": "Yes — between dispatch and invoicing",
        "revenue_impact": "$10k+/mo",
        "timeline": "ASAP",
        "current_tools": "Excel",
        "success_90_days": "Automated dispatch",
        "key_kpis": ["On-time delivery"],
        "tech_frustrations": "Too many spreadsheets",
        "budget_tier": "$10k-$25k",
    }


class TestFrictionAuditAlert:
    def test_submit_creates_lead_and_sends_alert(self, client, created_brief_ids, owner_token):
        payload = audit_payload("TEST_QA17_DualAlert")
        r = client.post(f"{API}/friction-audit", json=payload, timeout=90)
        assert r.status_code == 200, r.text[:500]
        data = r.json()
        assert data.get("success") is True
        assert isinstance(data.get("friction_score"), int) and 0 < data["friction_score"] <= 98
        assert data.get("engine_recommendation")
        assert "email_sent" in data
        bid = data.get("id") or data.get("brief_id")
        if bid:
            created_brief_ids.append(bid)

        # persistence check via admin list
        h = {"Authorization": f"Bearer {owner_token}"}
        lst = client.get(f"{API}/admin/briefs", headers=h, timeout=30)
        assert lst.status_code == 200
        briefs = lst.json()
        rows = briefs if isinstance(briefs, list) else briefs.get("items", [])
        assert rows, "GET /api/admin/briefs returned no items"
        match = [b for b in rows if b.get("business_name") == "TEST_QA17_DualAlert"]
        assert match, "submitted brief not returned by GET /api/admin/briefs"
        assert all("_id" not in b for b in rows)
        for m in match:
            if m.get("id") and m["id"] not in created_brief_ids:
                created_brief_ids.append(m["id"])

    def test_invalid_email_rejected(self, client):
        p = audit_payload("TEST_QA17_BadEmail")
        p["email"] = "not-an-email"
        r = client.post(f"{API}/friction-audit", json=p, timeout=60)
        assert r.status_code == 422, r.text[:300]


# ---------- Module: Admin brief CRUD regression ----------
class TestAdminBriefRegression:
    def test_crud_cycle(self, client, owner_token):
        h = {"Authorization": f"Bearer {owner_token}"}
        created = client.post(f"{API}/friction-audit", json=audit_payload("TEST_QA17_CRUD"), timeout=90)
        assert created.status_code == 200, created.text[:300]
        bid = created.json().get("id")
        assert bid

        det = client.get(f"{API}/admin/briefs/{bid}", headers=h, timeout=30)
        assert det.status_code == 200
        assert det.json()["business_name"] == "TEST_QA17_CRUD"
        assert "_id" not in det.json()

        patch = client.patch(f"{API}/admin/briefs/{bid}",
                             json={"status": "reviewed", "notes": "QA17 note"}, headers=h, timeout=30)
        assert patch.status_code == 200, patch.text[:300]
        after = client.get(f"{API}/admin/briefs/{bid}", headers=h, timeout=30).json()
        assert after["status"] == "reviewed"
        assert after["notes"] == "QA17 note"

        arch = client.post(f"{API}/admin/briefs/{bid}/archive", headers=h, timeout=30)
        assert arch.status_code == 200 and arch.json().get("archived") is True
        unarch = client.post(f"{API}/admin/briefs/{bid}/unarchive", headers=h, timeout=30)
        assert unarch.status_code == 200 and unarch.json().get("archived") is False

        d = client.delete(f"{API}/admin/briefs/{bid}", headers=h, timeout=30)
        assert d.status_code == 200 and d.json().get("success") is True
        assert client.get(f"{API}/admin/briefs/{bid}", headers=h, timeout=30).status_code == 404

    def test_bulk_delete(self, client, owner_token):
        h = {"Authorization": f"Bearer {owner_token}"}
        ids = []
        for i in range(2):
            r = client.post(f"{API}/friction-audit", json=audit_payload(f"TEST_QA17_BULK{i}"), timeout=90)
            assert r.status_code == 200
            ids.append(r.json()["id"])
        bulk = client.post(f"{API}/admin/briefs/bulk-delete", json={"ids": ids}, headers=h, timeout=30)
        assert bulk.status_code == 200, bulk.text[:300]
        assert bulk.json().get("deleted") == 2
        for bid in ids:
            assert client.get(f"{API}/admin/briefs/{bid}", headers=h, timeout=30).status_code == 404

    def test_admin_routes_require_auth(self, client):
        r = client.get(f"{API}/admin/briefs", timeout=30)
        assert r.status_code in (401, 403)
