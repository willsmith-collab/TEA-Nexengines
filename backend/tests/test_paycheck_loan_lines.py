"""Iter162: loan lines on paychecks — GET /fin/paychecks loan_lines, POST /fin/loans/{rid} paycheck_id (+ history), legacy arrears linking.
Uses temporary Z-TEST residents; Amber Furr is checked read-only."""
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
AMBER = "1cfca123-2931-4e58-aa8c-b5077754e48f"
ST = {}


def _cleanup():
    for rid in (RID, RID2):
        for coll in ("fin_transactions", "fin_paychecks", "re_checkins", "re_checkin_answers", "fin_session_payouts", "fin_penalties"):
            mdb[coll].delete_many({"resident_id": rid})
        mdb.re_residents.delete_many({"id": rid})


def _mk(ss, rid, name):
    mdb.re_residents.insert_one({"id": rid, "first_name": "Z-TEST", "last_name": name, "status": "active",
                                 "intake_date": (date.today() - timedelta(days=20)).isoformat(), "created_at": date.today().isoformat()})
    pc = ss.post(f"{API}/fin/paychecks", json={"resident_id": rid, "pay_period_start": "2026-01-01", "pay_period_end": "2026-01-07",
                 "employer": "TEST Co", "gross_amount": 100, "split": {"tithe": 10, "rent": 40, "case_management": 10, "savings": 20, "checking": 20}})
    assert pc.status_code in (200, 201), pc.text
    assert ss.patch(f"{API}/fin/paychecks/{pc.json()['id']}/verify").status_code == 200
    return pc.json()["id"]


@pytest.fixture(scope="module")
def s():
    r = requests.post(f"{API}/auth/login", json=SA, timeout=30)
    assert r.status_code == 200, r.text
    ss = requests.Session()
    ss.headers.update({"Authorization": f"Bearer {r.json()['token']}"})
    ST["pc"] = _mk(ss, RID, "LoanLineQA")
    ST["pc2"] = _mk(ss, RID2, "LoanLineOther")
    c = ss.post(f"{API}/re/checkins", json={"resident_id": RID, "checkin_date": date.today().isoformat()})
    assert c.status_code in (200, 201), c.text
    ST["cid"] = c.json()["id"]
    yield ss
    _cleanup()


def _pc(s, rid, pid):
    r = s.get(f"{API}/fin/paychecks", params={"resident_id": rid})
    assert r.status_code == 200, r.text
    return next(p for p in r.json()["paychecks"] if p["id"] == pid)


# --- Legacy arrears linking (read-only) ---
class TestLegacyArrears:
    def test_amber_loan_lines(self, s):
        r = s.get(f"{API}/fin/paychecks", params={"resident_id": AMBER})
        assert r.status_code == 200
        by_end = {}
        for p in r.json()["paychecks"]:
            assert "loan_lines" in p
            for t in p["loan_lines"]:
                by_end.setdefault(p["pay_period_end"], []).append((t["amount"], t["direction"]))
        assert (200.0, "debit") in by_end.get("2026-09-25", [])
        assert (258.44, "debit") in by_end.get("2026-08-28", [])
        assert (175.0, "debit") in by_end.get("2026-08-07", [])

    def test_all_arrears_linked(self, s):
        q = {"bucket": "loan", "description": {"$regex": "^Paycheck arrears · pay period "}}
        total = mdb.fin_transactions.count_documents(q)
        linked = mdb.fin_transactions.count_documents({**q, "paycheck_id": {"$nin": [None]}})
        assert total == 19 and linked == 19
        for t in mdb.fin_transactions.find({**q}, {"_id": 0, "paycheck_id": 1, "description": 1}):
            pc = mdb.fin_paychecks.find_one({"id": t["paycheck_id"]}, {"_id": 0, "pay_period_end": 1})
            assert pc and pc["pay_period_end"] in t["description"]


# --- POST /fin/loans/{rid} with paycheck_id ---
class TestLoanOnPaycheck:
    def test_fresh_paycheck_has_empty_lines(self, s):
        assert _pc(s, RID, ST["pc"])["loan_lines"] == []

    def test_add_with_paycheck(self, s):
        r = s.post(f"{API}/fin/loans/{RID}", json={"kind": "add", "amount": 25, "note": "TEST bus pass", "checkin_id": ST["cid"], "paycheck_id": ST["pc"]})
        assert r.status_code == 201, r.text
        assert r.json()["balance"] == 25
        p = _pc(s, RID, ST["pc"])
        assert len(p["loan_lines"]) == 1
        ln = p["loan_lines"][0]
        assert ln["amount"] == 25 and ln["direction"] == "debit" and ln["reason"] == "TEST bus pass" and ln["paycheck_id"] == ST["pc"]
        assert any("Loan +$25.00 added · TEST bus pass" in (h.get("note") or h.get("notes") or str(h)) for h in p["history"]), p["history"]

    def test_repay_with_paycheck(self, s):
        r = s.post(f"{API}/fin/loans/{RID}", json={"kind": "repay", "amount": 10, "note": "TEST repay", "checkin_id": ST["cid"], "paycheck_id": ST["pc"]})
        assert r.status_code == 201, r.text
        assert r.json()["balance"] == 15
        p = _pc(s, RID, ST["pc"])
        assert [(x["amount"], x["direction"]) for x in p["loan_lines"]] == [(25, "debit"), (10, "credit")]
        assert any("Loan −$10.00 repaid · TEST repay" in str(h) for h in p["history"])

    def test_other_residents_paycheck_404(self, s):
        before = mdb.fin_transactions.count_documents({"resident_id": RID, "bucket": "loan"})
        r = s.post(f"{API}/fin/loans/{RID}", json={"kind": "add", "amount": 5, "note": "TEST x", "checkin_id": ST["cid"], "paycheck_id": ST["pc2"]})
        assert r.status_code == 404, r.text
        r = s.post(f"{API}/fin/loans/{RID}", json={"kind": "add", "amount": 5, "note": "TEST x", "checkin_id": ST["cid"], "paycheck_id": "nope-" + RID})
        assert r.status_code == 404
        assert mdb.fin_transactions.count_documents({"resident_id": RID, "bucket": "loan"}) == before
        assert _pc(s, RID2, ST["pc2"])["loan_lines"] == []

    def test_without_paycheck_no_line(self, s):
        r = s.post(f"{API}/fin/loans/{RID}", json={"kind": "add", "amount": 3, "note": "TEST nopc", "checkin_id": ST["cid"], "paycheck_id": None})
        assert r.status_code == 201
        assert r.json()["balance"] == 18
        assert len(_pc(s, RID, ST["pc"])["loan_lines"]) == 2

    def test_needs_open_session(self, s):
        r = s.post(f"{API}/fin/loans/{RID2}", json={"kind": "add", "amount": 5, "note": "TEST", "checkin_id": ST["cid"], "paycheck_id": ST["pc2"]})
        assert r.status_code == 409

    def test_global_list_has_loan_lines(self, s):
        r = s.get(f"{API}/fin/paychecks", params={"limit": 50})
        assert r.status_code == 200
        assert all("loan_lines" in p for p in r.json()["paychecks"])
