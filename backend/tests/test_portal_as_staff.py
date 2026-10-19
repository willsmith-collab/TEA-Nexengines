# Resident Portal "view as resident" (staff session) — iteration 129
import hashlib
import os
import secrets
from datetime import datetime, timedelta, timezone

import pytest
import requests
from pymongo import MongoClient

BASE_URL = os.environ.get("REACT_APP_BACKEND_URL").rstrip("/")
API = f"{BASE_URL}/api"
RID = "a142a15d-3913-4c9c-820c-ed389613c8d9"  # Z-WILL SMITH test resident
SA = {"email": "qa.sa@theexchangealliance.org", "password": "QaSuper2026!x"}

mdb = MongoClient(os.environ.get("MONGO_URL", "mongodb://localhost:27017"))[os.environ.get("DB_NAME", "test_database")]
CREATED = {"paychecks": [], "expenses": [], "checkouts": [], "memo_replies": [], "tokens": []}


def _h(t):
    return hashlib.sha256(t.encode()).hexdigest()


@pytest.fixture(scope="module")
def hdr():
    r = requests.post(f"{API}/auth/login", json=SA)
    if r.status_code != 200:
        pytest.skip(f"login failed {r.status_code} {r.text[:200]}")
    d = r.json()
    tok = d.get("token") or d.get("access_token")
    return {"Authorization": f"Bearer {tok}"}


@pytest.fixture(scope="module")
def staff_name(hdr):
    return requests.get(f"{API}/auth/me", headers=hdr).json().get("name")


@pytest.fixture(scope="module")
def resident_token():
    """A QA-only rp_ token inserted directly (so Z-WILL's real magic link is not revoked)."""
    t = f"rp_{secrets.token_urlsafe(32)}"
    mdb.re_portal_tokens.insert_one({"resident_id": RID, "token_hash": _h(t), "created_by": {"name": "QA"}, "created_at": datetime.now(timezone.utc).isoformat(),
                                     "revoked_at": None, "last_used_at": None, "source": "pin_login", "qa_test": True})
    yield t
    mdb.re_portal_tokens.delete_many({"qa_test": True})


@pytest.fixture(scope="module", autouse=True)
def cleanup():
    yield
    mdb.fin_paychecks.delete_many({"id": {"$in": CREATED["paychecks"]}})
    mdb.fin_resident_expenses.delete_many({"id": {"$in": CREATED["expenses"]}})
    mdb.re_campus_checkouts.delete_many({"id": {"$in": CREATED["checkouts"]}})
    for mid, rep in CREATED["memo_replies"]:
        mdb.re_memos.update_one({"id": mid}, {"$pull": {"replies": {"id": rep}}})
    mdb.re_portal_tokens.delete_many({"token_hash": {"$in": [_h(t) for t in CREATED["tokens"]]}})
    mdb.re_portal_staff_actions.delete_many({"resident_id": RID})


def _session(hdr):
    r = requests.post(f"{API}/re/residents/{RID}/portal-session", headers=hdr, json={})
    assert r.status_code == 201, r.text
    d = r.json()
    CREATED["tokens"].append(d["token"])
    return d


class TestSession:
    def test_create(self, hdr):
        d = _session(hdr)
        assert d["token"].startswith("rs_")
        assert d["path"] == f"/portal/resident?token={d['token']}"
        assert d["resident"]["id"] == RID and "Z-WILL" in d["resident"]["name"]
        p = requests.get(f"{API}/re/portal", params={"token": d["token"]})
        assert p.status_code == 200 and p.json()["resident"]["id"] == RID

    def test_no_auth_401(self):
        assert requests.post(f"{API}/re/residents/{RID}/portal-session", json={}).status_code == 401

    def test_unknown_404(self, hdr):
        assert requests.post(f"{API}/re/residents/nope-123/portal-session", headers=hdr, json={}).status_code == 404

    def test_inactive_400(self, hdr):
        x = mdb.re_residents.find_one({"status": {"$ne": "active"}}, {"id": 1})
        if not x:
            pytest.skip("no inactive resident")
        r = requests.post(f"{API}/re/residents/{x['id']}/portal-session", headers=hdr, json={})
        assert r.status_code == 400, r.text

    def test_does_not_revoke_magic_link(self, hdr):
        before = requests.get(f"{API}/re/residents/{RID}/portal-token", headers=hdr).json()
        _session(hdr)
        after = requests.get(f"{API}/re/residents/{RID}/portal-token", headers=hdr).json()
        assert after["active"] == before["active"]
        if before["active"]:
            assert after["token"]["created_at"] == before["token"]["created_at"]

    def test_reissue_link_keeps_staff_session(self, hdr):
        orig = list(mdb.re_portal_tokens.find({"resident_id": RID, "revoked_at": None, "source": None}, {"_id": 1}))
        s = _session(hdr)
        r = requests.post(f"{API}/re/residents/{RID}/portal-token", headers=hdr, json={})
        assert r.status_code == 201
        CREATED["tokens"].append(r.json()["token"])
        try:
            assert requests.get(f"{API}/re/portal", params={"token": s["token"]}).status_code == 200
        finally:  # restore Z-WILL's original magic link
            mdb.re_portal_tokens.update_many({"_id": {"$in": [o["_id"] for o in orig]}}, {"$set": {"revoked_at": None}, "$unset": {"revoked_by": ""}})

    def test_end_session(self, hdr):
        s = _session(hdr)
        r = requests.delete(f"{API}/re/portal-session", params={"token": s["token"]}, headers=hdr)
        assert r.status_code == 200 and r.json()["ended"] == 1
        assert requests.get(f"{API}/re/portal", params={"token": s["token"]}).status_code == 401

    def test_end_session_requires_auth(self, hdr):
        s = _session(hdr)
        assert requests.delete(f"{API}/re/portal-session", params={"token": s["token"]}).status_code == 401

    def test_expired(self, hdr):
        s = _session(hdr)
        mdb.re_portal_tokens.update_one({"token_hash": _h(s["token"])}, {"$set": {"expires_at": (datetime.now(timezone.utc) - timedelta(minutes=1)).isoformat()}})
        r = requests.get(f"{API}/re/portal", params={"token": s["token"]})
        assert r.status_code == 401 and "staff view has expired" in r.json()["detail"]


