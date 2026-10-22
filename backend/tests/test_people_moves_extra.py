# People moves — extra edge cases (iteration 166): links perms, wrong-audience role, audit, transitive links, partner-role assignment
import os, uuid, random
import pytest, requests
from pymongo import MongoClient
from dotenv import load_dotenv

load_dotenv("/app/frontend/.env")
load_dotenv("/app/backend/.env")
BASE = os.environ["REACT_APP_BACKEND_URL"].rstrip("/") + "/api"
db = MongoClient(os.environ["MONGO_URL"])[os.environ["DB_NAME"]]
TAG = uuid.uuid4().hex[:6]
C = {"users": [], "par_partners": [], "re_residents": [], "roles": []}


def _phone():
    while True:
        ph = "+1843" + str(random.randint(5550000, 5559999))
        if not db.re_residents.find_one({"status": "active", "mobile_phone_last4": ph[-4:]}):
            return ph


def _tok(r):
    j = r.json()
    return j.get("access_token") or j.get("token")


@pytest.fixture(scope="module")
def sa():
    r = requests.post(f"{BASE}/auth/login", json={"email": "qa.sa@theexchangealliance.org", "password": "QaSuper2026!x"})
    assert r.status_code == 200, r.text
    return {"Authorization": f"Bearer {_tok(r)}"}


@pytest.fixture(scope="module")
def ctx(sa):
    em = f"z-test-x-staff-{TAG}@example.com"
    r = requests.post(f"{BASE}/admin/users", headers=sa, json={"email": em, "name": f"Z-TEST XStaff{TAG}", "password": "ZtestPass123!"})
    assert r.status_code in (200, 201), r.text
    sid = db.users.find_one({"email": em})["id"]
    C["users"].append(sid)
    pr = requests.post(f"{BASE}/roles", headers=sa, json={"title": f"Z-TEST PRole {TAG}", "audience": "partner", "permissions": []})
    sr = requests.post(f"{BASE}/roles", headers=sa, json={"title": f"Z-TEST SRole {TAG}", "audience": "staff", "permissions": []})
    assert pr.status_code in (200, 201) and sr.status_code in (200, 201), pr.text + sr.text
    C["roles"] += [pr.json()["id"], sr.json()["id"]]
    yield {"staff": sid, "email": em, "prole": pr.json()["id"], "srole": sr.json()["id"]}
    ids = [i for k, v in C.items() if k != "roles" for i in v]
    for k in ("users", "par_partners", "re_residents"):
        db[k].delete_many({"id": {"$in": C[k]}})
    for rid in C["roles"]:
        requests.delete(f"{BASE}/roles/{rid}", headers=sa)
    db.sys_roles.delete_many({"id": {"$in": C["roles"]}})
    db.sys_audit.delete_many({"$or": [{"from.id": {"$in": ids}}, {"to.id": {"$in": ids}}, {"target_id": {"$in": ids + C["roles"]}}]})


def _move(h, **kw):
    return requests.post(f"{BASE}/people/move", headers=h, json=kw)


def test_links_requires_permission(ctx):
    h = {"Authorization": f"Bearer {_tok(requests.post(f'{BASE}/auth/login', json={'email': ctx['email'], 'password': 'ZtestPass123!'}))}"}
    r = requests.get(f"{BASE}/people/staff/{ctx['staff']}/links", headers=h)
    assert r.status_code == 403, f"non-perm staff can read /links (PII): {r.status_code}"


def test_links_unauth_401(ctx):
    assert requests.get(f"{BASE}/people/staff/{ctx['staff']}/links").status_code in (401, 403)


def test_wrong_audience_role_404(sa, ctx):
    r = _move(sa, from_kind="staff", from_id=ctx["staff"], to_kind="partner", temp_password="LongEnough1", partner_type="org_ambassador", role_id=ctx["srole"])
    assert r.status_code == 404


def test_staff_to_partner_with_partner_role_and_audit(sa, ctx):
    r = _move(sa, from_kind="staff", from_id=ctx["staff"], to_kind="partner", temp_password="LongEnough1", partner_type="org_ambassador", role_id=ctx["prole"])
    assert r.status_code == 201, r.text
    nid = r.json()["id"]; C["par_partners"].append(nid)
    p = db.par_partners.find_one({"id": nid})
    assert p["role_id"] == ctx["prole"] and p["type"] == "org_ambassador" and p["email"] == ctx["email"]
    a = db.sys_audit.find_one({"action": "person_moved", "to.id": nid})
    assert a and a["from"] == {"kind": "staff", "id": ctx["staff"]}
    # roles board sees partner in role
    rb = requests.get(f"{BASE}/roles", headers=sa).json()
    assert any(x["id"] == nid and x.get("role_id") == ctx["prole"] for x in rb["people"]["partner"])
    ctx["partner"] = nid


def test_staff_to_resident_pin(sa, ctx):
    ph = _phone()
    r = _move(sa, from_kind="staff", from_id=ctx["staff"], to_kind="resident", phone=ph, pin="246810")
    assert r.status_code == 201, r.text
    nid = r.json()["id"]; C["re_residents"].append(nid)
    res = db.re_residents.find_one({"id": nid})
    assert res["pin_hash"].startswith("$2b$") and res["email"] == ctx["email"]
    lr = requests.post(f"{BASE}/lp/auth/login-pin", json={"identifier": ph, "pin": "246810"})
    assert lr.status_code == 200, lr.text
    ctx["resident"] = nid


def test_transitive_duplicate_blocked(sa, ctx):
    """Staff already has partner+resident. Moving the linked partner to resident should be blocked (same person)."""
    r = _move(sa, from_kind="partner", from_id=ctx["partner"], to_kind="resident", phone=_phone(), pin="135790")
    if r.status_code == 201:
        C["re_residents"].append(r.json()["id"])
    assert r.status_code == 409, f"second resident record created for same person via partner: {r.status_code}"


def test_bulk_assign_unassign(sa, ctx):
    ids = []
    for i in range(3):
        em = f"z-test-bulk{i}-{TAG}@example.com"
        requests.post(f"{BASE}/admin/users", headers=sa, json={"email": em, "name": f"Z-TEST Bulk{i}", "password": "ZtestPass123!"})
        ids.append(db.users.find_one({"email": em})["id"]); C["users"].append(ids[-1])
    r = requests.post(f"{BASE}/roles/{ctx['srole']}/assign", headers=sa, json={"member_ids": ids})
    assert r.status_code == 200 and r.json()["assigned"] == 3
    assert db.users.count_documents({"id": {"$in": ids}, "role_id": ctx["srole"]}) == 3
    r = requests.post(f"{BASE}/roles/{ctx['srole']}/unassign", headers=sa, json={"member_ids": ids})
    assert r.status_code == 200
    assert db.users.count_documents({"id": {"$in": ids}, "role_id": ctx["srole"]}) == 0
