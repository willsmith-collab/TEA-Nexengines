# People "one place at a time": roster fold/clash, keep-one, move retires source, retire_past_moves idempotency
import os
import uuid
from datetime import datetime, timezone

import pytest
import requests
from dotenv import load_dotenv
from pymongo import MongoClient

load_dotenv("/app/frontend/.env")
load_dotenv("/app/backend/.env")
BASE_URL = os.environ["REACT_APP_BACKEND_URL"].rstrip("/")
db = MongoClient(os.environ["MONGO_URL"])[os.environ["DB_NAME"]]
NOW = datetime.now(timezone.utc).isoformat()
TAG = uuid.uuid4().hex[:8]

WILL_SA = "b498275a-d986-4f4f-8a22-c0ebdf4d4766"  # William O. Smith super_admin (will.smith@hoh2life.com)
WILL_SA2 = "c43d67f2-541c-4e14-a861-73f9eccd7587"  # will.s@ (linked PMC partner)
WILL_PMC = "1c1c07dd-9f55-4117-af5a-4ba9b76cabd6"
HEATHER_STAFF, HEATHER_PMC = "27026dd8-6d66-47c8-8fd3-f956b62dfee6", "5cc57601-d86e-4ddd-b7b3-0a11c8b572e5"
ANDREW_STAFF, ANDREW_PMC = "073dc3c9-1f35-4593-82c6-c030ea0b349d", "88a40d67-993c-4893-9537-c29488fd6164"
TIM = "efb77a12-5cc5-4d79-9890-1775392ffd4b"

CREATED = {"users": [], "par_partners": [], "re_residents": []}


@pytest.fixture(scope="module")
def s():
    x = requests.Session()
    r = x.post(f"{BASE_URL}/api/auth/sign-in", json={"identifier": "qa.sa@theexchangealliance.org", "pin": "246810"})
    if r.status_code != 200:
        pytest.skip(f"sign-in failed {r.status_code} {r.text[:200]}")
    tok = r.json().get("token") or r.json().get("access_token")
    x.headers.update({"Authorization": f"Bearer {tok}"})
    x.me = r.json().get("user", {})
    return x


@pytest.fixture(scope="module", autouse=True)
def cleanup():
    yield
    for coll, ids in CREATED.items():
        if ids:
            db[coll].delete_many({"id": {"$in": ids}})
    all_ids = [i for v in CREATED.values() for i in v]
    db.users.delete_many({"partner_id": {"$in": all_ids}, "role": "partner_user", "email": {"$regex": "^test_"}})
    db.people_log.delete_many({"person_id": {"$in": all_ids}})
    db.doc_requests.delete_many({"person_id": {"$in": all_ids}})
    db.sys_audit.delete_many({"action": "person_moved", "$or": [{"from.id": {"$in": all_ids}}, {"to.id": {"$in": all_ids}}]})


def mk_staff(email, role="staff", name=None):
    i = f"test-op-staff-{uuid.uuid4().hex[:10]}"
    db.users.insert_one({"id": i, "email": email, "name": name or f"TEST_OP Staff {TAG}", "role": role, "status": "active",
                         "staff_permissions": [], "created_at": NOW})
    CREATED["users"].append(i)
    return i


def mk_partner(email, ptype="volunteer_mentor", links=None):
    i = f"test-op-partner-{uuid.uuid4().hex[:10]}"
    db.par_partners.insert_one({"id": i, "first_name": "TEST_OP", "last_name": f"Partner {TAG}", "email": email, "type": ptype,
                                "organization": "TEST Org", "status": "active", "created_at": NOW, "linked_accounts": links or []})
    CREATED["par_partners"].append(i)
    return i


def roster(s, **p):
    r = s.get(f"{BASE_URL}/api/people", params=p)
    assert r.status_code == 200, r.text
    return r.json()["people"]


