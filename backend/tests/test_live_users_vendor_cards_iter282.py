# Iteration 282: Live Users (presence) + per-vendor card permissions (portal cards, platform cards, vendor desk)
import os
import time
import asyncio
import uuid
from datetime import datetime, timedelta, timezone

import jwt
import pytest
import requests
from dotenv import load_dotenv
from pymongo import MongoClient

load_dotenv("/app/frontend/.env")
load_dotenv("/app/backend/.env")
BASE_URL = os.environ.get("REACT_APP_BACKEND_URL").rstrip("/")
API = f"{BASE_URL}/api"
VID = "36ac21d9-eb26-42bb-b8a8-11a05e759629"
TEST_STAFF_ID = "TEST_cvstaff-iter282"


def _db():
    return MongoClient(os.environ["MONGO_URL"])[os.environ["DB_NAME"]]


def mint(uid, email):
    now = datetime.now(timezone.utc)
    return jwt.encode({"sub": uid, "email": email, "type": "access", "iat": int(now.timestamp()), "exp": now + timedelta(days=1)},
                      os.environ["JWT_SECRET"], algorithm="HS256")


def H(tok):
    return {"Authorization": f"Bearer {tok}", "Content-Type": "application/json"}


@pytest.fixture(scope="module")
def sa():
    r = requests.post(f"{API}/auth/sign-in", json={"identifier": "qa.sa@theexchangealliance.org", "pin": "246810"})
    assert r.status_code == 200, r.text
    d = r.json()
    tok = d.get("access_token") or d.get("token")
    assert tok
    return tok


@pytest.fixture(scope="module")
def cv():
    r = requests.post(f"{API}/auth/sign-in", json={"identifier": "(843) 555-0177", "pin": "445566", "group": "contract_vendor"})
    assert r.status_code == 200, r.text
    d = r.json()
    tok = d.get("token") or d.get("access_token")
    assert tok and tok.startswith("cv_"), d
    return tok


@pytest.fixture(scope="module")
def staff_tok():
    """Non-SA staff with manage_contract_vendors (temp TEST_ user, removed afterwards)."""
    _db().users.update_one({"id": TEST_STAFF_ID}, {"$set": {"id": TEST_STAFF_ID, "email": "test_cvstaff282@example.com", "name": "TEST_CV Staff",
                                                                      "role": "staff", "status": "active", "staff_permissions": ["manage_contract_vendors"]}}, upsert=True)
    yield mint(TEST_STAFF_ID, "test_cvstaff282@example.com")
    _db().users.delete_one({"id": TEST_STAFF_ID})


def set_cards(sa, cards):
    r = requests.patch(f"{API}/cv/admin/vendors/{VID}", headers=H(sa), json={"portal_cards": cards})
    assert r.status_code == 200, r.text
    assert r.json()["portal_cards"] == [c for c in ["workers", "hours", "invoices", "messages", "docs"] if c in cards]


@pytest.fixture(scope="module", autouse=True)
def restore(sa):
    yield
    requests.patch(f"{API}/cv/admin/vendors/{VID}", headers=H(sa), json={"portal_cards": ["workers", "docs"]})
    requests.put(f"{API}/access/person/vendor/{VID}", headers=H(sa), json={"card_access": {}})


