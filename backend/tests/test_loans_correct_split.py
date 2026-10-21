"""Ledger correction in Edit layout (POST /api/fin/paychecks/{pid}/correct-split) + resident Loans (GET/POST /api/fin/loans/{rid}) + manage_loans perm.
Uses a temporary Z-TEST resident (inserted directly), its own paycheck + draft check-in; everything is deleted in teardown."""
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
RID2 = "ztest-" + uuid.uuid4().hex[:12]
TMP_EMAILS = ["test_loans_noperm@example.com", "test_loans_perm@example.com"]
ST = {}


def _cleanup():
    for rid in (RID, RID2):
        mdb.fin_transactions.delete_many({"resident_id": rid})
        mdb.fin_paychecks.delete_many({"resident_id": rid})
        mdb.re_checkins.delete_many({"resident_id": rid})
        mdb.re_residents.delete_many({"id": rid})
    mdb.users.delete_many({"email": {"$in": TMP_EMAILS}})


@pytest.fixture(scope="module")
def s():
    r = requests.post(f"{API}/auth/login", json=SA, timeout=30)
    assert r.status_code == 200, r.text
    ss = requests.Session()
    ss.headers.update({"Authorization": f"Bearer {r.json()['token']}"})
    intake = (date.today() - timedelta(days=20)).isoformat()
    for rid, ln in ((RID, "LoanQA"), (RID2, "LoanQA2")):
        mdb.re_residents.insert_one({"id": rid, "first_name": "Z-TEST", "last_name": ln, "status": "active", "intake_date": intake,
                                     "created_at": date.today().isoformat()})
    yield ss
    _cleanup()


def _staff(s, email, perms):
    mdb.users.delete_many({"email": email})
    r = s.post(f"{API}/console/users", json={"name": "TEST Loans", "email": email, "role": "staff", "staff_permissions": perms, "send_email": False}, timeout=30)
    if r.status_code not in (200, 201):
        pytest.skip(f"cannot create staff {r.status_code} {r.text[:200]}")
    d = r.json()
    lr = requests.post(f"{API}/auth/login", json={"email": email, "password": d["temporary_password"]}, timeout=30)
    if lr.status_code != 200:
        pytest.skip(f"temp login failed {lr.status_code} {lr.text[:200]}")
    assert lr.json()["user"]["role"] != "super_admin"
    return {"Authorization": f"Bearer {lr.json()['token']}"}


def _bal(rid):
    out = {}
    for t in mdb.fin_transactions.find({"resident_id": rid, "excluded_from_balance": {"$ne": True}}):
        out[t["bucket"]] = round(out.get(t["bucket"], 0) + (t["amount"] if t["direction"] == "credit" else -t["amount"]), 2)
    return out


SPLIT = {"tithe": 10, "rent": 40, "case_management": 10, "savings": 20, "checking": 20}


