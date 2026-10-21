"""Iter161: resident ledger scope (all/ledger/session/fees), purge_legacy_deleted_v1 migration, and pending penalties -> loan verify/waive.
Uses temporary Z-TEST residents inserted directly; everything is deleted in teardown. Never touches real residents' pending charges."""
import os
import uuid
from datetime import date, timedelta

import pymongo
import pytest
import requests

BASE_URL = os.environ.get("REACT_APP_BACKEND_URL").rstrip("/")
API = f"{BASE_URL}/api"
SA = {"email": "qa.sa@theexchangealliance.org", "password": "QaSuper2026!x"}
mdb = pymongo.MongoClient(os.environ["MONGO_URL"])[os.environ["DB_NAME"]]
RID = "ztest-" + uuid.uuid4().hex[:12]
TMP_EMAIL = "test_pending_noperm@example.com"
ST = {}
SESSION_BUCKETS = {"checking", "savings", "loan", "escrow", "program_fee", "penalty"}


def _cleanup():
    for coll in ("fin_transactions", "fin_paychecks", "re_checkins", "re_checkin_answers", "fin_session_payouts", "fin_penalties"):
        mdb[coll].delete_many({"resident_id": RID})
    mdb.re_residents.delete_many({"id": RID})
    mdb.users.delete_many({"email": TMP_EMAIL})


@pytest.fixture(scope="module")
def s():
    r = requests.post(f"{API}/auth/login", json=SA, timeout=30)
    assert r.status_code == 200, r.text
    ss = requests.Session()
    ss.headers.update({"Authorization": f"Bearer {r.json()['token']}"})
    mdb.re_residents.insert_one({"id": RID, "first_name": "Z-TEST", "last_name": "PendingQA", "status": "active",
                                 "intake_date": (date.today() - timedelta(days=20)).isoformat(), "created_at": date.today().isoformat()})
    pc = ss.post(f"{API}/fin/paychecks", json={"resident_id": RID, "pay_period_start": "2026-01-01", "pay_period_end": "2026-01-07",
                 "employer": "TEST Co", "gross_amount": 100, "split": {"tithe": 10, "rent": 40, "case_management": 10, "savings": 20, "checking": 20}}).json()
    assert ss.patch(f"{API}/fin/paychecks/{pc['id']}/verify").status_code == 200
    # a program-fee breakdown row + an excluded row (inserted directly, legacy-like)
    base = {"resident_id": RID, "voided": False, "created_by": {"name": "TEST"}, "created_at": "2026-01-02T00:00:00+00:00"}
    mdb.fin_transactions.insert_many([
        {**base, "id": "TEST_fee_" + RID, "type": "fee", "bucket": "program_fee", "amount": 31.25, "direction": "credit",
         "description": "$31.25 slice TEST", "excluded_from_balance": True, "exclusion_reason": "attribution_only"},
        {**base, "id": "TEST_excl_" + RID, "type": "adjustment", "bucket": "checking", "amount": 5, "direction": "credit",
         "description": "TEST excluded", "excluded_from_balance": True, "exclusion_reason": "income_mirror"},
        {**base, "id": "TEST_payroll_" + RID, "type": "adjustment", "bucket": "payroll", "amount": 7, "direction": "credit",
         "description": "TEST payroll", "excluded_from_balance": False},
    ])
    yield ss
    _cleanup()


def _ledger(s, scope=None):
    p = {"page_size": 200}
    if scope:
        p["scope"] = scope
    r = s.get(f"{API}/fin/residents/{RID}/ledger", params=p)
    assert r.status_code == 200, r.text
    d = r.json()
    return d.get("rows") or d.get("items") or d.get("transactions") or []


# --- Ledger scope ---
class TestScope:
    def test_all_has_everything(self, s):
        ids = {t["id"] for t in _ledger(s)}
        assert {"TEST_fee_" + RID, "TEST_excl_" + RID, "TEST_payroll_" + RID} <= ids
        assert ids == {t["id"] for t in _ledger(s, "all")}

    def test_ledger_excludes_fee(self, s):
        rows = _ledger(s, "ledger")
        assert not any(t["bucket"] == "program_fee" and t["type"] == "fee" for t in rows)
        ids = {t["id"] for t in rows}
        assert "TEST_excl_" + RID in ids and "TEST_payroll_" + RID in ids

    def test_session_only_money(self, s):
        rows = _ledger(s, "session")
        assert rows
        for t in rows:
            assert t["bucket"] in SESSION_BUCKETS, t
            assert not (t["bucket"] == "program_fee" and t["type"] == "fee")
            assert t.get("excluded_from_balance") is not True

    def test_fees_only(self, s):
        rows = _ledger(s, "fees")
        assert [t["id"] for t in rows] == ["TEST_fee_" + RID]


