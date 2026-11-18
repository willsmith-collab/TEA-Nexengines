# Access Matrix = one source of truth: catalog actions, person actions read/save (staff/partner/vendor/SA), role quick-fill, migration
import os
import uuid

import pytest
import requests
from dotenv import dotenv_values
from pymongo import MongoClient

FE = dotenv_values("/app/frontend/.env")
BE = dotenv_values("/app/backend/.env")
BASE_URL = (os.environ.get("REACT_APP_BACKEND_URL") or FE["REACT_APP_BACKEND_URL"]).rstrip("/")
API = f"{BASE_URL}/api"
db = MongoClient(BE["MONGO_URL"])[BE["DB_NAME"]]
TAG = uuid.uuid4().hex[:6]


@pytest.fixture(scope="module")
def H():
    r = requests.post(f"{API}/auth/sign-in", json={"identifier": "qa.sa@theexchangealliance.org", "pin": "246810"}, timeout=30)
    assert r.status_code == 200, r.text
    return {"Authorization": "Bearer " + r.json()["token"]}


@pytest.fixture(scope="module")
def staff(H):
    r = requests.post(f"{API}/console/users", headers=H, json={"name": f"TEST_OneSrc Staff {TAG}", "email": f"test_onesrc_{TAG}@test.local", "role": "staff",
                                                               "staff_permissions": ["case_manager"], "send_email": False}, timeout=30)
    assert r.status_code == 201, r.text
    uid = r.json()["user"]["id"]
    yield uid
    requests.delete(f"{API}/console/users/{uid}", headers=H, timeout=30)
    db.users.delete_one({"id": uid})
    db.sys_console_audit.delete_many({"target_id": uid})


@pytest.fixture(scope="module")
def staff2(H):
    r = requests.post(f"{API}/console/users", headers=H, json={"name": f"TEST_OneSrc Staff2 {TAG}", "email": f"test_onesrc2_{TAG}@test.local", "role": "staff",
                                                               "staff_permissions": [], "send_email": False}, timeout=30)
    assert r.status_code == 201, r.text
    uid = r.json()["user"]["id"]
    yield uid
    requests.delete(f"{API}/console/users/{uid}", headers=H, timeout=30)
    db.users.delete_one({"id": uid})
    db.sys_console_audit.delete_many({"target_id": uid})


@pytest.fixture(scope="module")
def partner(H):
    r = requests.post(f"{API}/console/partners", headers=H, json={"first_name": "TEST_OneSrc", "last_name": f"Partner{TAG}", "email": f"test_onesrc_p_{TAG}@test.local",
                                                                  "type": "volunteer_mentor"}, timeout=30)
    assert r.status_code == 201, r.text
    pid = r.json()["partner"]["id"]
    yield pid
    db.users.delete_one({"id": f"par-{pid}"})
    db.par_partners.delete_one({"id": pid})
    db.par_permissions.delete_many({"partner_id": pid})
    db.par_invite_tokens.delete_many({"partner_id": pid})
    db.sys_console_audit.delete_many({"target_id": pid})


class TestCatalog:
    def test_catalog_actions(self, H):
        r = requests.get(f"{API}/access/catalog", headers=H, timeout=30)
        assert r.status_code == 200
        a = r.json()["actions"]
        assert len(a["staff"]) == 25 and len(a["partner"]) == 13
        cards = {c["id"] for e in r.json()["engines"] for c in e["cards"]}
        for x in a["staff"] + a["partner"]:
            assert set(x) >= {"key", "label", "card"}
            assert x["card"] in cards, f"action {x['key']} home card {x['card']} not in catalog"

    def test_catalog_requires_sa(self):
        assert requests.get(f"{API}/access/catalog", timeout=30).status_code in (401, 403)


