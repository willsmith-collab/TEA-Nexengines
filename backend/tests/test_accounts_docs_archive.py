# Accounts page: Documents (incl. residents) + Archive/Restore for staff/partner/vendor/resident, and archived people hidden
# from docs people picker, scheduling staff, SA controls staff, memo staff. Uses only throwaway TEST_ records (removed after).
import os
from datetime import datetime, timezone

import pytest
import requests
from dotenv import load_dotenv
from pymongo import MongoClient

load_dotenv("/app/backend/.env")
load_dotenv("/app/frontend/.env")
BASE_URL = os.environ.get("REACT_APP_BACKEND_URL").rstrip("/")
db = MongoClient(os.environ["MONGO_URL"])[os.environ["DB_NAME"]]
NOW = datetime.now(timezone.utc).isoformat()
SA_EMAIL, SA_PIN = "qa.sa@theexchangealliance.org", "246810"
STAFF_EMAIL = "test.acct.staff@theexchangealliance.org"
PID, VID, RID = "test-acct-partner-0001", "test-acct-vendor-0001", "test-acct-res-0001"
S = {}


@pytest.fixture(scope="module", autouse=True)
def setup():
    r = requests.post(f"{BASE_URL}/api/auth/sign-in", json={"identifier": SA_EMAIL, "pin": SA_PIN}, timeout=30)
    if r.status_code != 200:
        pytest.skip(f"sign-in failed {r.status_code} {r.text[:200]}")
    S["h"] = {"Authorization": f"Bearer {r.json()['token']}"}
    S["me"] = db.users.find_one({"email": SA_EMAIL})["id"]
    db.users.delete_many({"email": STAFF_EMAIL})
    c = requests.post(f"{BASE_URL}/api/console/users", headers=S["h"], json={"name": "TEST_Acct Staff", "email": STAFF_EMAIL, "role": "staff",
                      "staff_permissions": ["case_manager"], "send_email": False}, timeout=30)
    assert c.status_code == 201, c.text
    S["sid"] = c.json()["user"]["id"]
    db.par_partners.update_one({"id": PID}, {"$set": {"id": PID, "first_name": "TEST_Acct", "last_name": "Partner", "email": "test.acct.partner@example.com",
                                                      "organization": "TEST Org", "type": "community_partner", "status": "active", "created_at": NOW}}, upsert=True)
    db.cv_vendors.update_one({"id": VID}, {"$set": {"id": VID, "name": "TEST_Acct Vendor", "company": "TEST Co", "email": "", "status": "active",
                                                    "resident_ids": [], "created_at": NOW, "updated_at": NOW}}, upsert=True)
    db.re_residents.update_one({"id": RID}, {"$set": {"id": RID, "first_name": "TEST_Acct", "last_name": "Resident", "status": "active", "created_at": NOW}}, upsert=True)
    yield
    ids = [S["sid"], PID, VID, RID]
    db.users.delete_many({"id": {"$in": [S["sid"], f"cv-{VID}"]}})
    db.par_partners.delete_one({"id": PID})
    db.cv_vendors.delete_one({"id": VID})
    db.re_residents.delete_one({"id": RID})
    for c in ("people_log", "people_notes", "doc_requests", "doc_profiles", "user_cards"):
        db[c].delete_many({"person_id": {"$in": ids}})
    db.audit_log.delete_many({"entity_id": {"$in": ids}}) if "audit_log" in db.list_collection_names() else None


def call(m, path, **kw):
    return requests.request(m, f"{BASE_URL}/api{path}", headers=S["h"], timeout=60, **kw)


def docs_people():
    r = call("GET", "/docs/people")
    assert r.status_code == 200
    return {(p["type"], p["id"]) for p in r.json()["people"]}


# --- Super Admin can never be archived; can't archive yourself
def test_super_admin_archive_403():
    for sa in db.users.find({"role": "super_admin"}, {"id": 1}):
        r = call("POST", f"/people/staff/{sa['id']}/archive", json={"reason": "TEST"})
        assert r.status_code == 403, (sa["id"], r.status_code, r.text)
    assert db.users.count_documents({"role": "super_admin", "status": "disabled"}) == 0


# --- reason is required
def test_archive_needs_reason():
    r = call("POST", f"/people/staff/{S['sid']}/archive", json={"reason": "  "})
    assert r.status_code == 422


