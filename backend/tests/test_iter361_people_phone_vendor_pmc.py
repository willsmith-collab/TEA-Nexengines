# Iteration 361: phone-required add staff/partner + welcome SMS, vendor move, PMC never read-only, PDF regression
import os
import time
import uuid
from datetime import datetime, timedelta, timezone

import jwt
import pytest
import requests
from dotenv import dotenv_values
from pymongo import MongoClient

FE = dotenv_values("/app/frontend/.env")
BE = dotenv_values("/app/backend/.env")
BASE_URL = (os.environ.get("REACT_APP_BACKEND_URL") or FE["REACT_APP_BACKEND_URL"]).rstrip("/")
API = f"{BASE_URL}/api"
db = MongoClient(BE["MONGO_URL"])[BE["DB_NAME"]]

PMC_STAFF = {"2e6a4667-1399-457c-b8bb-8f49fb36a5dc": "TIA SCOTT", "fd049599-ad13-402f-8b00-eb4722bb46a8": "Adrienne Battle"}
CREATED = {"users": [], "par_partners": [], "cv_vendors": []}


@pytest.fixture(scope="module")
def sa():
    r = requests.post(f"{API}/auth/sign-in", json={"identifier": "qa.sa@theexchangealliance.org", "pin": "246810"})
    if r.status_code != 200:
        pytest.skip(f"SA sign-in failed {r.status_code}")
    s = requests.Session()
    s.headers.update({"Authorization": f"Bearer {r.json()['token']}", "Origin": BASE_URL})
    return s


@pytest.fixture(scope="module", autouse=True)
def cleanup():
    yield
    for pid in CREATED["par_partners"]:
        db.users.delete_one({"id": f"par-{pid}"})
        db.par_partners.delete_one({"id": pid})
    for uid in CREATED["users"]:
        db.users.delete_one({"id": uid})
    for vid in CREATED["cv_vendors"]:
        db.cv_vendors.delete_one({"id": vid})
        db.users.delete_one({"id": f"cv-{vid}"})
        db.login_pins.delete_many({"subject_id": vid}) if "login_pins" in db.list_collection_names() else None


def _wait_sms(related_id, tries=12):
    for _ in range(tries):
        row = db.sms_dispatch_audit.find_one({"related_entity.id": related_id, "category": "welcome"}, {"_id": 0})
        if row:
            return row
        time.sleep(1)
    return None


def _tag():
    return uuid.uuid4().hex[:6]


# --- Staff: mobile required + welcome SMS ---
class TestStaffPhone:
    def test_staff_without_phone_422(self, sa):
        t = _tag()
        r = sa.post(f"{API}/console/users", json={"name": f"TEST_NoPhone {t}", "email": f"test.nophone.{t}@example.com", "role": "staff"})
        assert r.status_code == 422, r.text
        assert "mobile number is required" in r.json()["detail"].lower()
        assert db.users.find_one({"email": f"test.nophone.{t}@example.com"}) is None

    def test_staff_blank_phone_422(self, sa):
        t = _tag()
        r = sa.post(f"{API}/console/users", json={"name": f"TEST_Blank {t}", "email": f"test.blank.{t}@example.com", "role": "staff", "mobile_phone_number": "   "})
        assert r.status_code == 422

    def test_staff_with_phone_201_and_welcome(self, sa):
        t = _tag()
        r = sa.post(f"{API}/console/users", json={"name": f"TEST_Phone {t}", "email": f"test.phone.{t}@example.com", "role": "staff",
                                                   "mobile_phone_number": "+18435550191", "send_email": False})
        assert r.status_code == 201, r.text
        u = r.json()["user"]
        CREATED["users"].append(u["id"])
        assert r.json()["welcome_text"] is True
        row = _wait_sms(u["id"])
        assert row, "no welcome sms row"
        assert row["recipient_phone"] == "+18435550191"
        assert "/login" in row["message_preview"]
        print("staff welcome status:", row.get("status"), row.get("error"))
        assert row["status"] in ("sent", "queued", "delivered")


# --- Partner: phone required + welcome SMS ---
class TestPartnerPhone:
    def test_partner_without_phone_422(self, sa):
        t = _tag()
        r = sa.post(f"{API}/console/partners", json={"first_name": "TEST_Np", "last_name": t, "email": f"test.np.{t}@example.com", "type": "volunteer_mentor"})
        assert r.status_code == 422, r.text
        assert "mobile number is required" in r.json()["detail"].lower()
        assert db.par_partners.find_one({"email": f"test.np.{t}@example.com"}) is None

    def test_partner_bad_type_422(self, sa):
        t = _tag()
        r = sa.post(f"{API}/console/partners", json={"first_name": "TEST_Bt", "last_name": t, "email": f"test.bt.{t}@example.com", "type": "nope", "phone": "+18435550192"})
        assert r.status_code == 422

    def test_partner_with_phone_201_and_welcome(self, sa):
        t = _tag()
        r = sa.post(f"{API}/console/partners", json={"first_name": "TEST_Wp", "last_name": t, "email": f"test.wp.{t}@example.com", "type": "agency_caseworker", "phone": "+18435550193"})
        assert r.status_code == 201, r.text
        p = r.json()["partner"]
        CREATED["par_partners"].append(p["id"])
        assert r.json()["invite_url"] and "set-pin" in r.json()["invite_url"]
        row = _wait_sms(p["id"])
        assert row, "no welcome sms row"
        assert "set-pin?token=" in row["message_preview"]
        print("partner welcome status:", row.get("status"), row.get("error"))


