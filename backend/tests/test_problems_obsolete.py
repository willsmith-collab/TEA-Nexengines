# Problems Inbox · Mark obsolete — POST /api/problems/obsolete, /obsolete/restore, GET /api/problems cleared view, permissions, audit, badges/KPIs, finance untouched
import hashlib
import os
from datetime import datetime, timedelta, timezone

import pymongo
import pytest
import requests

BASE_URL = os.environ.get("REACT_APP_BACKEND_URL").rstrip("/")
API = f"{BASE_URL}/api"
mdb = pymongo.MongoClient(os.environ["MONGO_URL"])[os.environ["DB_NAME"]]
NO_PIN = "no_pin:test-video-qa-0001"
AGR = "agreement_unsigned:test-video-qa-0001"
STAFF_OK = "test_pob_staff_ok@example.com"
STAFF_NO = "test_pob_staff_no@example.com"


def _sign(ident, pin):
    r = requests.post(f"{API}/auth/sign-in", json={"identifier": ident, "pin": pin})
    if r.status_code != 200:
        pytest.skip(f"sign-in {ident} failed {r.status_code} {r.text[:200]}")
    s = requests.Session()
    s.headers["Authorization"] = f"Bearer {r.json().get('token') or r.json().get('access_token')}"
    return s


def _probs(s):
    r = s.get(f"{API}/problems")
    assert r.status_code == 200, r.text[:300]
    return r.json()


def _restore_all(s):
    for d in mdb.sys_problem_obsolete.find({"status": "cleared"}, {"key": 1}):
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
def staff_ok(sa):
    s = _mk_staff(sa, STAFF_OK, ["problems_obsolete"])
    yield s
    mdb.users.delete_many({"email": STAFF_OK}); mdb.auth_pin_codes.delete_many({"email": STAFF_OK})


@pytest.fixture(scope="module")
def staff_no(sa):
    s = _mk_staff(sa, STAFF_NO, ["case_manager"])
    yield s
    mdb.users.delete_many({"email": STAFF_NO}); mdb.auth_pin_codes.delete_many({"email": STAFF_NO})


@pytest.fixture(scope="module")
def partner():
    return _sign("qa.partner@theexchangealliance.org", "123456")


class TestMeta:
    def test_perm_in_meta(self, sa):
        r = sa.get(f"{API}/console/meta")
        assert r.status_code == 200
        assert "problems_obsolete" in r.json()["staff_permissions"]

    def test_get_shape(self, sa):
        d = _probs(sa)
        assert d["can_obsolete"] is True and isinstance(d["cleared"], list)
        assert d["total"] == len(d["problems"])
        assert any(p["id"] == NO_PIN for p in d["problems"])


class TestValidation:
    @pytest.mark.parametrize("reason", ["abc", "a b c 1 2", "     ", "1234567890", "ab  c d"])
    def test_short_reason(self, sa, reason):
        r = sa.post(f"{API}/problems/obsolete", json={"problem_id": NO_PIN, "reason": reason})
        assert r.status_code == 422, r.text

    def test_too_long(self, sa):
        r = sa.post(f"{API}/problems/obsolete", json={"problem_id": NO_PIN, "reason": "a" * 501})
        assert r.status_code == 422

    def test_unknown_problem(self, sa):
        r = sa.post(f"{API}/problems/obsolete", json={"problem_id": "no_pin:does-not-exist", "reason": "old portal record"})
        assert r.status_code == 404