# --- Roster: PMC fold + clashes
class TestRoster:
    def test_pmc_partner_rows_hidden_and_linked(self, s):
        rows = roster(s)
        keys = {(p["kind"], p["id"]) for p in rows}
        for pmc in (WILL_PMC, HEATHER_PMC, ANDREW_PMC):
            assert ("partner", pmc) not in keys, f"PMC partner {pmc} listed separately"
        by = {(p["kind"], p["id"]): p for p in rows}
        for st, pmc in ((WILL_SA2, WILL_PMC), (HEATHER_STAFF, HEATHER_PMC), (ANDREW_STAFF, ANDREW_PMC)):
            row = by.get(("staff", st))
            assert row, f"staff {st} missing"
            assert any(l["id"] == pmc and l["kind"] == "partner" and l["label"] == "PMC partner record" for l in row.get("linked", [])), row
            assert not row.get("also_in"), f"PMC staff {st} wrongly flagged: {row.get('also_in')}"
        assert "_links" not in rows[0]

    def test_pastor_tim_flagged(self, s):
        by = {(p["kind"], p["id"]): p for p in roster(s)}
        tim = by.get(("partner", TIM))
        assert tim and any(o["id"] == WILL_SA for o in tim.get("also_in", [])), tim
        will = by.get(("staff", WILL_SA))
        assert will and any(o["id"] == TIM for o in will.get("also_in", [])), will

    def test_pmc_partner_detail_reachable(self, s):
        r = s.get(f"{BASE_URL}/api/people/partner/{WILL_PMC}")
        assert r.status_code == 200 and r.json()["person"]["id"] == WILL_PMC

    def test_partner_desk_shadow_ignored_and_case_insensitive(self, s):
        em = f"test_op_{TAG}@example.com"
        st = mk_staff(em.upper())
        pa = mk_partner(em)
        sh1 = mk_staff(f"test_op_shadow_{TAG}@partner.desk")
        sh2 = mk_partner(f"test_op_shadow_{TAG}@partner.desk")
        by = {(p["kind"], p["id"]): p for p in roster(s, q="TEST_OP")}
        assert any(o["id"] == pa for o in by[("staff", st)].get("also_in", []))
        assert any(o["id"] == st for o in by[("partner", pa)].get("also_in", []))
        assert not by[("staff", sh1)].get("also_in") and not by[("partner", sh2)].get("also_in")

    def test_linked_accounts_clash(self, s):
        st = mk_staff(f"test_op_la1_{TAG}@example.com")
        pa = mk_partner(f"test_op_la2_{TAG}@example.com", links=[{"kind": "staff", "id": st}])
        by = {(p["kind"], p["id"]): p for p in roster(s, q="TEST_OP")}
        assert any(o["id"] == pa for o in by[("staff", st)].get("also_in", []))


# --- Keep-one
class TestKeepOne:
    def test_keep_partner_archives_staff(self, s):
        em = f"test_op_keep_{TAG}@example.com"
        st, pa = mk_staff(em), mk_partner(em)
        db.doc_requests.insert_one({"id": f"test-op-doc-{TAG}", "person_type": "staff", "person_id": st, "status": "pending"})
        r = s.post(f"{BASE_URL}/api/people/keep-one", json={"kind": "partner", "id": pa})
        assert r.status_code == 200, r.text
        d = r.json()
        assert d["kept"]["id"] == pa and [x["id"] for x in d["archived"]] == [st]
        u = db.users.find_one({"id": st})
        assert u["status"] == "disabled" and u.get("moved_out_at")
        assert db.par_partners.find_one({"id": pa})["status"] == "active"
        assert db.doc_requests.find_one({"id": f"test-op-doc-{TAG}"})["status"] == "voided"
        assert db.people_log.find_one({"person_id": st, "action": "archived"})
        db.doc_requests.delete_one({"id": f"test-op-doc-{TAG}"})
        active = {(p["kind"], p["id"]): p for p in roster(s, q="TEST_OP")}
        assert ("staff", st) not in active and not active[("partner", pa)].get("also_in")
        # second time -> 404
        r2 = s.post(f"{BASE_URL}/api/people/keep-one", json={"kind": "partner", "id": pa})
        assert r2.status_code == 404

    def test_keep_staff_archives_partner_and_logins(self, s):
        em = f"test_op_keep2_{TAG}@example.com"
        st, pa = mk_staff(em), mk_partner(em)
        lid = f"test-op-pu-{TAG}"
        db.users.insert_one({"id": lid, "email": f"test_op_pu_{TAG}@partner.desk", "role": "partner_user", "partner_id": pa, "status": "active", "name": "TEST_OP PU"})
        CREATED["users"].append(lid)
        r = s.post(f"{BASE_URL}/api/people/keep-one", json={"kind": "staff", "id": st})
        assert r.status_code == 200, r.text
        assert db.par_partners.find_one({"id": pa})["status"] == "inactive"
        assert db.users.find_one({"id": lid})["status"] == "disabled"
        assert db.users.find_one({"id": st})["status"] == "active"

    def test_keep_would_archive_super_admin_403(self, s):
        em = f"test_op_sa_{TAG}@example.com"
        st, pa = mk_staff(em, role="super_admin"), mk_partner(em)
        r = s.post(f"{BASE_URL}/api/people/keep-one", json={"kind": "partner", "id": pa})
        assert r.status_code == 403, r.text
        assert db.users.find_one({"id": st})["status"] == "active"

    def test_keep_would_archive_self_403(self, s):
        me = s.me.get("id") or db.users.find_one({"email": "qa.sa@theexchangealliance.org"})["id"]
        pa = mk_partner("qa.sa@theexchangealliance.org")
        r = s.post(f"{BASE_URL}/api/people/keep-one", json={"kind": "partner", "id": pa})
        assert r.status_code == 403, r.text
        assert db.users.find_one({"id": me}).get("status") != "disabled"

    def test_keep_not_in_cluster_404(self, s):
        pa = mk_partner(f"test_op_solo_{TAG}@example.com")
        r = s.post(f"{BASE_URL}/api/people/keep-one", json={"kind": "partner", "id": pa})
        assert r.status_code == 404