# --- staff archive hides from docs people, sch meta, SA staff; restore brings back
def test_staff_archive_hidden_then_restored():
    sid = S["sid"]
    assert ("staff", sid) in docs_people()
    assert sid in {x["id"] for x in call("GET", "/sch/meta").json()["staff"]}
    assert sid in {x["id"] for x in call("GET", "/re/sa/staff").json()["staff"]}
    r = call("POST", f"/people/staff/{sid}/archive", json={"reason": "TEST_ leaving"})
    assert r.status_code == 200 and r.json()["archived"] is True
    assert next(u for u in call("GET", "/console/users").json()["users"] if u["id"] == sid)["status"] == "disabled"
    assert ("staff", sid) not in docs_people()
    assert sid not in {x["id"] for x in call("GET", "/sch/meta").json()["staff"]}
    assert sid not in {x["id"] for x in call("GET", "/re/sa/staff").json()["staff"]}
    assert call("POST", f"/people/staff/{sid}/archive", json={"reason": "again"}).status_code == 409
    r = call("POST", f"/people/staff/{sid}/restore", json={})
    assert r.status_code == 200 and r.json()["archived"] is False
    assert ("staff", sid) in docs_people()
    assert sid in {x["id"] for x in call("GET", "/re/sa/staff").json()["staff"]}


# --- partner archive hides from docs people
def test_partner_archive_hidden_then_restored():
    assert ("partner", PID) in docs_people()
    assert call("POST", f"/people/partner/{PID}/archive", json={"reason": "TEST"}).status_code == 200
    assert db.par_partners.find_one({"id": PID})["status"] == "inactive"
    assert ("partner", PID) not in docs_people()
    assert PID not in {x["id"] for x in call("GET", "/sch/meta").json()["partners"]}
    assert call("POST", f"/people/partner/{PID}/restore", json={}).status_code == 200
    assert ("partner", PID) in docs_people()


# --- vendor archive hides from docs people; restore
def test_vendor_archive_hidden_then_restored():
    assert ("contract_vendor", VID) in docs_people()
    r = call("POST", f"/people/contract_vendor/{VID}/archive", json={"reason": "TEST"})
    assert r.status_code == 200 and r.json()["archived"] is True
    assert next(v for v in call("GET", "/cv/admin/vendors").json()["vendors"] if v["id"] == VID)["status"] == "inactive"
    assert ("contract_vendor", VID) not in docs_people()
    assert call("POST", f"/people/contract_vendor/{VID}/restore", json={}).status_code == 200
    assert ("contract_vendor", VID) in docs_people()


# --- pending/invited vendors are NOT archived
@pytest.mark.parametrize("st", ["pending", "invited"])
def test_vendor_pending_not_archived(st):
    db.cv_vendors.update_one({"id": VID}, {"$set": {"status": st}})
    try:
        p = call("GET", f"/people/contract_vendor/{VID}").json()["person"]
        assert p["archived"] is False
        act = {x["id"] for x in call("GET", "/people", params={"kind": "contract_vendor"}).json()["people"]}
        assert VID in act
    finally:
        db.cv_vendors.update_one({"id": VID}, {"$set": {"status": "active"}})


# --- resident documents endpoint
def test_resident_documents():
    r = call("GET", f"/people/resident/{RID}/documents")
    assert r.status_code == 200, r.text
    d = r.json()
    assert isinstance(d["documents"], list) and isinstance(d["library"], list)
    assert call("GET", "/people/resident/nope-xyz/documents").status_code == 404
    assert call("GET", "/people/bogus/x/documents").status_code == 404


# --- resident archive via reasons + unarchive
def test_resident_archive_roundtrip():
    rs = call("GET", "/re/residents/archive/reasons").json()["reasons"]
    assert rs and "key" in rs[0]
    r = call("POST", f"/re/residents/{RID}/archive", json={"reason": rs[0]["key"]})
    assert r.status_code == 200, r.text
    row = next(x for x in call("GET", "/console/residents").json()["residents"] if x["id"] == RID)
    assert row["status"] == "archived"
    assert ("resident", RID) not in docs_people()
    assert call("POST", f"/re/residents/{RID}/unarchive", json={}).status_code == 200
    assert db.re_residents.find_one({"id": RID})["status"] == "active"
