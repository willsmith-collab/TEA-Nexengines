# Access matrix (SA Controls) + server-side card access enforcement regression tests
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

HEATHER = "34b698b8-6cfc-4315-878b-fcc251d7c31c"
QA_SA_ID = "293dc85d-6327-46de-923c-db55950ff745"
QA_PARTNER = "327abddd-b35e-4ee8-b520-c01962ff7bc4"
TEMP_UID = "TEST_cardaccess_" + uuid.uuid4().hex[:8]
TEMP_EMAIL = f"{TEMP_UID.lower()}@test.local"


def sign_in(ident, pin):
    r = requests.post(f"{API}/auth/sign-in", json={"identifier": ident, "pin": pin}, timeout=30)
    assert r.status_code == 200, r.text
    return r.json()


def mint(uid, email):
    now = datetime.now(timezone.utc)
    return jwt.encode({"sub": uid, "email": email, "type": "access", "iat": int(now.timestamp()) - 5, "exp": now + timedelta(days=1)},
                      BE["JWT_SECRET"], algorithm="HS256")


@pytest.fixture(scope="module")
def sa():
    return {"Authorization": "Bearer " + sign_in("qa.sa@theexchangealliance.org", "246810")["token"]}


@pytest.fixture(scope="module")
def partner():
    d = sign_in("qa.partner@theexchangealliance.org", "123456")
    return {"Authorization": "Bearer " + d["token"]}, d


@pytest.fixture(scope="module")
def resident_id():
    return db.re_residents.find_one({"status": "active"}, {"id": 1})["id"]


@pytest.fixture(scope="module")
def temp_user():
    db.users.insert_one({"id": TEMP_UID, "email": TEMP_EMAIL, "name": "TEST Card Access", "role": "staff", "status": "active",
                         "staff_permissions": [], "card_access": {"cap_re_notes": "view"}, "created_at": datetime.now(timezone.utc).isoformat()})
    yield {"Authorization": "Bearer " + mint(TEMP_UID, TEMP_EMAIL)}
    db.users.delete_one({"id": TEMP_UID})
    db.sys_console_audit.delete_many({"actor.id": TEMP_UID})
    db.sys_console_audit.delete_many({"target_id": TEMP_UID})


def set_access(uid, access):
    db.users.update_one({"id": uid}, {"$set": {"card_access": access, "visible_cards": sorted(access)}})


# ---- Catalog / people / person
class TestCatalog:
    def test_catalog(self, sa):
        r = requests.get(f"{API}/access/catalog", headers=sa)
        assert r.status_code == 200
        d = r.json()
        ids = {e["id"] for e in d["engines"]}
        assert {"resident_engine", "finance_engine", "system_console"} <= ids
        cards = [c for e in d["engines"] for c in e["cards"]]
        notes = next(c for c in cards if c["id"] == "cap_re_notes")
        assert notes["sections"] == ["Case notes"]
        assert next(c for c in cards if c["id"] == "cap_re_sa")["sa_only"] is True
        assert "move_money" in d["perm_cards"]["staff"]

    def test_people(self, sa):
        d = requests.get(f"{API}/access/people", headers=sa).json()
        assert any(s["id"] == HEATHER for s in d["staff"])
        assert any(p["id"] == QA_PARTNER and p["type"] for p in d["partners"])
        assert isinstance(d["roles"], list)
        assert all(s["role"] != "partner_user" for s in d["staff"])

    def test_person(self, sa):
        d = requests.get(f"{API}/access/person/staff/{HEATHER}", headers=sa).json()
        assert isinstance(d["card_access"], dict) and d["card_access"]
        assert "last_changed" in d and d["is_super_admin"] is False

    def test_person_super_admin(self, sa):
        d = requests.get(f"{API}/access/person/staff/{QA_SA_ID}", headers=sa).json()
        assert d["is_super_admin"] is True and d["card_access"] is None

    def test_person_404(self, sa):
        assert requests.get(f"{API}/access/person/staff/nope-xyz", headers=sa).status_code == 404

    def test_migration_no_lost(self, sa):
        d = requests.get(f"{API}/access/migration", headers=sa).json()
        assert d["rows"]
        assert all(r["lost"] == [] for r in d["rows"])