class TestPersonActions:
    def test_super_admin_actions_null(self, H):
        sa_id = db.users.find_one({"email": "qa.sa@theexchangealliance.org"}, {"id": 1})["id"]
        d = requests.get(f"{API}/access/person/staff/{sa_id}", headers=H, timeout=30).json()
        assert d["is_super_admin"] is True and d["actions"] is None and d["card_access"] is None
        r = requests.put(f"{API}/access/person/staff/{sa_id}", headers=H, json={"card_access": {}, "actions": []}, timeout=30)
        assert r.status_code == 422

    def test_vendor_actions_null(self, H):
        v = db.cv_vendors.find_one({}, {"id": 1})
        if not v:
            pytest.skip("no vendor")
        d = requests.get(f"{API}/access/person/vendor/{v['id']}", headers=H, timeout=30).json()
        assert d["actions"] is None

    def test_staff_get_actions(self, H, staff):
        d = requests.get(f"{API}/access/person/staff/{staff}", headers=H, timeout=30).json()
        assert d["actions"] == ["case_manager"]

    def test_staff_save_cards_and_actions(self, H, staff):
        body = {"card_access": {"cap_00": "edit", "cap_re_notes": "view"}, "actions": ["void_ncn", "move_money", "bogus_key"]}
        r = requests.put(f"{API}/access/person/staff/{staff}", headers=H, json=body, timeout=30)
        assert r.status_code == 200, r.text
        d = r.json()
        assert d["actions"] == ["move_money", "void_ncn"]
        assert d["card_access"] == {"cap_00": "edit", "cap_re_notes": "view"}
        u = db.users.find_one({"id": staff})
        assert sorted(u["staff_permissions"]) == ["move_money", "void_ncn"]
        g = requests.get(f"{API}/access/person/staff/{staff}", headers=H, timeout=30).json()
        assert g["actions"] == ["move_money", "void_ncn"] and g["card_access"]["cap_00"] == "edit"
        aud = list(db.sys_console_audit.find({"target_id": staff, "changes.card": {"$regex": "^action:"}}, {"_id": 0, "changes": 1}))
        keys = {a["changes"]["card"]: (a["changes"]["from"], a["changes"]["to"]) for a in aud}
        assert keys.get("action:case_manager") == ("on", "off")
        assert keys.get("action:void_ncn") == ("off", "on")

    def test_staff_omit_actions_untouched(self, H, staff):
        r = requests.put(f"{API}/access/person/staff/{staff}", headers=H, json={"card_access": {"cap_00": "view"}}, timeout=30)
        assert r.status_code == 200
        assert r.json()["actions"] == ["move_money", "void_ncn"]
        assert r.json()["card_access"] == {"cap_00": "view"}

    def test_staff_clear_actions(self, H, staff):
        r = requests.put(f"{API}/access/person/staff/{staff}", headers=H, json={"card_access": {"cap_00": "view"}, "actions": []}, timeout=30)
        assert r.json()["actions"] == []
        assert db.users.find_one({"id": staff})["staff_permissions"] == []

    def test_partner_get_and_save_actions(self, H, partner):
        d = requests.get(f"{API}/access/person/partner/{partner}", headers=H, timeout=30).json()
        assert isinstance(d["actions"], list) and "view_resident_profile" in d["actions"]  # volunteer_mentor default
        want = ["submit_referrals", "view_schedule"]
        r = requests.put(f"{API}/access/person/partner/{partner}", headers=H, json={"card_access": {"cap_par_03": "edit"}, "actions": want}, timeout=30)
        assert r.status_code == 200, r.text
        assert r.json()["actions"] == sorted(want)
        g = requests.get(f"{API}/access/person/partner/{partner}", headers=H, timeout=30).json()
        assert g["actions"] == sorted(want)
        rows = {o["key"]: o["granted"] for o in db.par_permissions.find({"partner_id": partner})}
        assert rows.get("submit_referrals") is True and rows.get("view_resident_profile") is False
        assert db.sys_console_audit.count_documents({"target_id": partner, "changes.card": "action:submit_referrals"}) == 1

    def test_partner_omit_actions_untouched(self, H, partner):
        r = requests.put(f"{API}/access/person/partner/{partner}", headers=H, json={"card_access": {"cap_par_03": "view"}}, timeout=30)
        assert r.json()["actions"] == ["submit_referrals", "view_schedule"]


class TestRolesQuickFill:
    def test_save_role_and_assign_copies(self, H, staff2):
        r = requests.post(f"{API}/access/roles", headers=H, json={"title": f"TEST_OneSrc Role {TAG}", "audience": "staff",
                                                                "card_access": {"cap_re_memos": "edit"}, "permissions": ["memo_ai_draft", "sms_view_log"]}, timeout=30)
        assert r.status_code == 201, r.text
        rid = r.json()["id"]
        try:
            assert r.json()["permissions"] == ["memo_ai_draft", "sms_view_log"]
            a = requests.post(f"{API}/roles/{rid}/assign", headers=H, json={"member_ids": [staff2]}, timeout=30)
            assert a.status_code == 200, a.text
            u = db.users.find_one({"id": staff2})
            assert u["role_id"] == rid and u["card_access"] == {"cap_re_memos": "edit"}
            assert u["staff_permissions"] == ["memo_ai_draft", "sms_view_log"]
            # live role permissions no longer apply: edit role perms, member keeps copied ones
            requests.patch(f"{API}/roles/{rid}", headers=H, json={"permissions": ["void_ncn"]}, timeout=30)
            d = requests.get(f"{API}/access/person/staff/{staff2}", headers=H, timeout=30).json()
            assert d["actions"] == ["memo_ai_draft", "sms_view_log"]
            # matrix change now owns it even with a role assigned
            p = requests.put(f"{API}/access/person/staff/{staff2}", headers=H, json={"card_access": {"cap_re_memos": "view"}, "actions": ["sms_view_log"]}, timeout=30)
            assert p.json()["actions"] == ["sms_view_log"]
        finally:
            requests.delete(f"{API}/roles/{rid}", headers=H, timeout=30)
            db.sys_console_audit.delete_many({"target_id": rid})


def test_migration_recorded():
    m = db.sys_migrations.find_one({"key": "access_one_source_v1"})
    assert m and isinstance(m.get("rows"), list)
