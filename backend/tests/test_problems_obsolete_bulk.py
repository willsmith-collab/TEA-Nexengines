# Problems Inbox · Bulk Mark obsolete — POST /api/problems/obsolete/bulk (validation, cleared/skipped, totals, per-item docs+audit, permissions) + Resident Actions migrate_order
import hashlib
import os
import sys
from datetime import datetime, timedelta, timezone

import pymongo
import pytest
import requests

sys.path.insert(0, "/app/backend")

BASE_URL = os.environ.get("REACT_APP_BACKEND_URL").rstrip("/")
API = f"{BASE_URL}/api"
mdb = pymongo.MongoClient(os.environ["MONGO_URL"])[os.environ["DB_NAME"]]
NO_PIN = "no_pin:test-video-qa-0001"
AGR = "agreement_unsigned:test-video-qa-0001"
STAFF_NO = "test_pobb_staff_no@example.com"
STAFF_OK = "test_pobb_staff_ok@example.com"


def _sign(ident, pin):
    r = requests.post(f"{API}/auth/sign-in", json={"identifier": ident, "pin": pin})
    if r.status_code != 200:
        pytest.skip(f"sign-in {ident} failed {r.status_code}")
    s = requests.Session()
    s.headers["Authorization"] = f"Bearer {r.json().get('token') or r.json().get('access_token')}"
    return s


def _probs(s):
    r = s.get(f"{API}/problems")
    assert r.status_code == 200
    return r.json()


def _restore_all(s):
    for d in mdb.sys_problem_obsolete.find({"status": "cleared", "reason": {"$ne": "test account"}}, {"key": 1}):  # keep test-account audit records
        s.post(f"{API}/problems/obsolete/restore", json={"key": d["key"]})


@pytest.fixture(scope="module")
def sa():
    s = _sign("qa.sa@theexchangealliance.org", "246810")
    _restore_all(s)
    yield s
    _restore_all(s)


def _mk_staff(sa, email, perms):
    mdb.users.delete_many({"email": email})
    r = sa.post(f"{API}/console/users", json={"name": f"TEST {email.split('@')[0]}", "email": email, "role": "staff", "staff_permissions": perms, "send_email": False})
    assert r.status_code in (200, 201), r.text[:300]
    ts = datetime.now(timezone.utc)
    mdb.auth_pin_codes.update_one({"email": email}, {"$set": {"code_hash": hashlib.sha256(b"123456").hexdigest(), "tries": 0, "sent_at": (ts - timedelta(minutes=5)).isoformat(),
                                                              "expires_at": (ts + timedelta(minutes=10)).isoformat()}}, upsert=True)
    v = requests.post(f"{API}/auth/pin-code/verify", json={"email": email, "code": "123456", "pin": "135790"})
    assert v.status_code == 200, v.text[:300]
    return _sign(email, "135790")


@pytest.fixture(scope="module")
def staff_no(sa):
    s = _mk_staff(sa, STAFF_NO, ["case_manager"])
    yield s
    mdb.users.delete_many({"email": STAFF_NO}); mdb.auth_pin_codes.delete_many({"email": STAFF_NO})


@pytest.fixture(scope="module")
def staff_ok(sa):
    s = _mk_staff(sa, STAFF_OK, ["problems_obsolete"])
    yield s
    mdb.users.delete_many({"email": STAFF_OK}); mdb.auth_pin_codes.delete_many({"email": STAFF_OK})


class TestBulkValidation:
    @pytest.mark.parametrize("reason", ["abc", "     ", "12345 6789", "a b c d"])
    def test_short_reason(self, sa, reason):
        r = sa.post(f"{API}/problems/obsolete/bulk", json={"problem_ids": [NO_PIN], "reason": reason})
        assert r.status_code == 422, r.text
        assert mdb.sys_problem_obsolete.count_documents({"status": "cleared", "reason": {"$ne": "test account"}}) == 0

    def test_too_long(self, sa):
        assert sa.post(f"{API}/problems/obsolete/bulk", json={"problem_ids": [NO_PIN], "reason": "a" * 501}).status_code == 422

    def test_empty_list(self, sa):
        assert sa.post(f"{API}/problems/obsolete/bulk", json={"problem_ids": [], "reason": "old portal record"}).status_code == 422


