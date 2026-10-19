# Resident Portal staff session — iteration 130: staff actor stamped on every write + side effects skipped
# Run: cd /app/backend && python -m pytest tests/test_portal_as_staff_iter130.py -n0 -v
import hashlib
import os
import secrets
from datetime import datetime, timezone

import pytest
import requests
from dotenv import load_dotenv
from pymongo import MongoClient

load_dotenv("/app/backend/.env")
BASE_URL = os.environ.get("REACT_APP_BACKEND_URL").rstrip("/")
API = f"{BASE_URL}/api"
RID = "a142a15d-3913-4c9c-820c-ed389613c8d9"  # Z-WILL SMITH test resident
SA = {"email": "qa.sa@theexchangealliance.org", "password": "QaSuper2026!x"}
mdb = MongoClient(os.environ["MONGO_URL"])[os.environ["DB_NAME"]]
CREATED = {"paychecks": [], "savreq": [], "expenses": [], "checkouts": [], "memo_replies": [], "tokens": [], "room": [], "ans": []}


def _h(t):
    return hashlib.sha256(t.encode()).hexdigest()


@pytest.fixture(scope="module")
def hdr():
    r = requests.post(f"{API}/auth/login", json=SA)
    if r.status_code != 200:
        pytest.skip(f"login failed {r.status_code}")
    d = r.json()
    return {"Authorization": f"Bearer {d.get('token') or d.get('access_token')}"}


@pytest.fixture(scope="module")
def me(hdr):
    return requests.get(f"{API}/auth/me", headers=hdr).json()


@pytest.fixture(scope="module")
def stok(hdr):
    r = requests.post(f"{API}/re/residents/{RID}/portal-session", headers=hdr, json={})
    assert r.status_code == 201, r.text
    t = r.json()["token"]
    CREATED["tokens"].append(t)
    return t


@pytest.fixture(scope="module")
def rtok():
    t = f"rp_{secrets.token_urlsafe(32)}"
    mdb.re_portal_tokens.insert_one({"resident_id": RID, "token_hash": _h(t), "created_by": {"name": "QA"}, "created_at": datetime.now(timezone.utc).isoformat(),
                                     "revoked_at": None, "last_used_at": None, "source": "pin_login", "qa_test": True})
    yield t
    mdb.re_portal_tokens.delete_many({"qa_test": True})


@pytest.fixture(scope="module", autouse=True)
def cleanup():
    memo_snap = {m["id"]: {k: m.get(k) for k in ("last_reply_at", "last_reply_by_kind")} for m in mdb.re_memos.find({"resident_id": RID})}
    yield
    for mid, snap in memo_snap.items():  # restore memo reply markers
        mdb.re_memos.update_one({"id": mid}, {"$set": snap})
    mdb.fin_paychecks.delete_many({"id": {"$in": CREATED["paychecks"]}})
    mdb.fin_savings_requests.delete_many({"id": {"$in": CREATED["savreq"]}})
    mdb.fin_resident_expenses.delete_many({"id": {"$in": CREATED["expenses"]}})
    mdb.re_campus_checkouts.delete_many({"id": {"$in": CREATED["checkouts"]}})
    mdb.re_room_ready.delete_many({"id": {"$in": CREATED["room"]}})
    mdb.re_checkin_answers.delete_many({"id": {"$in": CREATED["ans"]}})
    for mid, rep in CREATED["memo_replies"]:
        mdb.re_memos.update_one({"id": mid}, {"$pull": {"replies": {"id": rep}}})
    mdb.re_portal_tokens.delete_many({"token_hash": {"$in": [_h(t) for t in CREATED["tokens"]]}})
    mdb.re_portal_staff_actions.delete_many({"resident_id": RID})


def _audit():
    return mdb.re_portal_staff_actions.count_documents({"resident_id": RID})


def _memo():
    m = mdb.re_memos.find_one({"resident_id": RID, "status": "open"})
    if not m:
        pytest.skip("no open memo")
    return m


def _assert_staff_actor(a, me):
    assert a.get("id") == me["id"], a
    assert a.get("name") == f"{me['name']} (staff, for Z-WILL SMITH)" or a.get("name", "").startswith(f"{me['name']} (staff, for Z-WILL"), a
    assert a.get("kind") == "staff", a
    assert (a.get("on_behalf_of") or {}).get("id") == RID, a