# ---- Save / validation / audit
class TestSave:
    def test_save_persist_audit(self, sa, temp_user):
        before = db.sys_console_audit.count_documents({"action": "card_access_changed", "target_id": TEMP_UID})
        body = {"card_access": {"cap_re_notes": "edit", "cap_00": "view", "cap_fin_01": "view"}}
        r = requests.put(f"{API}/access/person/staff/{TEMP_UID}", headers=sa, json=body)
        assert r.status_code == 200, r.text
        d = r.json()
        assert d["changed"] == 3 and d["last_changed"]["by"]["id"] == QA_SA_ID
        g = requests.get(f"{API}/access/person/staff/{TEMP_UID}", headers=sa).json()
        assert g["card_access"] == body["card_access"] and g["last_changed"]["at"] == d["last_changed"]["at"]
        rows = list(db.sys_console_audit.find({"action": "card_access_changed", "target_id": TEMP_UID}, {"_id": 0}))
        assert len(rows) - before == 3
        ch = {x["changes"]["card"]: x["changes"] for x in rows}
        assert ch["cap_re_notes"]["from"] == "view" and ch["cap_re_notes"]["to"] == "edit"
        assert ch["cap_00"]["from"] == "none" and ch["cap_00"]["to"] == "view"
        u = db.users.find_one({"id": TEMP_UID})
        assert u["visible_cards"] == sorted(body["card_access"])

    def test_save_super_admin_422(self, sa):
        r = requests.put(f"{API}/access/person/staff/{QA_SA_ID}", headers=sa, json={"card_access": {"cap_00": "view"}})
        assert r.status_code == 422

    def test_invalid_level_422(self, sa, temp_user):
        assert requests.put(f"{API}/access/person/staff/{TEMP_UID}", headers=sa, json={"card_access": {"cap_00": "admin"}}).status_code == 422

    def test_unknown_card_422(self, sa, temp_user):
        r = requests.put(f"{API}/access/person/staff/{TEMP_UID}", headers=sa, json={"card_access": {"cap_nope": "view"}})
        assert r.status_code == 422 and "Unknown card" in r.text

    def test_partner_sa_only_422(self, sa):
        r = requests.put(f"{API}/access/person/partner/{QA_PARTNER}", headers=sa, json={"card_access": {"cap_00": "view", "cap_re_sa": "view"}})
        assert r.status_code == 422


# ---- Roles
class TestRoles:
    def test_save_role_and_dup(self, sa):
        title = "TEST_Role_" + uuid.uuid4().hex[:6]
        try:
            r = requests.post(f"{API}/access/roles", headers=sa, json={"title": title, "audience": "staff", "card_access": {"cap_00": "view", "cap_re_notes": "edit"}})
            assert r.status_code == 201, r.text
            doc = db.sys_roles.find_one({"title": title}, {"_id": 0})
            assert doc["card_access"] == {"cap_00": "view", "cap_re_notes": "edit"} and doc["cards"] == ["cap_00", "cap_re_notes"]
            r2 = requests.post(f"{API}/access/roles", headers=sa, json={"title": title.lower(), "audience": "staff", "card_access": {}})
            assert r2.status_code == 409
            assert any(x["title"] == title for x in requests.get(f"{API}/access/people", headers=sa).json()["roles"])
        finally:
            db.sys_roles.delete_many({"title": title})


# ---- Non-SA gating
class TestNonSA:
    @pytest.mark.parametrize("path", ["/access/catalog", "/access/people", f"/access/person/staff/{HEATHER}", "/access/migration"])
    def test_staff_403(self, temp_user, path):
        assert requests.get(f"{API}{path}", headers=temp_user).status_code == 403

    def test_roles_post_403(self, temp_user):
        assert requests.post(f"{API}/access/roles", headers=temp_user, json={"title": "TEST_x", "audience": "staff", "card_access": {}}).status_code == 403

    def test_me_staff(self, temp_user):
        r = requests.get(f"{API}/access/me", headers=temp_user)
        assert r.status_code == 200 and r.json()["is_super_admin"] is False and isinstance(r.json()["card_access"], dict)

    def test_me_partner_403(self, partner):
        assert requests.get(f"{API}/access/me", headers=partner[0]).status_code == 403