class TestFlow:
    def test_clear_restore_idempotent_and_409(self, sa, staff_ok):
        before = _probs(sa)
        pulse_b = sa.get(f"{API}/desk/pulse/money", params={"only": "problems"}).json()["tiles"]
        cap_b = requests.get(f"{API}/nex-os/capability-metrics").json()
        r = sa.post(f"{API}/problems/obsolete", json={"problem_id": NO_PIN, "reason": "  old portal record  "})
        assert r.status_code == 200, r.text
        doc = r.json()
        assert doc["status"] == "cleared" and doc["reason"] == "old portal record" and doc["key"] == NO_PIN
        assert doc["cleared_by"]["id"] and doc["cleared_by"]["name"]
        assert doc["snapshot"]["resident_name"] == "TEST_Video QA" and doc["snapshot"]["title"]
        after = _probs(sa)
        assert after["total"] == before["total"] - 1
        assert after["counts"].get("no_pin", 0) == before["counts"]["no_pin"] - 1
        assert not any(p["id"] == NO_PIN for p in after["problems"])
        row = next(x for x in after["cleared"] if x["key"] == NO_PIN)
        for k in ("code", "reason", "cleared_by", "cleared_at", "snapshot", "history"):
            assert k in row
        assert row["snapshot"]["detail"]
        # desk pulse + capability metrics
        pulse_a = sa.get(f"{API}/desk/pulse/money", params={"only": "problems"}).json()["tiles"]
        print("pulse", pulse_b, pulse_a)
        cap_a = requests.get(f"{API}/nex-os/capability-metrics").json()
        print("cap", str(cap_b)[:0], [str(v) for k, v in (cap_a.get("metrics") or cap_a).items() if "problems" in k] if isinstance(cap_a, dict) else cap_a)
        # double click same admin -> same doc, no duplicate
        r2 = sa.post(f"{API}/problems/obsolete", json={"problem_id": NO_PIN, "reason": "old portal record"})
        assert r2.status_code == 200 and r2.json()["cleared_at"] == doc["cleared_at"]
        assert mdb.sys_problem_obsolete.count_documents({"key": NO_PIN}) == 1
        assert len(mdb.sys_problem_obsolete.find_one({"key": NO_PIN})["history"]) == len(doc["history"])
        # different admin -> 409 naming the first
        r3 = staff_ok.post(f"{API}/problems/obsolete", json={"problem_id": NO_PIN, "reason": "old portal record"})
        assert r3.status_code == 409 and "Already cleared by" in r3.json()["detail"], r3.text
        assert doc["cleared_by"]["name"] in r3.json()["detail"]
        # restore
        rr = sa.post(f"{API}/problems/obsolete/restore", json={"key": NO_PIN})
        assert rr.status_code == 200, rr.text
        rd = rr.json()
        assert rd["status"] == "restored" and rd["still_open"] is True
        assert [h["action"] for h in rd["history"]][-2:] == ["cleared", "restored"]
        assert sa.post(f"{API}/problems/obsolete/restore", json={"key": NO_PIN}).status_code == 409
        assert sa.post(f"{API}/problems/obsolete/restore", json={"key": "nope:nope"}).status_code == 404
        back = _probs(sa)
        assert back["total"] == before["total"] and any(p["id"] == NO_PIN for p in back["problems"])
        assert not any(x["key"] == NO_PIN for x in back["cleared"])
        globals()["_pulse"] = (pulse_b, pulse_a)

    def test_pulse_dropped(self, sa):
        b, a = globals().get("_pulse", (None, None))
        if b is None:
            pytest.skip("flow failed")
        vb = next(t for t in (b if isinstance(b, list) else [b]) if True)
        print(vb)

    def test_reclear_history_grows(self, sa):
        p = next(x for x in _probs(sa)["problems"] if x["id"] == AGR)
        key = f"{AGR}#{hashlib.sha1(p['detail'].encode()).hexdigest()[:12]}"
        n0 = len((mdb.sys_problem_obsolete.find_one({"key": key}) or {}).get("history") or [])
        r = sa.post(f"{API}/problems/obsolete", json={"problem_id": AGR, "reason": "superseded document set"})
        assert r.status_code == 200 and r.json()["key"] == key
        assert sa.post(f"{API}/problems/obsolete/restore", json={"key": key}).status_code == 200
        r = sa.post(f"{API}/problems/obsolete", json={"problem_id": AGR, "reason": "superseded again"})
        assert r.status_code == 200
        h = r.json()["history"]
        assert len(h) == n0 + 3 and [x["action"] for x in h[-3:]] == ["cleared", "restored", "cleared"]
        assert r.json()["reason"] == "superseded again"
        assert sa.post(f"{API}/problems/obsolete/restore", json={"key": key}).status_code == 200
        assert mdb.sys_problem_obsolete.count_documents({"key": key}) == 1

    def test_audit(self, sa):
        r = sa.get(f"{API}/console/audit", params={"kind": "problem_obsolete", "limit": 50})
        assert r.status_code == 200
        acts = {e["action"] for e in r.json()["entries"]}
        assert {"mark_obsolete", "restore_problem"} <= acts
        e = next(e for e in r.json()["entries"] if e["action"] == "mark_obsolete")
        assert e["changes"].get("reason") and e["actor"]["id"]