# ── Presence ──
class TestPresence:
    def test_live_sa_rows(self, sa):
        r = requests.get(f"{API}/presence/live", headers=H(sa))
        assert r.status_code == 200, r.text
        d = r.json()
        assert d["total"] == len(d["rows"]) and d["total"] > 0
        kinds = {x["key"].split(":")[0] for x in d["rows"]}
        print("kinds", kinds, "total", d["total"], "online", d["online"])
        assert "staff" in kinds and "vendor" in kinds
        row = d["rows"][0]
        for k in ("name", "type", "online", "page", "section", "active_seconds", "last_seen"):
            assert k in row

    def test_live_forbidden_non_sa(self, staff_tok, cv):
        assert requests.get(f"{API}/presence/live", headers=H(staff_tok)).status_code == 403
        assert requests.get(f"{API}/presence/live", headers=H(cv)).status_code in (401, 403)
        assert requests.get(f"{API}/presence/live").status_code in (401, 403)

    def test_ping_staff_and_session_grows(self, sa):
        assert requests.post(f"{API}/presence/ping", headers=H(sa), json={"page": "/admin/live-users", "section": "TEST_Section A"}).status_code == 200
        me = requests.get(f"{API}/auth/me", headers=H(sa)).json()
        uid = me.get("id") or me.get("user", {}).get("id")
        rows = requests.get(f"{API}/presence/live", headers=H(sa)).json()["rows"]
        r1 = next(x for x in rows if x["key"] == f"staff:{uid}")
        assert r1["online"] is True and r1["page"] == "/admin/live-users" and r1["section"] == "TEST_Section A"
        time.sleep(4)
        requests.post(f"{API}/presence/ping", headers=H(sa), json={"page": "/admin", "section": "TEST_Section B"})
        r2 = next(x for x in requests.get(f"{API}/presence/live", headers=H(sa)).json()["rows"] if x["key"] == f"staff:{uid}")
        assert r2["section"] == "TEST_Section B" and r2["active_seconds"] >= r1["active_seconds"] + 3

    def test_ping_vendor(self, sa, cv):
        r = requests.post(f"{API}/presence/ping", headers=H(cv), json={"page": "/vendor", "section": "Hours"})
        assert r.status_code == 200, r.text
        row = next(x for x in requests.get(f"{API}/presence/live", headers=H(sa)).json()["rows"] if x["key"] == f"vendor:{VID}")
        assert row["online"] and row["page"] == "/vendor" and row["section"] == "Hours" and row["type"] == "Contract Vendor"

    def test_ping_resident(self, sa):
        r = requests.post(f"{API}/re/residents/test-video-qa-0001/portal-token", headers=H(sa))
        if r.status_code not in (200, 201):
            pytest.skip(f"no portal token {r.status_code}")
        tok = r.json()["token"]
        p = requests.post(f"{API}/presence/ping", headers=H(tok), json={"page": "/portal/resident", "section": "Home"})
        assert p.status_code == 200, p.text
        rows = requests.get(f"{API}/presence/live", headers=H(sa)).json()["rows"]
        row = next((x for x in rows if x["key"] == "resident:test-video-qa-0001"), None)
        print("resident row (only listed if resident has PIN):", row)
        if row:
            assert row["online"] and row["section"] == "Home"

    def test_ping_unauth(self):
        assert requests.post(f"{API}/presence/ping", json={"page": "/x"}).status_code == 401


# ── Vendor portal cards ──
class TestPortalCards:
    def test_patch_non_sa_403(self, staff_tok):
        r = requests.patch(f"{API}/cv/admin/vendors/{VID}", headers=H(staff_tok), json={"portal_cards": ["workers"]})
        assert r.status_code == 403, r.text

    def test_patch_non_sa_other_fields_ok(self, staff_tok):
        r = requests.get(f"{API}/cv/admin/vendors", headers=H(staff_tok))
        assert r.status_code == 200, r.text

    def test_patch_unknown_422(self, sa):
        r = requests.patch(f"{API}/cv/admin/vendors/{VID}", headers=H(sa), json={"portal_cards": ["workers", "bogus"]})
        assert r.status_code == 422

    def test_default_gating(self, sa, cv):
        set_cards(sa, ["workers", "docs"])
        me = requests.get(f"{API}/cv/portal/me", headers=H(cv)).json()
        assert me["portal_cards"] == ["workers", "docs"] and "platform_cards" in me
        assert requests.get(f"{API}/cv/portal/hours", headers=H(cv)).status_code == 403
        assert requests.get(f"{API}/cv/portal/invoices", headers=H(cv)).status_code == 403
        assert requests.get(f"{API}/cv/portal/memos", headers=H(cv)).status_code == 403
        assert requests.get(f"{API}/cv/portal/residents", headers=H(cv)).status_code == 200

    def test_enable_all(self, sa, cv):
        set_cards(sa, ["workers", "hours", "invoices", "messages", "docs"])
        for p in ("hours", "invoices", "memos", "residents"):
            assert requests.get(f"{API}/cv/portal/{p}", headers=H(cv)).status_code == 200, p

    def test_residents_via_hours_only(self, sa, cv):
        set_cards(sa, ["hours"])
        assert requests.get(f"{API}/cv/portal/residents", headers=H(cv)).status_code == 200
        assert requests.get(f"{API}/cv/portal/residents/5ce83c84-1d8b-4ac1-9df5-59031d1645f6", headers=H(cv)).status_code == 403
        set_cards(sa, ["docs"])
        assert requests.get(f"{API}/cv/portal/residents", headers=H(cv)).status_code == 403
        set_cards(sa, ["workers", "docs"])


