# Impersonation preview (read-only "view as" staff/partner) + TEA Phone tag regression tests
import uuid
from datetime import datetime, timedelta, timezone

import jwt
import pytest
import requests
from dotenv import dotenv_values

FE = dotenv_values("/app/frontend/.env")
BE = dotenv_values("/app/backend/.env")
API = FE["REACT_APP_BACKEND_URL"].rstrip("/") + "/api"

STAFF_ID = "27026dd8-6d66-47c8-8fd3-f956b62dfee6"      # Heather Alexander (staff)
STAFF_EMAIL = "heather.a@theexchangealliance.com"
PARTNER_ID = "aab5f6e1-24e0-4625-b83d-e14764439039"    # James (active partner)
QA_SA_ID = "293dc85d-6327-46de-923c-db55950ff745"
RID = "7e57ead0-0000-4000-8000-00000000a001"           # TEST_Leader QA


def h(t):
    return {"Authorization": f"Bearer {t}"}


@pytest.fixture(scope="module")
def sa():
    r = requests.post(f"{API}/auth/sign-in", json={"identifier": "qa.sa@theexchangealliance.org", "pin": "246810"}, timeout=30)
    assert r.status_code == 200, r.text
    return r.json()["token"]


@pytest.fixture(scope="module")
def staff_preview(sa):
    r = requests.post(f"{API}/access/preview/staff/{STAFF_ID}", headers=h(sa), timeout=30)
    assert r.status_code == 200, r.text
    return r.json()


@pytest.fixture(scope="module")
def staff_token():
    # plain (non-SA) staff session minted for authz checks
    now = datetime.now(timezone.utc)
    return jwt.encode({"sub": STAFF_ID, "email": STAFF_EMAIL, "type": "access", "iat": int(now.timestamp()) - 5,
                       "exp": now + timedelta(minutes=30)}, BE["JWT_SECRET"], algorithm="HS256")


# --- Preview token issuance ---
class TestPreviewIssue:
    def test_staff_preview_token_shape(self, staff_preview):
        assert isinstance(staff_preview["token"], str) and staff_preview["name"] == "Heather Alexander"
        p = jwt.decode(staff_preview["token"], BE["JWT_SECRET"], algorithms=["HS256"])
        assert p["ro"] is True and p["preview_by"] == QA_SA_ID and p["sub"] == STAFF_ID
        ttl = p["exp"] - p["iat"]
        assert 3500 <= ttl <= 3700, ttl

    def test_me_with_preview_token(self, staff_preview):
        r = requests.get(f"{API}/auth/me", headers=h(staff_preview["token"]), timeout=30)
        assert r.status_code == 200, r.text
        d = r.json()
        assert d["id"] == STAFF_ID and d["preview_by"] == QA_SA_ID and d["role"] != "super_admin"

    def test_sa_token_unaffected(self, sa, staff_preview):
        d = requests.get(f"{API}/auth/me", headers=h(sa), timeout=30).json()
        assert d["id"] == QA_SA_ID and not d.get("preview_by")

    def test_partner_preview(self, sa):
        r = requests.post(f"{API}/access/preview/partner/{PARTNER_ID}", headers=h(sa), timeout=30)
        assert r.status_code == 200, r.text
        me = requests.get(f"{API}/auth/me", headers=h(r.json()["token"]), timeout=30).json()
        assert me["role"] == "partner_user" and me["preview_by"] == QA_SA_ID

    def test_unknown_ids_404(self, sa):
        for kind in ("staff", "partner"):
            r = requests.post(f"{API}/access/preview/{kind}/nope-{uuid.uuid4()}", headers=h(sa), timeout=30)
            assert r.status_code == 404, (kind, r.text)

    def test_bad_kind_422(self, sa):
        assert requests.post(f"{API}/access/preview/resident/{STAFF_ID}", headers=h(sa), timeout=30).status_code == 422

    def test_partner_id_as_staff_404(self, sa):
        # partner desk users must not be previewable via the staff route
        assert requests.post(f"{API}/access/preview/staff/par-{PARTNER_ID}", headers=h(sa), timeout=30).status_code in (404,)

    def test_non_sa_forbidden(self, staff_token):
        assert requests.post(f"{API}/access/preview/staff/{STAFF_ID}", headers=h(staff_token), timeout=30).status_code == 403

    def test_preview_token_cannot_chain(self, sa):
        # preview of the SA itself -> token still cannot start another preview (read-only => 403)
        t = requests.post(f"{API}/access/preview/staff/{QA_SA_ID}", headers=h(sa), timeout=30)
        if t.status_code == 200:
            r = requests.post(f"{API}/access/preview/staff/{STAFF_ID}", headers=h(t.json()["token"]), timeout=30)
            assert r.status_code == 403

    def test_no_auth_401(self):
        assert requests.post(f"{API}/access/preview/staff/{STAFF_ID}", timeout=30).status_code == 401


# --- Read-only enforcement ---
class TestReadOnly:
    def test_writes_blocked(self, staff_preview):
        t = staff_preview["token"]
        for m, path in (("put", f"/access/tea-phone/{RID}"), ("post", "/access/roles"), ("delete", "/console/users/nonexistent-xyz/pin"),
                        ("put", f"/access/leader/{RID}")):
            r = getattr(requests, m)(f"{API}{path}", headers=h(t), json={"on": False}, timeout=30)
            assert r.status_code == 403, (m, path, r.status_code)
            assert "read-only preview" in r.json().get("detail", "")

    def test_sa_only_reads_denied_for_staff_preview(self, staff_preview):
        r = requests.get(f"{API}/access/people", headers=h(staff_preview["token"]), timeout=30)
        assert r.status_code == 403

    def test_get_allowed(self, staff_preview):
        assert requests.get(f"{API}/access/me", headers=h(staff_preview["token"]), timeout=30).status_code == 200


# --- TEA Phone tag ---
class TestTeaPhone:
    def test_toggle_and_persist(self, sa):
        try:
            r = requests.put(f"{API}/access/tea-phone/{RID}", headers=h(sa), json={"on": False}, timeout=30)
            assert r.status_code == 200 and r.json() == {"id": RID, "tea_phone": False}
            r = requests.put(f"{API}/access/tea-phone/{RID}", headers=h(sa), json={"on": True}, timeout=30)
            assert r.json()["tea_phone"] is True
            d = requests.get(f"{API}/re/residents/{RID}", headers=h(sa), timeout=30)
            assert d.status_code == 200 and d.json().get("tea_phone") is True
        finally:
            requests.put(f"{API}/access/tea-phone/{RID}", headers=h(sa), json={"on": True}, timeout=30)

    def test_non_sa_forbidden(self, staff_token):
        assert requests.put(f"{API}/access/tea-phone/{RID}", headers=h(staff_token), json={"on": False}, timeout=30).status_code == 403

    def test_unknown_404(self, sa):
        assert requests.put(f"{API}/access/tea-phone/nope-{uuid.uuid4()}", headers=h(sa), json={"on": True}, timeout=30).status_code == 404

    def test_bad_body_422(self, sa):
        assert requests.put(f"{API}/access/tea-phone/{RID}", headers=h(sa), json={}, timeout=30).status_code == 422