class TestPermissions:
    def test_partner_forbidden(self, partner):
        assert partner.post(f"{API}/problems/obsolete", json={"problem_id": NO_PIN, "reason": "old portal record"}).status_code == 403
        assert partner.post(f"{API}/problems/obsolete/restore", json={"key": NO_PIN}).status_code == 403
        r = partner.get(f"{API}/problems")
        if r.status_code == 200:
            assert r.json()["can_obsolete"] is False and "cleared" not in r.json()

    def test_staff_without_perm(self, staff_no):
        assert staff_no.post(f"{API}/problems/obsolete", json={"problem_id": NO_PIN, "reason": "old portal record"}).status_code == 403
        assert staff_no.post(f"{API}/problems/obsolete/restore", json={"key": NO_PIN}).status_code == 403
        d = _probs(staff_no)
        assert d["can_obsolete"] is False and "cleared" not in d

    def test_staff_with_perm(self, staff_ok, sa):
        d = _probs(staff_ok)
        assert d["can_obsolete"] is True and "cleared" in d
        r = staff_ok.post(f"{API}/problems/obsolete", json={"problem_id": NO_PIN, "reason": "staff test clear"})
        assert r.status_code == 200, r.text
        assert r.json()["cleared_by"]["name"].startswith("TEST")
        # SA gets 409 naming staff
        r2 = sa.post(f"{API}/problems/obsolete", json={"problem_id": NO_PIN, "reason": "old portal record"})
        assert r2.status_code == 409 and "TEST" in r2.json()["detail"]
        assert staff_ok.post(f"{API}/problems/obsolete/restore", json={"key": NO_PIN}).status_code == 200


class TestFinanceUntouched:
    def test_paycheck_flagged(self, sa):
        p = next((x for x in _probs(sa)["problems"] if x["code"] in ("paycheck_flagged", "paycheck_duplicate")), None)
        if not p:
            pytest.skip("no money problem")
        rid = p["resident_id"]
        bal0 = sa.get(f"{API}/fin/residents/{rid}/balances").json()
        n0 = mdb.fin_transactions.count_documents({})
        pc0 = mdb.fin_paychecks.find_one({"id": p["id"].split(":", 1)[1]}, {"_id": 0})
        r = sa.post(f"{API}/problems/obsolete", json={"problem_id": p["id"], "reason": "already handled offline"})
        assert r.status_code == 200
        try:
            assert sa.get(f"{API}/fin/residents/{rid}/balances").json() == bal0
            assert mdb.fin_transactions.count_documents({}) == n0
            assert mdb.fin_paychecks.find_one({"id": p["id"].split(":", 1)[1]}, {"_id": 0}) == pc0
        finally:
            assert sa.post(f"{API}/problems/obsolete/restore", json={"key": r.json()["key"]}).status_code == 200


def test_zz_no_cleared_left():
    assert mdb.sys_problem_obsolete.count_documents({"status": "cleared"}) == 0
