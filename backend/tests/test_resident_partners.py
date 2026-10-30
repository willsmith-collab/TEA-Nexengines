# Resident file -> Partners row: /api/par/resident-partners (list/assign/end), permission gating, partner-desk scope
# Requires temp partners seeded by /tmp/seed_tp.py (test-rp-partner active w/ PIN 135792, test-rp-inactive)
import os
import sys

import jwt
import pytest
import requests
from datetime import datetime, timedelta, timezone

BASE_URL = os.environ.get("REACT_APP_BACKEND_URL") or open("/app/frontend/.env").read().split("REACT_APP_BACKEND_URL=")[1].split()[0]
BASE_URL = BASE_URL.rstrip("/")
RID = "1f499734-4569-4eea-8a11-2887209172be"
PID = "test-rp-partner"
INACTIVE = "test-rp-inactive"
ANDREW_ID = "073dc3c9-1f35-4593-82c6-c030ea0b349d"
URL = f"{BASE_URL}/api/par/resident-partners/{RID}"


def _h(t):
    return {"Authorization": f"Bearer {t}"}


def _secret():
    for line in open("/app/backend/.env"):
        if line.startswith("JWT_SECRET="):
            return line.split("=", 1)[1].strip().strip('"')


@pytest.fixture(scope="module")
def sa():
    r = requests.post(f"{BASE_URL}/api/auth/sign-in", json={"identifier": "qa.sa@theexchangealliance.org", "pin": "246810"})
    assert r.status_code == 200, r.text
    return r.json()["token"]


@pytest.fixture(scope="module")
def andrew():
    now = datetime.now(timezone.utc)
    return jwt.encode({"sub": ANDREW_ID, "email": "andrew.m@theexchangealliance.com", "type": "access",
                       "iat": int(now.timestamp()), "exp": now + timedelta(hours=1)}, _secret(), algorithm="HS256")


@pytest.fixture(scope="module")
def partner():
    r = requests.post(f"{BASE_URL}/api/auth/sign-in", json={"identifier": "test.rp.partner@example.com", "pin": "135792"})
    assert r.status_code == 200, r.text
    return r.json()["token"]


def _allowed(tok):
    r = requests.get(f"{BASE_URL}/api/auth/me", headers=_h(tok))
    assert r.status_code == 200, r.text
    d = r.json()
    u = d.get("user", d)
    return u.get("allowed_resident_ids")


class TestResidentPartners:
    state = {}

    def test_sa_list_empty(self, sa):
        r = requests.get(URL, headers=_h(sa))
        assert r.status_code == 200, r.text
        d = r.json()
        assert d["can_assign"] is True
        assert d["assignments"] == []
        ids = [p["id"] for p in d["partners"]]
        assert PID in ids and INACTIVE not in ids
        assert all("pin_hash" not in p and "email" not in p for p in d["partners"])

    def test_staff_without_perm_list(self, andrew):
        r = requests.get(URL, headers=_h(andrew))
        assert r.status_code == 200, r.text
        d = r.json()
        assert d["can_assign"] is False and "partners" not in d

    def test_staff_without_perm_post_403(self, andrew):
        r = requests.post(URL, headers=_h(andrew), json={"partner_id": PID})
        assert r.status_code == 403, r.text

    def test_partner_list_403(self, partner):
        r = requests.get(URL, headers=_h(partner))
        # unassigned resident -> desk scope guard returns 404 before the route's 403; assigned -> 403 "Staff only"
        assert r.status_code in (403, 404), f"{r.status_code} {r.text}"

    def test_inactive_409(self, sa):
        r = requests.post(URL, headers=_h(sa), json={"partner_id": INACTIVE})
        assert r.status_code == 409, r.text

    def test_unknown_partner_404(self, sa):
        r = requests.post(URL, headers=_h(sa), json={"partner_id": "nope-xyz"})
        assert r.status_code == 404, r.text

    def test_desk_before(self, partner):
        assert RID not in (_allowed(partner) or [])

    def test_assign(self, sa):
        r = requests.post(URL, headers=_h(sa), json={"partner_id": PID})
        assert r.status_code == 201, r.text
        d = r.json()
        a = next(x for x in d["assignments"] if x["partner_id"] == PID)
        assert a["status"] == "active" and a["resident_id"] == RID
        assert a["assigned_by"]["email"] == "qa.sa@theexchangealliance.org"
        assert "TEST_RP" in (a.get("partner_name") or "")
        assert PID not in [p["id"] for p in d["partners"]]
        TestResidentPartners.state["aid"] = a["id"]

    def test_duplicate_409(self, sa):
        r = requests.post(URL, headers=_h(sa), json={"partner_id": PID})
        assert r.status_code == 409, r.text

    def test_history_and_engine_window(self, sa):
        aid = self.state["aid"]
        r = requests.get(f"{BASE_URL}/api/par/assignments", headers=_h(sa))
        assert r.status_code == 200, r.text
        d = r.json()
        rows = d if isinstance(d, list) else (d.get("items") or d.get("rows") or d.get("records") or [])
        assert any(x["id"] == aid for x in rows), list(d)[:5] if isinstance(d, dict) else len(rows)
        r = requests.get(f"{BASE_URL}/api/par/assignments/{aid}", headers=_h(sa))
        assert r.status_code == 200, r.text
        h = r.json().get("history") or []
        assert any("Assigned from the resident file" in str(x) for x in h), h

    def test_andrew_sees_list_no_buttons(self, andrew):
        d = requests.get(URL, headers=_h(andrew)).json()
        assert [a["id"] for a in d["assignments"]] == [self.state["aid"]] and d["can_assign"] is False

    def test_andrew_end_403(self, andrew):
        r = requests.post(f"{URL}/{self.state['aid']}/end", headers=_h(andrew))
        assert r.status_code == 403, r.text

    def test_desk_after_assign(self, partner):
        assert RID in (_allowed(partner) or []), _allowed(partner)

    def test_end(self, sa):
        aid = self.state["aid"]
        r = requests.post(f"{URL}/{aid}/end", headers=_h(sa))
        assert r.status_code == 200, r.text
        assert all(x["id"] != aid for x in r.json()["assignments"])
        g = requests.get(f"{BASE_URL}/api/par/assignments/{aid}", headers=_h(sa)).json()
        assert g["status"] == "ended" and g.get("ended_at") and g.get("end_date")
        assert g["ended_by"]["email"] == "qa.sa@theexchangealliance.org"

    def test_end_twice_409(self, sa):
        r = requests.post(f"{URL}/{self.state['aid']}/end", headers=_h(sa))
        assert r.status_code == 409, r.text

    def test_end_wrong_resident_404(self, sa):
        r = requests.post(f"{BASE_URL}/api/par/resident-partners/other-rid/{self.state['aid']}/end", headers=_h(sa))
        assert r.status_code == 404, r.text

    def test_desk_after_end(self, partner):
        assert RID not in (_allowed(partner) or [])

    def test_unknown_resident_404(self, sa):
        r = requests.get(f"{BASE_URL}/api/par/resident-partners/does-not-exist", headers=_h(sa))
        assert r.status_code == 404

    def test_engine_assignments_sa_only(self, andrew):
        r = requests.get(f"{BASE_URL}/api/par/assignments", headers=_h(andrew))
        assert r.status_code == 403, r.status_code