# --- memo replies ---
class TestMemoReply:
    def _check(self, path_fmt, stok, me):
        m = _memo()
        r = requests.post(API + path_fmt.format(mid=m["id"]), params={"token": stok}, json={"body": "TEST_QA staff reply"})
        assert r.status_code in (200, 201), r.text
        rep = r.json()["reply"]
        CREATED["memo_replies"].append((m["id"], rep["id"]))
        print("reply:", rep)
        stored = next(x for x in mdb.re_memos.find_one({"id": m["id"]})["replies"] if x["id"] == rep["id"])
        assert stored["by_kind"] == "staff", f"stored by_kind={stored['by_kind']} author={stored['author']}"
        assert stored["author"]["name"].startswith(f"{me['name']} (staff, for ")
        assert (stored["author"].get("on_behalf_of") or {}).get("id") == RID
        assert mdb.re_memos.find_one({"id": m["id"]})["last_reply_by_kind"] == "staff"

    def test_lp_reply_staff(self, stok, me):
        self._check("/lp/portal/resident/memos/{mid}/reply", stok, me)

    def test_re_reply_staff(self, stok, me):
        self._check("/re/portal/memos/{mid}/replies", stok, me)

    def test_re_reply_resident(self, rtok):
        m = _memo()
        n0 = _audit()
        r = requests.post(f"{API}/re/portal/memos/{m['id']}/replies", params={"token": rtok}, json={"body": "TEST_QA resident reply"})
        assert r.status_code == 201, r.text
        rep = r.json()["reply"]
        CREATED["memo_replies"].append((m["id"], rep["id"]))
        assert rep["by_kind"] == "resident" and rep["author"]["id"] == RID and "on_behalf_of" not in rep["author"]
        assert _audit() == n0


# --- Life Pass leave / return ---
class TestLifePass:
    def test_staff(self, stok, me):
        r = requests.post(f"{API}/lp/portal/resident/leaving-campus", params={"token": stok}, json={"destination": "TEST_QA store"})
        assert r.status_code == 200, r.text
        cid = r.json()["checkout"]["id"]
        CREATED["checkouts"].append(cid)
        r2 = requests.post(f"{API}/lp/portal/resident/return-to-campus", params={"token": stok})
        assert r2.status_code == 200, r2.text
        doc = mdb.re_campus_checkouts.find_one({"id": cid}, {"_id": 0})
        print({k: doc.get(k) for k in ("returned_by_id", "returned_by_name", "entered_by_staff")})
        assert doc["entered_by_staff"]["id"] == me["id"]
        assert doc["returned_by_id"] == me["id"]
        assert doc["returned_by_name"] == f"{me['name']} (staff, for Z-WILL SMITH)"

    def test_resident(self, rtok):
        n0 = _audit()
        r = requests.post(f"{API}/lp/portal/resident/leaving-campus", params={"token": rtok}, json={"destination": "TEST_QA store"})
        assert r.status_code == 200, r.text
        cid = r.json()["checkout"]["id"]
        CREATED["checkouts"].append(cid)
        assert requests.post(f"{API}/lp/portal/resident/return-to-campus", params={"token": rtok}).status_code == 200
        doc = mdb.re_campus_checkouts.find_one({"id": cid}, {"_id": 0})
        assert "entered_by_staff" not in doc and doc["returned_by_id"] == RID and doc["returned_by_name"] == "Z-WILL SMITH"
        assert _audit() == n0


# --- expenses / room-ready / weekly questions: entered_by_staff ---
class TestStamps:
    def test_expense(self, stok, rtok, me):
        for tok, staff in ((stok, True), (rtok, False)):
            r = requests.post(f"{API}/lp/portal/resident/financials/expenses", params={"token": tok}, json={"amount": 1, "category": "other", "note": "TEST_QA"})
            assert r.status_code == 201, r.text
            eid = r.json()["expense"]["id"]
            CREATED["expenses"].append(eid)
            doc = mdb.fin_resident_expenses.find_one({"id": eid}, {"_id": 0})
            if staff:
                assert doc["entered_by_staff"]["id"] == me["id"]
            else:
                assert "entered_by_staff" not in doc

    def test_room_ready(self, stok, rtok, me):
        for tok, staff in ((stok, True), (rtok, False)):
            r = requests.post(f"{API}/lp/portal/resident/room-ready", params={"token": tok})
            assert r.status_code == 200, r.text
            row = r.json()["checkin"]
            CREATED["room"].append(row["id"])
            doc = mdb.re_room_ready.find_one({"id": row["id"]}, {"_id": 0})
            if staff:
                assert doc["entered_by_staff"]["id"] == me["id"]
            else:
                assert "entered_by_staff" not in doc
            mdb.re_room_ready.delete_one({"id": row["id"]})  # allow the second tap today

    def test_weekly_questions(self, stok, rtok, me):
        answers = [{"no": i, "option": "a"} for i in range(1, 11)]
        for tok, staff in ((stok, True), (rtok, False)):
            r = requests.post(f"{API}/re/portal/resident/weekly-questions", params={"token": tok}, json={"answers": answers})
            assert r.status_code == 200, r.text
            aid = r.json()["id"]
            CREATED["ans"].append(aid)
            doc = mdb.re_checkin_answers.find_one({"id": aid}, {"_id": 0})
            if staff:
                assert doc["entered_by_staff"]["id"] == me["id"]
            else:
                assert "entered_by_staff" not in doc
            mdb.re_checkin_answers.delete_one({"id": aid})