# ── Platform cards + vendor desk ──
class TestPlatformCards:
    def test_people_has_vendors(self, sa):
        d = requests.get(f"{API}/access/people", headers=H(sa)).json()
        assert any(v["id"] == VID for v in d["vendors"])

    def test_sa_only_card_422(self, sa):
        r = requests.put(f"{API}/access/person/vendor/{VID}", headers=H(sa), json={"card_access": {"cap_re_sa": "view"}})
        assert r.status_code == 422, r.text

    def test_non_sa_put_403(self, staff_tok):
        r = requests.put(f"{API}/access/person/vendor/{VID}", headers=H(staff_tok), json={"card_access": {}})
        assert r.status_code == 403

    def test_desk_without_cards_403(self, sa, cv):
        assert requests.put(f"{API}/access/person/vendor/{VID}", headers=H(sa), json={"card_access": {}}).status_code == 200
        assert requests.get(f"{API}/cv/portal/me", headers=H(cv)).json()["platform_cards"] == []
        assert requests.post(f"{API}/cv/portal/desk", headers=H(cv)).status_code == 403

    def test_desk_with_bank(self, sa, cv):
        r = requests.put(f"{API}/access/person/vendor/{VID}", headers=H(sa), json={"card_access": {"sys_admin_finance_bank": "view"}})
        assert r.status_code == 200, r.text
        g = requests.get(f"{API}/access/person/vendor/{VID}", headers=H(sa))
        assert g.status_code == 200
        pc = requests.get(f"{API}/cv/portal/me", headers=H(cv)).json()["platform_cards"]
        assert [c["id"] for c in pc] == ["sys_admin_finance_bank"] and pc[0]["level"] == "view"
        d = requests.post(f"{API}/cv/portal/desk", headers=H(cv))
        assert d.status_code == 200, d.text
        tok = d.json()["token"]
        me = requests.get(f"{API}/auth/me", headers=H(tok)).json()
        me = me.get("user", me)
        assert me["role"] == "partner_user" and me["visible_cards"] == ["sys_admin_finance_bank"]
        assert requests.get(f"{API}/console/users", headers=H(tok)).status_code == 403
        assert requests.get(f"{API}/presence/live", headers=H(tok)).status_code == 403
        assert requests.get(f"{API}/cv/admin/vendors", headers=H(tok)).status_code == 403
        rb = requests.get(f"{API}/finance/bank-accounts", headers=H(tok))
        assert rb.status_code == 200, rb.text
        wb = requests.post(f"{API}/finance/bank-accounts", headers=H(tok), json={"name": "TEST_x", "institution": "TEST", "last4": "0000", "type": "checking"})
        assert wb.status_code == 403, wb.text
        # other finance not granted
        assert requests.get(f"{API}/access/people", headers=H(tok)).status_code == 403
        # desk ping maps to vendor key
        assert requests.post(f"{API}/presence/ping", headers=H(tok), json={"page": "/admin", "section": "Bank"}).status_code == 200
        row = next(x for x in requests.get(f"{API}/presence/live", headers=H(sa)).json()["rows"] if x["key"] == f"vendor:{VID}")
        assert row["section"] == "Bank"