def _audit_count():
    return mdb.re_portal_staff_actions.count_documents({"resident_id": RID})


class TestRecording:
    def test_paycheck_staff(self, hdr, staff_name):
        s = _session(hdr)
        n0 = _audit_count()
        r = requests.post(f"{API}/lp/portal/resident/financials/paychecks", params={"token": s["token"]},
                          json={"pay_period_start": "2026-01-01", "pay_period_end": "2026-01-07", "employer": "TEST_QA", "gross_amount": 1.0})
        assert r.status_code == 201, r.text
        pid = r.json()["paycheck"]["id"]
        CREATED["paychecks"].append(pid)
        doc = mdb.fin_paychecks.find_one({"id": pid})
        by = doc["self_reported_by"]
        print("paycheck self_reported_by:", by, "history0:", doc.get("history", [{}])[0].get("by") if doc.get("history") else None)
        assert by["name"] == f"{staff_name} (staff, for Z-WILL SMITH)"
        assert _audit_count() == n0 + 1
        row = mdb.re_portal_staff_actions.find_one({"resident_id": RID}, sort=[("at", -1)])
        assert row["method"] == "POST" and row["status_code"] == 201 and row["staff"]["name"] == staff_name and "paychecks" in row["path"]

    def test_paycheck_staff_kind_preserved(self, hdr):
        pid = CREATED["paychecks"][-1]
        by = mdb.fin_paychecks.find_one({"id": pid})["self_reported_by"]
        assert by.get("kind") == "staff" and by.get("on_behalf_of", {}).get("id") == RID, f"actor stripped: {by}"

    def test_paycheck_resident(self, resident_token):
        n0 = _audit_count()
        r = requests.post(f"{API}/lp/portal/resident/financials/paychecks", params={"token": resident_token},
                          json={"pay_period_start": "2026-01-01", "pay_period_end": "2026-01-07", "employer": "TEST_QA", "gross_amount": 1.0})
        assert r.status_code == 201, r.text
        pid = r.json()["paycheck"]["id"]
        CREATED["paychecks"].append(pid)
        by = mdb.fin_paychecks.find_one({"id": pid})["self_reported_by"]
        assert by["id"] == RID and by["name"] == "Z-WILL SMITH"
        assert _audit_count() == n0

    def test_memo_reply_staff(self, hdr, staff_name):
        m = mdb.re_memos.find_one({"resident_id": RID, "status": "open"})
        if not m:
            pytest.skip("no open memo")
        s = _session(hdr)
        n0 = _audit_count()
        r = requests.post(f"{API}/lp/portal/resident/memos/{m['id']}/reply", params={"token": s["token"]}, json={"body": "TEST_QA reply"})
        assert r.status_code in (200, 201), r.text
        rep = r.json()["reply"]
        CREATED["memo_replies"].append((m["id"], rep["id"]))
        assert _audit_count() == n0 + 1
        print("memo reply stored:", rep)
        assert rep.get("by_kind") == "staff" or staff_name in str(rep.get("author")), f"memo reply recorded as resident: {rep}"

    def test_leave_return_campus_staff(self, hdr, staff_name):
        s = _session(hdr)
        n0 = _audit_count()
        r = requests.post(f"{API}/lp/portal/resident/leaving-campus", params={"token": s["token"]}, json={"destination": "TEST_QA store"})
        assert r.status_code == 200, r.text
        cid = r.json()["checkout"]["id"]
        CREATED["checkouts"].append(cid)
        r2 = requests.post(f"{API}/lp/portal/resident/return-to-campus", params={"token": s["token"]})
        assert r2.status_code == 200, r2.text
        assert _audit_count() == n0 + 2
        doc = mdb.re_campus_checkouts.find_one({"id": cid}, {"_id": 0})
        print("checkout:", {k: doc.get(k) for k in ("source", "returned_by_id", "returned_by_name", "created_by", "by")})
        assert staff_name in str(doc), f"Life Pass checkout has no staff actor: returned_by_name={doc.get('returned_by_name')}"

    def test_expense_staff(self, hdr, staff_name):
        s = _session(hdr)
        cats = requests.get(f"{API}/lp/portal/resident/financials/expenses", params={"token": s["token"]}).json()["categories"]
        r = requests.post(f"{API}/lp/portal/resident/financials/expenses", params={"token": s["token"]}, json={"amount": 1, "category": cats[0], "note": "TEST_QA"})
        assert r.status_code == 201, r.text
        CREATED["expenses"].append(r.json()["expense"]["id"])
        doc = mdb.fin_resident_expenses.find_one({"id": CREATED["expenses"][-1]}, {"_id": 0})
        assert staff_name in str(doc), f"expense has no staff actor: {doc}"