# ---- Enforcement
class TestEnforce:
    def test_notes_view_only(self, temp_user, resident_id):
        set_access(TEMP_UID, {"cap_re_notes": "view"})
        assert requests.get(f"{API}/re/case-notes", headers=temp_user, params={"resident_id": resident_id}).status_code == 200
        n0 = db.sys_console_audit.count_documents({"action": "card_access_denied", "actor.id": TEMP_UID})
        r = requests.post(f"{API}/re/case-notes", headers=temp_user, json={})
        assert r.status_code == 403 and r.json()["detail"] == "Read only on this card"
        row = db.sys_console_audit.find_one({"action": "card_access_denied", "actor.id": TEMP_UID}, sort=[("at", -1)])
        assert db.sys_console_audit.count_documents({"action": "card_access_denied", "actor.id": TEMP_UID}) == n0 + 1
        assert row["changes"]["read_only"] is True and row["changes"]["method"] == "POST"

    def test_notes_edit_passes(self, temp_user):
        set_access(TEMP_UID, {"cap_re_notes": "edit"})
        r = requests.post(f"{API}/re/case-notes", headers=temp_user, json={})
        assert r.status_code == 422, r.text

    def test_finance_view_only(self, temp_user):
        set_access(TEMP_UID, {"cap_fin_01": "view", "cap_fin_res_actions": "view", "cap_fin_04": "view"})
        assert requests.get(f"{API}/fin/residents", headers=temp_user).status_code == 200
        for m, path in [("post", "/fin/flow/txn/nope/void"), ("patch", "/fin/penalties/nope/void"), ("post", "/fin/flow/txn/nope/move")]:
            r = getattr(requests, m)(f"{API}{path}", headers=temp_user, json={})
            assert r.status_code == 403 and r.json()["detail"] == "Read only on this card", (path, r.status_code, r.text)

    def test_no_card(self, temp_user, resident_id):
        set_access(TEMP_UID, {"cap_fin_01": "view"})
        r = requests.get(f"{API}/re/case-notes", headers=temp_user, params={"resident_id": resident_id})
        assert r.status_code == 403 and r.json()["detail"] == "You don't have access to this card"
        r = requests.get(f"{API}/problems", headers=temp_user)
        assert r.status_code == 403
        row = db.sys_console_audit.find_one({"action": "card_access_denied", "actor.id": TEMP_UID}, sort=[("at", -1)])
        assert row["changes"]["read_only"] is False

    def test_empty_access_all_denied(self, temp_user):
        set_access(TEMP_UID, {})
        assert requests.get(f"{API}/fin/residents", headers=temp_user).status_code == 403


# ---- Super admin regressions
class TestSARegression:
    @pytest.mark.parametrize("path", ["/problems", "/fin/residents", "/auth/me", "/re/case-notes"])
    def test_sa_reads(self, sa, path, resident_id):
        r = requests.get(f"{API}{path}", headers=sa, params={"resident_id": resident_id})
        assert r.status_code == 200, (path, r.text[:200])


# ---- Partner
class TestPartner:
    def test_partner_me_matches(self, partner, sa):
        h, d = partner
        me = requests.get(f"{API}/auth/me", headers=h).json()
        u = me.get("user", me)
        assert isinstance(u.get("card_access"), dict)
        assert not (set(u["card_access"]) & {"cap_re_sa", "cap_10", "cap_11", "cap_sms", "cap_fin_17"})
        p = requests.get(f"{API}/access/person/partner/{QA_PARTNER}", headers=sa).json()
        assert p["card_access"] == u["card_access"]
        assert sorted(u["visible_cards"]) == sorted(u["card_access"])

    def test_partner_edit_still_scoped(self, partner, sa, resident_id):
        h, _ = partner
        orig = requests.get(f"{API}/access/person/partner/{QA_PARTNER}", headers=sa).json()["card_access"]
        doc = db.users.find_one({"id": f"par-{QA_PARTNER}"}, {"_id": 0, "card_access_updated": 1})
        try:
            new = {**orig, "cap_00": "edit", "cap_re_notes": "edit"}
            assert requests.put(f"{API}/access/person/partner/{QA_PARTNER}", headers=sa, json={"card_access": new}).status_code == 200
            me = requests.get(f"{API}/auth/me", headers=h).json()
            assert me.get("user", me)["card_access"]["cap_re_notes"] == "edit"
            r = requests.get(f"{API}/re/residents/{resident_id}", headers=h)
            assert r.status_code in (403, 404), r.status_code
            r = requests.get(f"{API}/re/case-notes", headers=h, params={"resident_id": resident_id})
            assert r.status_code in (403, 404), r.status_code
        finally:
            requests.put(f"{API}/access/person/partner/{QA_PARTNER}", headers=sa, json={"card_access": orig})
            db.users.update_one({"id": f"par-{QA_PARTNER}"}, {"$set": {"card_access_updated": doc.get("card_access_updated")}})
            db.sys_console_audit.delete_many({"action": "card_access_changed", "target_id": QA_PARTNER, "actor.id": QA_SA_ID,
                                              "changes.card": {"$in": ["cap_00", "cap_re_notes"]}, "at": {"$gt": (datetime.now(timezone.utc) - timedelta(minutes=2)).isoformat()}})