# --- finance: paycheck + savings withdrawal keep kind/on_behalf_of ---
class TestFinance:
    def test_paycheck(self, stok, rtok, me):
        body = {"pay_period_start": "2026-01-01", "pay_period_end": "2026-01-07", "employer": "TEST_QA", "gross_amount": 1.0}
        r = requests.post(f"{API}/lp/portal/resident/financials/paychecks", params={"token": stok}, json=body)
        assert r.status_code == 201, r.text
        pid = r.json()["paycheck"]["id"]
        CREATED["paychecks"].append(pid)
        _assert_staff_actor(mdb.fin_paychecks.find_one({"id": pid})["self_reported_by"], me)
        r = requests.post(f"{API}/lp/portal/resident/financials/paychecks", params={"token": rtok}, json=body)
        assert r.status_code == 201, r.text
        pid = r.json()["paycheck"]["id"]
        CREATED["paychecks"].append(pid)
        by = mdb.fin_paychecks.find_one({"id": pid})["self_reported_by"]
        assert by["id"] == RID and by["name"] == "Z-WILL SMITH" and "on_behalf_of" not in by

    def test_savings_withdrawal(self, stok, rtok, me):
        info = requests.get(f"{API}/lp/portal/resident/savings", params={"token": stok})
        print("savings:", info.status_code, info.text[:200])
        r = requests.post(f"{API}/lp/portal/savings/request-withdrawal", params={"token": stok}, json={"amount": 0.01, "reason": "TEST_QA"})
        if r.status_code == 422 and "up to" in r.text:
            pytest.skip(f"no available savings: {r.text}")
        assert r.status_code == 201, r.text
        sid = r.json()["request"]["id"]
        CREATED["savreq"].append(sid)
        _assert_staff_actor(mdb.fin_savings_requests.find_one({"id": sid})["requested_by"], me)
        r = requests.post(f"{API}/lp/portal/savings/request-withdrawal", params={"token": rtok}, json={"amount": 0.01, "reason": "TEST_QA"})
        assert r.status_code == 201, r.text
        sid = r.json()["request"]["id"]
        CREATED["savreq"].append(sid)
        by = mdb.fin_savings_requests.find_one({"id": sid})["requested_by"]
        assert by["id"] == RID and "on_behalf_of" not in by


# --- side effects skipped for staff ---
class TestSideEffects:
    def test_homework_not_advanced_by_staff(self, stok, rtok):
        h = mdb.re_homework_tasks.find_one({"resident_id": RID, "status": "pending_resident_response"}, {"id": 1, "updated_at": 1})
        if not h:
            pytest.skip("no homework to flip")
        try:
            mdb.re_homework_tasks.update_one({"id": h["id"]}, {"$set": {"status": "assigned"}})
            assert requests.get(f"{API}/re/portal", params={"token": stok}).status_code == 200
            assert mdb.re_homework_tasks.find_one({"id": h["id"]})["status"] == "assigned"
            assert requests.get(f"{API}/re/portal", params={"token": rtok}).status_code == 200
            assert mdb.re_homework_tasks.find_one({"id": h["id"]})["status"] == "pending_resident_response"
        finally:
            mdb.re_homework_tasks.update_one({"id": h["id"]}, {"$set": {"status": "pending_resident_response", "updated_at": h.get("updated_at")}})

    def test_welcome_seen_not_set_by_staff(self, stok, rtok):
        orig = mdb.re_residents.find_one({"id": RID})["welcome_seen_at"]
        try:
            mdb.re_residents.update_one({"id": RID}, {"$set": {"welcome_seen_at": None}})
            r = requests.post(f"{API}/re/portal/resident/welcome/seen", params={"token": stok})
            assert r.status_code == 200, r.text
            assert mdb.re_residents.find_one({"id": RID})["welcome_seen_at"] is None
            assert requests.post(f"{API}/re/portal/resident/welcome/seen", params={"token": rtok}).status_code == 200
            assert mdb.re_residents.find_one({"id": RID})["welcome_seen_at"] is not None
        finally:
            mdb.re_residents.update_one({"id": RID}, {"$set": {"welcome_seen_at": orig}})

    def test_audit_rows_for_staff_writes(self, stok):
        rows = list(mdb.re_portal_staff_actions.find({"resident_id": RID}, {"_id": 0}))
        assert len(rows) >= 8, rows
        assert all(r["staff"]["email"] == SA["email"] for r in rows)