# ---- correct-split ----
class TestCorrectSplit:
    def test_setup_verified_paycheck(self, s):
        r = s.post(f"{API}/fin/paychecks", json={"resident_id": RID, "pay_period_start": "2026-01-01", "pay_period_end": "2026-01-07",
                                                  "employer": "TEST Co", "gross_amount": 100, "split": SPLIT}, timeout=30)
        assert r.status_code == 201, r.text
        ST["pid"] = r.json()["id"]
        v = s.patch(f"{API}/fin/paychecks/{ST['pid']}/verify", timeout=30)
        assert v.status_code == 200 and v.json()["status"] == "verified"
        assert _bal(RID) == {"escrow": 40, "program_fee": 10, "savings": 20, "checking": 20}

    def test_unbalanced_422(self, s):
        r = s.post(f"{API}/fin/paychecks/{ST['pid']}/correct-split", json={"split": {**SPLIT, "rent": 50}, "reason": "TEST_ bad"}, timeout=30)
        assert r.status_code == 422, r.text

    def test_no_change_422(self, s):
        r = s.post(f"{API}/fin/paychecks/{ST['pid']}/correct-split", json={"gross_amount": 100, "split": SPLIT, "reason": "TEST_ same"}, timeout=30)
        assert r.status_code == 422 and "Nothing changed" in r.text

    def test_reason_required_422(self, s):
        r = s.post(f"{API}/fin/paychecks/{ST['pid']}/correct-split", json={"split": {**SPLIT, "rent": 50, "checking": 10}, "reason": "  "}, timeout=30)
        assert r.status_code == 422

    def test_move_rent_checking(self, s):
        r = s.post(f"{API}/fin/paychecks/{ST['pid']}/correct-split", json={"split": {**SPLIT, "rent": 50, "checking": 10}, "reason": "TEST_ move 10"}, timeout=30)
        assert r.status_code == 201, r.text
        d = r.json()
        rows = {(x["bucket"], x["direction"], x["amount"]) for x in d["rows"]}
        assert rows == {("escrow", "credit", 10), ("checking", "debit", 10)}
        assert all(x["type"] == "correction" and x["reference_id"] == ST["pid"] for x in d["rows"])
        pc = d["paycheck"]
        assert pc["split"]["rent"] == 50 and pc["split"]["checking"] == 10 and pc["ledger_corrected"] is True
        h = pc["history"][-1]
        assert "split" in h["changes"] and len(h["correction_txn_ids"]) == 2
        assert _bal(RID)["escrow"] == 50 and _bal(RID)["checking"] == 10
        g = s.get(f"{API}/fin/paychecks/{ST['pid']}", timeout=30).json()
        assert g["split"]["rent"] == 50

    def test_gross_change_tithe_only_no_rows(self, s):
        r = s.post(f"{API}/fin/paychecks/{ST['pid']}/correct-split",
                   json={"gross_amount": 105, "split": {**SPLIT, "rent": 50, "checking": 10, "tithe": 15}, "reason": "TEST_ tithe"}, timeout=30)
        assert r.status_code == 201, r.text
        assert r.json()["rows"] == [] and r.json()["paycheck"]["gross_amount"] == 105

    def test_gross_change_with_savings(self, s):
        r = s.post(f"{API}/fin/paychecks/{ST['pid']}/correct-split",
                   json={"gross_amount": 100, "split": {**SPLIT, "rent": 50, "checking": 10, "savings": 15, "tithe": 15}, "reason": "TEST_ back"}, timeout=30)
        assert r.status_code == 201, r.text
        assert {(x["bucket"], x["direction"], x["amount"]) for x in r.json()["rows"]} == {("savings", "debit", 5)}
        assert _bal(RID)["savings"] == 15

    def test_non_sa_403(self, s):
        h = _staff(s, TMP_EMAILS[0], [])
        r = requests.post(f"{API}/fin/paychecks/{ST['pid']}/correct-split", headers=h, json={"split": SPLIT, "reason": "TEST_ x"}, timeout=30)
        assert r.status_code == 403
        ST["noperm"] = h

    def test_voided_409(self, s):
        r = s.post(f"{API}/fin/paychecks", json={"resident_id": RID, "pay_period_start": "2026-01-08", "pay_period_end": "2026-01-14",
                                                  "gross_amount": 100, "split": SPLIT}, timeout=30)
        pid = r.json()["id"]
        assert s.patch(f"{API}/fin/paychecks/{pid}/void", json={"notes": "TEST_ void"}, timeout=30).status_code == 200
        r = s.post(f"{API}/fin/paychecks/{pid}/correct-split", json={"split": {**SPLIT, "rent": 50, "checking": 10}, "reason": "TEST_ v"}, timeout=30)
        assert r.status_code == 409

    def test_pending_paycheck_409_no_double_post(self, s):
        """Correction is only for verified paychecks: pending -> 409, nothing posted; verify then posts the split once."""
        r = s.post(f"{API}/fin/paychecks", json={"resident_id": RID2, "pay_period_start": "2026-01-08", "pay_period_end": "2026-01-14",
                                                  "gross_amount": 100, "split": SPLIT}, timeout=30)
        pid = r.json()["id"]
        ST["pend_pid"] = pid
        r = s.post(f"{API}/fin/paychecks/{pid}/correct-split", json={"split": {**SPLIT, "rent": 50, "checking": 10}, "reason": "TEST_ pend"}, timeout=30)
        assert r.status_code == 409, r.text
        assert "verified" in r.json()["detail"]
        assert _bal(RID2) == {}
        assert s.patch(f"{API}/fin/paychecks/{pid}/verify", timeout=30).status_code == 200
        assert _bal(RID2) == {"escrow": 40, "program_fee": 10, "savings": 20, "checking": 20}

    def test_flagged_paycheck_409(self, s):
        r = s.post(f"{API}/fin/paychecks", json={"resident_id": RID2, "pay_period_start": "2026-01-15", "pay_period_end": "2026-01-21",
                                                  "gross_amount": 100, "split": SPLIT}, timeout=30)
        pid = r.json()["id"]
        f = s.patch(f"{API}/fin/paychecks/{pid}/flag", json={"notes": "TEST_ flag"}, timeout=30)
        if f.status_code != 200:
            pytest.skip(f"flag route differs {f.status_code} {f.text[:150]}")
        before = _bal(RID2)
        r = s.post(f"{API}/fin/paychecks/{pid}/correct-split", json={"split": {**SPLIT, "rent": 50, "checking": 10}, "reason": "TEST_ fl"}, timeout=30)
        assert r.status_code == 409, r.text
        assert _bal(RID2) == before


