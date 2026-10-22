# People moves (staff <-> partner <-> resident) — /api/people
import os, uuid, random
import pytest, requests
from pymongo import MongoClient
from dotenv import load_dotenv

load_dotenv("/app/frontend/.env")
load_dotenv("/app/backend/.env")
BASE = os.environ["REACT_APP_BACKEND_URL"].rstrip("/") + "/api"
db = MongoClient(os.environ["MONGO_URL"])[os.environ["DB_NAME"]]
TAG = uuid.uuid4().hex[:6]
CREATED = {"users": [], "par_partners": [], "re_residents": []}


def _phone():
    return "+1843" + str(random.randint(5550000, 5559999))


@pytest.fixture(scope="module")
def sa():
    r = requests.post(f"{BASE}/auth/login", json={"email": "qa.sa@theexchangealliance.org", "password": "QaSuper2026!x"})
    assert r.status_code == 200, r.text
    return {"Authorization": f"Bearer {r.json()['access_token' if 'access_token' in r.json() else 'token']}"}


@pytest.fixture(scope="module")
def people(sa):
    # Z-TEST staff via API
    em = f"z-test-staff-{TAG}@example.com"
    r = requests.post(f"{BASE}/admin/users", headers=sa, json={"email": em, "name": f"Z-TEST Staff{TAG}", "password": "ZtestPass123!"})
    assert r.status_code in (200, 201), r.text
    staff = db.users.find_one({"email": em})
    CREATED["users"].append(staff["id"])
    # Z-TEST partner + resident directly in DB
    pid, rid = str(uuid.uuid4()), str(uuid.uuid4())
    db.par_partners.insert_one({"id": pid, "first_name": "Z-TEST", "last_name": f"Partner{TAG}", "email": f"z-test-partner-{TAG}@example.com",
                                "phone": "", "type": "volunteer_mentor", "status": "active"})
    db.re_residents.insert_one({"id": rid, "first_name": "Z-TEST", "last_name": f"Resident{TAG}", "email": None, "status": "active"})
    CREATED["par_partners"].append(pid); CREATED["re_residents"].append(rid)
    yield {"staff": staff["id"], "staff_email": em, "partner": pid, "resident": rid}
    # cleanup
    ids = [i for v in CREATED.values() for i in v]
    for coll, lst in CREATED.items():
        db[coll].delete_many({"id": {"$in": lst}})
    db.sys_audit.delete_many({"$or": [{"from.id": {"$in": ids}}, {"to.id": {"$in": ids}}, {"target_id": {"$in": ids}}]})
    db.lp_pin_attempts.delete_many({})  if False else None


def _move(h, **kw):
    return requests.post(f"{BASE}/people/move", headers=h, json=kw)


class TestPerms:
    def test_options_sa(self, sa):
        r = requests.get(f"{BASE}/people/move-options", headers=sa)
        assert r.status_code == 200
        d = r.json()
        assert set(d["partner_types"]) == {"volunteer_mentor", "agency_caseworker", "org_ambassador"}
        assert all({"id", "title", "audience"} <= set(x) for x in d["roles"])

    def test_non_perm_staff_403_then_granted(self, sa, people):
        r = requests.post(f"{BASE}/auth/login", json={"email": people["staff_email"], "password": "ZtestPass123!"})
        assert r.status_code == 200, r.text
        tok = r.json().get("access_token") or r.json().get("token")
        h = {"Authorization": f"Bearer {tok}"}
        assert requests.get(f"{BASE}/people/move-options", headers=h).status_code == 403
        assert _move(h, from_kind="partner", from_id=people["partner"], to_kind="resident", pin="123456", phone=_phone()).status_code == 403
        # links endpoint: report whether it leaks PII to non-permitted staff
        lr = requests.get(f"{BASE}/people/partner/{people['partner']}/links", headers=h)
        print("links as non-perm staff:", lr.status_code)
        db.users.update_one({"id": people["staff"]}, {"$set": {"staff_permissions": ["move_people"]}})
        assert requests.get(f"{BASE}/people/move-options", headers=h).status_code == 200
        db.users.update_one({"id": people["staff"]}, {"$set": {"staff_permissions": []}})