# --- Vendor → Staff move ---
class TestVendorMove:
    def test_vendor_move_to_staff(self, sa):
        t = _tag()
        r = sa.post(f"{API}/cv/admin/vendors", json={"name": f"TEST_Mv Vendor{t}", "company": "TEST Co", "phone": "+18435550194", "email": f"test.mv.{t}@example.com",
                                                     "pin": "135246", "pin_confirm": "135246", "portal_url": BASE_URL})
        assert r.status_code == 201, r.text
        vid = r.json()["id"]
        CREATED["cv_vendors"].append(vid)
        lk = sa.get(f"{API}/people/contract_vendor/{vid}/links")
        assert lk.status_code == 200, lk.text
        assert lk.json()["person"]["email"] == f"test.mv.{t}@example.com"
        assert lk.json()["person"]["phone"] == "+18435550194"
        mv = sa.post(f"{API}/people/move", json={"from_kind": "contract_vendor", "from_id": vid, "to_kind": "staff"})
        assert mv.status_code == 201, mv.text
        nid = mv.json()["id"]
        CREATED["users"].append(nid)
        v = db.cv_vendors.find_one({"id": vid}, {"_id": 0})
        assert v["status"] == "inactive"
        new = db.users.find_one({"id": nid}, {"_id": 0})
        assert new["email"] == f"test.mv.{t}@example.com"
        assert {"kind": "contract_vendor", "id": vid} in (new.get("linked_accounts") or [])
        assert any(ln["id"] == nid for ln in v.get("linked_accounts") or [])
        lk2 = sa.get(f"{API}/people/contract_vendor/{vid}/links")
        assert lk2.status_code == 200
        assert any(x["id"] == nid for x in lk2.json()["links"])


# --- PMC never read-only ---
def _token_for(uid):
    u = db.users.find_one({"id": uid}, {"_id": 0, "email": 1})
    return jwt.encode({"sub": uid, "email": u["email"], "type": "access", "iat": int(datetime.now(timezone.utc).timestamp()),
                       "exp": datetime.now(timezone.utc) + timedelta(minutes=10)}, BE["JWT_SECRET"], algorithm="HS256")


class TestPMC:
    @pytest.mark.parametrize("uid", list(PMC_STAFF))
    def test_pmc_staff_matrix_all_edit(self, sa, uid):
        r = sa.get(f"{API}/access/person/staff/{uid}")
        assert r.status_code == 200
        ca = r.json()["card_access"]
        assert ca and set(ca.values()) == {"edit"}, {k: v for k, v in ca.items() if v != "edit"}

    @pytest.mark.parametrize("uid", list(PMC_STAFF))
    def test_pmc_staff_me_all_edit(self, uid):
        r = requests.get(f"{API}/auth/me", headers={"Authorization": f"Bearer {_token_for(uid)}"})
        assert r.status_code == 200, r.text
        ca = r.json().get("card_access") or r.json().get("user", {}).get("card_access")
        assert ca and set(ca.values()) == {"edit"}

    def test_pmc_staff_write_not_read_only(self):
        # TIA has cap_fin_07 stored as 'view'; a write must pass card enforcement (404/405/422, never 403 Read only)
        r = requests.post(f"{API}/fin/rent-roll/__t1_nonexistent__", json={}, headers={"Authorization": f"Bearer {_token_for('2e6a4667-1399-457c-b8bb-8f49fb36a5dc')}"})
        assert r.status_code != 403 or "Read only" not in r.text, r.text

    def test_pmc_partners_all_edit(self, sa):
        rows = list(db.par_partners.find({"type": "pmc_lead", "status": "active", "desk_login": {"$ne": False}}, {"_id": 0, "id": 1}))
        assert rows
        for p in rows:
            r = sa.get(f"{API}/access/person/partner/{p['id']}")
            assert r.status_code == 200, r.text
            ca = r.json()["card_access"] or {}
            assert set(ca.values()) <= {"edit"}, (p["id"], {k: v for k, v in ca.items() if v != "edit"})

    def test_pmc_partner_login_as_me(self, sa):
        r = sa.post(f"{API}/access/login-as/partner/5cc57601-d86e-4ddd-b7b3-0a11c8b572e5")
        assert r.status_code == 200, r.text
        tok = r.json()["token"]
        try:
            me = requests.get(f"{API}/auth/me", headers={"Authorization": f"Bearer {tok}"})
            assert me.status_code == 200
            ca = me.json().get("card_access") or me.json().get("user", {}).get("card_access") or {}
            assert ca and set(ca.values()) == {"edit"}
        finally:
            requests.post(f"{API}/access/login-as/exit", headers={"Authorization": f"Bearer {tok}"})


# --- PDF regression ---
@pytest.mark.parametrize("path", ["fin/landlord-payables/pdf", "fin/org-ledger/pdf"])
def test_pdf(sa, path):
    r = sa.get(f"{API}/{path}")
    assert r.status_code == 200, r.text[:200]
    assert r.headers["content-type"].startswith("application/pdf")
    assert r.content[:4] == b"%PDF"