class TestBulkFlow:
    def test_bulk_clear_skip_and_restore(self, sa, staff_ok):
        before = _probs(sa)
        assert any(p["id"] == NO_PIN for p in before["problems"]) and any(p["id"] == AGR for p in before["problems"])
        a0 = {e["id"] for e in sa.get(f"{API}/console/audit", params={"kind": "problem_obsolete", "limit": 200}).json()["entries"]}
        r = sa.post(f"{API}/problems/obsolete/bulk", json={"problem_ids": [NO_PIN, AGR, "no_pin:does-not-exist", NO_PIN], "reason": " TEST bulk old records "})
        assert r.status_code == 200, r.text
        d = r.json()
        assert d["cleared"] == [NO_PIN, AGR], d
        assert len(d["skipped"]) == 1 and d["skipped"][0]["problem_id"] == "no_pin:does-not-exist" and d["skipped"][0]["detail"]
        after = _probs(sa)
        assert after["total"] == before["total"] - 2
        assert after["counts"].get("no_pin", 0) == before["counts"]["no_pin"] - 1
        assert after["counts"].get("agreement_unsigned", 0) == before["counts"]["agreement_unsigned"] - 1
        ckeys = {c["problem_id"]: c for c in after["cleared"]}
        assert NO_PIN in ckeys and AGR in ckeys
        for pid in (NO_PIN, AGR):
            assert ckeys[pid]["reason"] == "TEST bulk old records"
        assert mdb.sys_problem_obsolete.count_documents({"status": "cleared", "reason": {"$ne": "test account"}}) == 2
        ents = [e for e in sa.get(f"{API}/console/audit", params={"kind": "problem_obsolete", "limit": 200}).json()["entries"] if e["id"] not in a0]
        mk = [e for e in ents if e["action"] == "mark_obsolete"]
        assert {e["target_id"] for e in mk} == {ckeys[NO_PIN]["key"], ckeys[AGR]["key"]}, ents
        assert all(e["changes"].get("reason") == "TEST bulk old records" for e in mk)
        # same admin re-bulk: idempotent, no new docs/audit
        r2 = sa.post(f"{API}/problems/obsolete/bulk", json={"problem_ids": [NO_PIN, AGR], "reason": "TEST bulk again"})
        assert r2.status_code == 200
        print("re-bulk same admin:", r2.json())
        assert mdb.sys_problem_obsolete.count_documents({"status": "cleared", "reason": {"$ne": "test account"}}) == 2
        assert mdb.sys_problem_obsolete.find_one({"key": NO_PIN})["reason"] == "TEST bulk old records"
        # different admin: already cleared -> skipped with 409 detail
        r3 = staff_ok.post(f"{API}/problems/obsolete/bulk", json={"problem_ids": [NO_PIN], "reason": "TEST other admin"})
        assert r3.status_code == 200 and r3.json()["cleared"] == [] and "Already cleared" in r3.json()["skipped"][0]["detail"], r3.text
        ents2 = [e for e in sa.get(f"{API}/console/audit", params={"kind": "problem_obsolete", "limit": 200}).json()["entries"] if e["id"] not in a0]
        assert len([e for e in ents2 if e["action"] == "mark_obsolete"]) == 2
        # restore each
        for c in (ckeys[NO_PIN], ckeys[AGR]):
            rr = sa.post(f"{API}/problems/obsolete/restore", json={"key": c["key"]})
            assert rr.status_code == 200 and rr.json()["still_open"] is True
        back = _probs(sa)
        assert back["total"] == before["total"] and not [c for c in back["cleared"] if c.get("reason") != "test account"]


class TestBulkPermissions:
    def test_partner_forbidden(self, partner_s):
        r = partner_s.post(f"{API}/problems/obsolete/bulk", json={"problem_ids": [NO_PIN], "reason": "old portal record"})
        assert r.status_code == 403

    def test_staff_without_perm(self, staff_no):
        r = staff_no.post(f"{API}/problems/obsolete/bulk", json={"problem_ids": [NO_PIN], "reason": "old portal record"})
        assert r.status_code == 403

    def test_staff_with_perm(self, staff_ok, sa):
        r = staff_ok.post(f"{API}/problems/obsolete/bulk", json={"problem_ids": [NO_PIN], "reason": "TEST staff bulk"})
        assert r.status_code == 200 and r.json()["cleared"] == [NO_PIN], r.text
        assert staff_ok.post(f"{API}/problems/obsolete/restore", json={"key": NO_PIN}).status_code == 200

    def test_unauth(self):
        assert requests.post(f"{API}/problems/obsolete/bulk", json={"problem_ids": [NO_PIN], "reason": "old portal record"}).status_code in (401, 403)


@pytest.fixture(scope="module")
def partner_s():
    return _sign("qa.partner@theexchangealliance.org", "123456")


class TestMigrateOrder:
    WILL = ["cap_18", "cap_04", "cap_25", "cap_fin_15", "cap_fin_16", "cap_fin_07", "cap_fin_06", "cap_fin_05", "cap_fin_09", "cap_fin_10", "cap_fin_12", "cap_fin_08", "cap_fin_13", "cap_fin_14", "cap_fin_17", "cap_19"]

    def test_insert_before_anchor(self):
        from nex_os import migrate_order
        out = migrate_order(list(self.WILL))
        assert out.index("cap_fin_res_actions") == out.index("cap_fin_05") - 1 and len(out) == len(self.WILL) + 1

    def test_children_replaced(self):
        from nex_os import migrate_order
        out = migrate_order(["cap_18", "cap_fin_02", "cap_fin_01", "cap_fin_05"])
        assert out == ["cap_18", "cap_fin_res_actions", "cap_fin_05"]

    def test_already_has_folder_untouched(self):
        from nex_os import migrate_order
        o = ["cap_fin_05", "cap_fin_res_actions"]
        assert migrate_order(o) == o

    def test_william_doc_readonly(self):
        d = mdb.nex_user_layouts.find_one({"user_id": "c43d67f2-541c-4e14-a861-73f9eccd7587"}, {"_id": 0})
        o = d["order"]
        print("William order:", o, d.get("updated_at"), d.get("resident_actions_migrated_at"))
        # Migration put the folder right before cap_fin_05 at startup; William re-saved his own arrangement afterwards (PUT /admin/ops/layout), so only presence is asserted.
        assert "cap_fin_res_actions" in o
        assert d.get("resident_actions_migrated_at")


def test_zz_no_cleared_left():
    assert mdb.sys_problem_obsolete.count_documents({"status": "cleared", "reason": {"$ne": "test account"}}) == 0