# --- Migration ---
def test_purge_migration():
    assert mdb.fin_transactions.count_documents({"exclusion_reason": "deleted_on_legacy"}) == 0
    m = mdb.sys_migrations.find_one({"key": "purge_legacy_deleted_v1"})
    assert m and m.get("deleted", 0) > 1000


# --- Pending penalties -> loan ---
class TestPending:
    def test_setup_penalties(self, s):
        for amt, key in ((40, "p1"), (15, "p2")):
            r = s.post(f"{API}/fin/penalties", json={"resident_id": RID, "penalty_type": "restitution", "amount": amt, "reason": f"TEST {key}"})
            assert r.status_code == 201, r.text
            ST[key] = r.json()
        c = s.post(f"{API}/re/checkins", json={"resident_id": RID, "checkin_date": date.today().isoformat()}).json()
        assert c.get("status") == "draft", c
        ST["cid"] = c["id"]
        rows = s.get(f"{API}/fin/loans/{RID}/pending").json()["rows"]
        assert {t["id"] for t in rows} == {ST["p1"]["ledger_txn_id"], ST["p2"]["ledger_txn_id"]}
        # penalties show in session scope
        assert ST["p1"]["ledger_txn_id"] in {t["id"] for t in _ledger(s, "session")}

    def test_no_note_422(self, s):
        r = s.post(f"{API}/fin/loans/{RID}/pending/{ST['p1']['ledger_txn_id']}", json={"action": "add", "note": "  ", "checkin_id": ST["cid"]})
        assert r.status_code == 422

    def test_no_session_409(self, s):
        r = s.post(f"{API}/fin/loans/{RID}/pending/{ST['p1']['ledger_txn_id']}", json={"action": "add", "note": "x", "checkin_id": "nope"})
        assert r.status_code == 409

    def test_add_to_loan(self, s):
        before = s.get(f"{API}/fin/loans/{RID}").json()["balance"]
        pen_before = s.get(f"{API}/fin/residents/{RID}/balances").json()["balances"]["penalty"]
        tid = ST["p1"]["ledger_txn_id"]
        r = s.post(f"{API}/fin/loans/{RID}/pending/{tid}", json={"action": "add", "note": "TEST verified", "checkin_id": ST["cid"]})
        assert r.status_code == 200, r.text
        d = r.json()
        assert tid not in {t["id"] for t in d["pending"]["rows"]}
        assert round(d["loan"]["balance"] - before, 2) == 40
        pen_after = s.get(f"{API}/fin/residents/{RID}/balances").json()["balances"]["penalty"]
        assert round(pen_after - pen_before, 2) == 40
        row = mdb.fin_transactions.find_one({"id": tid})
        assert row["to_loan"]["action"] == "add" and len(row["to_loan"]["txn_ids"]) == 2
        assert mdb.fin_penalties.find_one({"id": ST["p1"]["id"]})["status"] == "paid"

    def test_second_verify_409(self, s):
        r = s.post(f"{API}/fin/loans/{RID}/pending/{ST['p1']['ledger_txn_id']}", json={"action": "waive", "note": "x", "checkin_id": ST["cid"]})
        assert r.status_code == 409

    def test_waive(self, s):
        before = s.get(f"{API}/fin/loans/{RID}").json()["balance"]
        tid = ST["p2"]["ledger_txn_id"]
        r = s.post(f"{API}/fin/loans/{RID}/pending/{tid}", json={"action": "waive", "note": "TEST waived", "checkin_id": ST["cid"]})
        assert r.status_code == 200, r.text
        assert r.json()["pending"]["rows"] == []
        assert r.json()["loan"]["balance"] == before
        row = mdb.fin_transactions.find_one({"id": tid})
        assert row["to_loan"]["action"] == "waive" and len(row["to_loan"]["txn_ids"]) == 1
        assert mdb.fin_penalties.find_one({"id": ST["p2"]["id"]})["status"] == "waived"
        assert s.get(f"{API}/fin/residents/{RID}/balances").json()["balances"]["penalty"] == 0

    def test_noperm_403(self, s):
        mdb.users.delete_many({"email": TMP_EMAIL})
        d = s.post(f"{API}/console/users", json={"name": "TEST NoPerm", "email": TMP_EMAIL, "role": "staff",
                   "staff_permissions": ["case_manager"], "send_email": False}).json()
        lt = requests.post(f"{API}/auth/login", json={"email": TMP_EMAIL, "password": d["temporary_password"]}).json()
        h = {"Authorization": f"Bearer {lt['token']}"}
        assert requests.get(f"{API}/fin/loans/{RID}/pending", headers=h).status_code == 403
        r = requests.post(f"{API}/fin/loans/{RID}/pending/x", headers=h, json={"action": "add", "note": "x", "checkin_id": ST["cid"]})
        assert r.status_code == 403