class TestValidation:
    def test_same_kind_422(self, sa, people):
        assert _move(sa, from_kind="staff", from_id=people["staff"], to_kind="staff", temp_password="x" * 8).status_code == 422

    def test_404_source(self, sa):
        assert _move(sa, from_kind="partner", from_id="nope", to_kind="staff", email="a@b.co", temp_password="x" * 8).status_code == 404

    def test_staff_short_pw_422(self, sa, people):
        assert _move(sa, from_kind="partner", from_id=people["partner"], to_kind="staff", temp_password="short").status_code == 422

    def test_staff_missing_email_422(self, sa, people):
        assert _move(sa, from_kind="resident", from_id=people["resident"], to_kind="staff", temp_password="LongEnough1").status_code == 422

    def test_staff_dup_email_409(self, sa, people):
        r = _move(sa, from_kind="partner", from_id=people["partner"], to_kind="staff", email=people["staff_email"].upper(), temp_password="LongEnough1")
        assert r.status_code == 409

    def test_partner_type_required_422(self, sa, people):
        r = _move(sa, from_kind="staff", from_id=people["staff"], to_kind="partner", temp_password="LongEnough1")
        assert r.status_code == 422

    def test_partner_dup_email_409(self, sa, people):
        r = _move(sa, from_kind="resident", from_id=people["resident"], to_kind="partner", email=f"z-test-partner-{TAG}@example.com",
                  temp_password="LongEnough1", partner_type="org_ambassador")
        assert r.status_code == 409

    def test_resident_bad_pin_422(self, sa, people):
        assert _move(sa, from_kind="partner", from_id=people["partner"], to_kind="resident", pin="12a456", phone=_phone()).status_code == 422
        assert _move(sa, from_kind="partner", from_id=people["partner"], to_kind="resident", pin="12345", phone=_phone()).status_code == 422

    def test_resident_missing_phone_422(self, sa, people):
        assert _move(sa, from_kind="partner", from_id=people["partner"], to_kind="resident", pin="123456").status_code == 422

    def test_bad_role_404(self, sa, people):
        r = _move(sa, from_kind="partner", from_id=people["partner"], to_kind="staff", email=f"z-test-x-{TAG}@example.com", temp_password="LongEnough1", role_id="nope")
        assert r.status_code == 404


class TestMoves:
    def test_staff_to_partner_and_login(self, sa, people):
        r = _move(sa, from_kind="staff", from_id=people["staff"], to_kind="partner", temp_password="PartnerPw123", partner_type="volunteer_mentor")
        assert r.status_code == 201, r.text
        nid = r.json()["id"]; CREATED["par_partners"].append(nid)
        p = db.par_partners.find_one({"id": nid})
        assert p["status"] == "active" and p["password_hash"].startswith("$2b$")
        assert p["linked_accounts"] == [{"kind": "staff", "id": people["staff"]}]
        assert {"kind": "partner", "id": nid} in db.users.find_one({"id": people["staff"]})["linked_accounts"]
        lr = requests.post(f"{BASE}/par/auth/login", json={"email": people["staff_email"], "password": "PartnerPw123"})
        assert lr.status_code == 200, lr.text
        # again -> 409
        assert _move(sa, from_kind="staff", from_id=people["staff"], to_kind="partner", temp_password="PartnerPw123", partner_type="volunteer_mentor").status_code == 409
        # links endpoint
        l = requests.get(f"{BASE}/people/staff/{people['staff']}/links", headers=sa).json()
        assert l["person"]["email"] == people["staff_email"] and l["links"][0]["kind"] == "partner"

    def test_partner_to_staff_with_role_and_login(self, sa, people):
        role = db.sys_roles.find_one({"audience": "staff"}, {"_id": 0, "id": 1})
        em = f"z-test-p2s-{TAG}@example.com"
        r = _move(sa, from_kind="partner", from_id=people["partner"], to_kind="staff", email=em, temp_password="StaffPw1234", role_id=role and role["id"])
        assert r.status_code == 201, r.text
        nid = r.json()["id"]; CREATED["users"].append(nid)
        u = db.users.find_one({"id": nid})
        assert u["role"] == "staff" and u["must_change_password"] is True and u["password_hash"].startswith("$2b$")
        if role:
            assert u["role_id"] == role["id"]
        lr = requests.post(f"{BASE}/auth/login", json={"email": em, "password": "StaffPw1234"})
        assert lr.status_code == 200, lr.text
        body = lr.json()
        print("staff login body keys:", list(body.keys()))
        assert (body.get("user") or {}).get("must_change_password") is True or body.get("must_change_password") is True

    def test_partner_to_resident_and_pin_login(self, sa, people):
        ph = _phone()
        while db.re_residents.find_one({"status": "active", "mobile_phone_last4": ph[-4:]}):
            ph = _phone()
        r = _move(sa, from_kind="partner", from_id=people["partner"], to_kind="resident", phone=ph[2:], pin="481516")
        assert r.status_code == 201, r.text
        nid = r.json()["id"]; CREATED["re_residents"].append(nid)
        res = db.re_residents.find_one({"id": nid})
        assert res["status"] == "active" and res["mobile_phone_last4"] == ph[-4:]
        lr = requests.post(f"{BASE}/lp/auth/login-pin", json={"identifier": ph, "pin": "481516"})
        assert lr.status_code == 200, lr.text
        assert lr.json().get("kind") == "resident"
        # duplicate phone from a different source -> 409
        r2 = _move(sa, from_kind="staff", from_id=people["staff"], to_kind="resident", phone=ph, pin="111222")
        assert r2.status_code == 409
        links = requests.get(f"{BASE}/people/partner/{people['partner']}/links", headers=sa).json()["links"]
        assert {x["kind"] for x in links} == {"staff", "resident"}

    def test_resident_to_partner(self, sa, people):
        r = _move(sa, from_kind="resident", from_id=people["resident"], to_kind="partner", email=f"z-test-r2p-{TAG}@example.com",
                  temp_password="ResPw12345", partner_type="agency_caseworker")
        assert r.status_code == 201, r.text
        CREATED["par_partners"].append(r.json()["id"])
        assert db.re_residents.find_one({"id": people["resident"]})["linked_accounts"][0]["kind"] == "partner"