# --- Move retires source
class TestMove:
    def test_staff_to_partner_retires_staff(self, s):
        st = mk_staff(f"test_op_mv_{TAG}@example.com", name=f"TEST_OP Mover{TAG}")
        r = s.post(f"{BASE_URL}/api/people/move", json={"from_kind": "staff", "from_id": st, "to_kind": "partner", "partner_type": "volunteer_mentor"})
        assert r.status_code == 201, r.text
        nid = r.json()["id"]
        CREATED["par_partners"].append(nid)
        u = db.users.find_one({"id": st})
        assert u["status"] == "disabled" and u.get("moved_out_at")
        a = db.sys_audit.find_one({"action": "person_moved", "from.id": st})
        assert a and a.get("source_retired_at")
        p = db.par_partners.find_one({"id": nid})
        assert p["status"] == "active" and {"kind": "staff", "id": st} in p["linked_accounts"]
        TestMove.mv = (st, nid)

    def test_move_back_to_retired_kind(self, s):
        st, pid = TestMove.mv
        r = s.post(f"{BASE_URL}/api/people/move", json={"from_kind": "partner", "from_id": pid, "to_kind": "staff"})
        print("move back status", r.status_code, r.text[:200])
        if r.status_code == 201:
            CREATED["users"].append(r.json()["id"])
        # link check must be passed; a 409 about 'linked staff record' would be a regression
        assert "already have an active linked" not in r.text
        assert r.status_code == 201, f"Move back blocked: {r.status_code} {r.text}"

    def test_active_resident_409(self, s):
        rid = f"test-op-res-{TAG}"
        db.re_residents.insert_one({"id": rid, "first_name": "TEST_OP", "last_name": "Res", "status": "active", "is_test": True})
        CREATED["re_residents"].append(rid)
        r = s.post(f"{BASE_URL}/api/people/move", json={"from_kind": "resident", "from_id": rid, "to_kind": "partner", "partner_type": "volunteer_mentor", "email": f"test_op_r_{TAG}@example.com"})
        assert r.status_code == 409 and "Archive them as a resident first" in r.json()["detail"]

    def test_super_admin_staff_403(self, s):
        st = mk_staff(f"test_op_mvsa_{TAG}@example.com", role="super_admin")
        r = s.post(f"{BASE_URL}/api/people/move", json={"from_kind": "staff", "from_id": st, "to_kind": "partner", "partner_type": "volunteer_mentor"})
        assert r.status_code == 403
        assert db.users.find_one({"id": st})["status"] == "active"


# --- Catch-up
class TestCatchUp:
    def test_retire_past_moves_function(self):
        import asyncio
        import sys
        sys.path.insert(0, "/app/backend")
        from motor.motor_asyncio import AsyncIOMotorClient
        from people_moves import retire_past_moves
        st = mk_staff(f"test_op_cu_{TAG}@example.com")
        pa = mk_partner(f"test_op_cu2_{TAG}@example.com")
        db.sys_audit.insert_one({"id": f"test-op-aud-{TAG}", "action": "person_moved", "from": {"kind": "staff", "id": st}, "to": {"kind": "partner", "id": pa}, "at": NOW + TAG})

        async def run():
            c = AsyncIOMotorClient(os.environ["MONGO_URL"])
            return await retire_past_moves(c[os.environ["DB_NAME"]])
        n1 = asyncio.get_event_loop().run_until_complete(run()) if False else asyncio.run(run())
        assert n1 == 1
        assert db.users.find_one({"id": st})["status"] == "disabled"
        assert db.sys_audit.find_one({"id": f"test-op-aud-{TAG}"}).get("source_retired_at")
        assert asyncio.run(run()) == 0
        db.sys_audit.delete_one({"id": f"test-op-aud-{TAG}"})