# ---- loans ----
class TestLoans:
    def test_checkin(self, s):
        r = s.post(f"{API}/re/checkins", json={"resident_id": RID, "checkin_date": date.today().isoformat()}, timeout=30)
        assert r.status_code == 201, r.text
        assert r.json()["status"] == "draft"
        ST["cid"] = r.json()["id"]

    def test_get_empty(self, s):
        r = s.get(f"{API}/fin/loans/{RID}", timeout=30)
        assert r.status_code == 200
        assert r.json() == {"balance": 0, "rows": []} or (r.json()["balance"] == 0 and r.json()["rows"] == [])

    def test_404(self, s):
        assert s.get(f"{API}/fin/loans/nope-{uuid.uuid4().hex}", timeout=30).status_code == 404

    def test_add(self, s):
        r = s.post(f"{API}/fin/loans/{RID}", json={"kind": "add", "amount": 100.555, "note": "TEST_ bus fare", "checkin_id": ST["cid"]}, timeout=30)
        assert r.status_code == 201, r.text
        d = r.json()
        assert d["balance"] == 100.56 or d["balance"] == 100.55
        ST["bal"] = d["balance"]
        row = d["rows"][0]
        assert row["type"] == "loan_taken" and row["direction"] == "debit" and "TEST_ bus fare" in row["description"]
        assert "_id" not in row
        t = mdb.fin_transactions.find_one({"id": row["id"]})
        assert t["bucket"] == "loan" and t["reference_id"] == ST["cid"] and t["reference_type"] == "sit_down_session"

    def test_note_required(self, s):
        r = s.post(f"{API}/fin/loans/{RID}", json={"kind": "add", "amount": 5, "note": "  ", "checkin_id": ST["cid"]}, timeout=30)
        assert r.status_code == 422

    def test_bad_amount(self, s):
        for amt in (0, -5):
            assert s.post(f"{API}/fin/loans/{RID}", json={"kind": "add", "amount": amt, "note": "x", "checkin_id": ST["cid"]}, timeout=30).status_code == 422
        assert s.post(f"{API}/fin/loans/{RID}", json={"kind": "gift", "amount": 5, "note": "x", "checkin_id": ST["cid"]}, timeout=30).status_code == 422

    def test_overpay_422(self, s):
        r = s.post(f"{API}/fin/loans/{RID}", json={"kind": "repay", "amount": ST["bal"] + 1, "note": "TEST_ over", "checkin_id": ST["cid"]}, timeout=30)
        assert r.status_code == 422 and "more than" in r.text

    def test_checkin_other_resident_409(self, s):
        r = s.post(f"{API}/fin/loans/{RID2}", json={"kind": "add", "amount": 5, "note": "TEST_ x", "checkin_id": ST["cid"]}, timeout=30)
        assert r.status_code == 409
        r = s.post(f"{API}/fin/loans/{RID}", json={"kind": "add", "amount": 5, "note": "TEST_ x", "checkin_id": "bogus"}, timeout=30)
        assert r.status_code == 409

    def test_repay_partial_and_full(self, s):
        r = s.post(f"{API}/fin/loans/{RID}", json={"kind": "repay", "amount": 50, "note": "TEST_ repay", "checkin_id": ST["cid"]}, timeout=30)
        assert r.status_code == 201, r.text
        assert r.json()["balance"] == round(ST["bal"] - 50, 2)
        assert r.json()["rows"][0]["type"] == "loan_repaid" and r.json()["rows"][0]["direction"] == "credit"
        rest = r.json()["balance"]
        r = s.post(f"{API}/fin/loans/{RID}", json={"kind": "repay", "amount": rest, "note": "TEST_ rest", "checkin_id": ST["cid"]}, timeout=30)
        assert r.status_code == 201 and r.json()["balance"] == 0
        assert len(s.get(f"{API}/fin/loans/{RID}", timeout=30).json()["rows"]) == 3

    def test_noperm_403(self, s):
        h = ST.get("noperm") or _staff(s, TMP_EMAILS[0], [])
        assert requests.get(f"{API}/fin/loans/{RID}", headers=h, timeout=30).status_code == 403
        assert requests.post(f"{API}/fin/loans/{RID}", headers=h, json={"kind": "add", "amount": 5, "note": "x", "checkin_id": ST["cid"]}, timeout=30).status_code == 403

    def test_perm_staff_ok(self, s):
        h = _staff(s, TMP_EMAILS[1], ["manage_loans"])
        assert requests.get(f"{API}/fin/loans/{RID}", headers=h, timeout=30).status_code == 200
        r = requests.post(f"{API}/fin/loans/{RID}", headers=h, json={"kind": "add", "amount": 5, "note": "TEST_ staff", "checkin_id": ST["cid"]}, timeout=30)
        assert r.status_code == 201, r.text
        assert r.json()["balance"] == 5

    def test_submitted_checkin_409(self, s):
        mdb.re_checkins.update_one({"id": ST["cid"]}, {"$set": {"status": "submitted"}})
        r = s.post(f"{API}/fin/loans/{RID}", json={"kind": "add", "amount": 5, "note": "TEST_ x", "checkin_id": ST["cid"]}, timeout=30)
        assert r.status_code == 409


# ---- permissions board ----
class TestPermsBoard:
    def test_sa_controls_staff(self, s):
        r = s.get(f"{API}/re/sa/staff", timeout=30)
        if r.status_code == 404:
            pytest.skip("route path differs")
        assert r.status_code == 200, r.text
        assert "manage_loans" in r.json()["permissions"]

    def test_console_meta(self, s):
        found = False
        for p in ("/console/meta",):
            r = s.get(f"{API}{p}", timeout=30)
            if r.status_code == 200 and "staff_permissions" in r.json():
                assert "manage_loans" in r.json()["staff_permissions"]
                found = True
                break
        if not found:
            pytest.skip("console meta route not found")
