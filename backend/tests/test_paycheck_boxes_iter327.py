# Paycheck-only money boxes (box_truth.paycheck_boxes) — iteration 327
import os
import sys
import uuid
from datetime import date, datetime, timedelta, timezone

import pytest
import requests
from pymongo import MongoClient

sys.path.insert(0, os.path.dirname(__file__))
from hand_boxes import hand  # noqa: E402

BASE_URL = os.environ.get("REACT_APP_BACKEND_URL").rstrip("/")
SA = {"identifier": "qa.sa@theexchangealliance.org", "pin": "246810"}
TINA = "9423e474-7a2c-4974-a78d-39e6d84e2e75"
SPOT = ["83712329-d7ad-4e64-be95-c88ffc8380ee", "ab858666-bdfe-4aba-bad9-601994d201ba", "42581652-4d1e-498b-92f1-b94771907d47"]
mdb = MongoClient(os.environ.get("MONGO_URL", "mongodb://localhost:27017"))[os.environ.get("DB_NAME", "test_database")]
TAG = uuid.uuid4().hex[:6]
RID = f"TEST_T1-box-{TAG}"
BOX = ("checking", "savings", "escrow", "program_fee", "loan")


def fri(d):
    return d + timedelta(days=(4 - d.weekday()) % 7)


@pytest.fixture(scope="module")
def sa():
    s = requests.Session()
    r = s.post(f"{BASE_URL}/api/auth/sign-in", json=SA)
    if r.status_code != 200:
        pytest.skip(f"login failed {r.status_code}")
    s.headers["Authorization"] = f"Bearer {r.json()['token']}"
    return s


def _api(sa, rid):
    r = sa.get(f"{BASE_URL}/api/fin/residents/{rid}/balances")
    assert r.status_code == 200, r.text
    return r.json()


def _check_vs_hand(d, h):
    b = d["balances"]
    for k in ("checking", "savings", "escrow", "program_fee"):
        assert round(b[k], 2) == round(h[k], 2), (h["name"], k, b[k], h[k])
    assert d["box_detail"]["paychecks"] == h["paychecks"]
    assert d["box_detail"]["stay_weeks"] == h["stay_weeks"]
    assert round(d["box_detail"]["uncovered"], 2) == round(h["short"], 2)
    assert d["line_of_credit_total"] == round(max(0, h["short"] + d["box_detail"]["borrowed"] - d["box_detail"]["repaid"]), 2)
    assert b["loan"] == -d["line_of_credit_total"]


# Tina Mills hand check + expected numbers from main agent
class TestTina:
    def test_tina_expected(self, sa):
        d = _api(sa, TINA)
        assert d["boxes_from"] == "paychecks"
        b = d["balances"]
        assert (b["checking"], b["savings"], b["escrow"], b["program_fee"]) == (303.75, 45.44, 875.0, 625.0), b
        assert d["line_of_credit_total"] == 2700.0 and b["loan"] == -2700.0
        assert d["box_detail"]["stay_weeks"] == 14 and d["box_detail"]["paychecks"] == 5

    def test_tina_vs_mongo(self, sa):
        _check_vs_hand(_api(sa, TINA), hand(TINA))

    @pytest.mark.parametrize("rid", SPOT)
    def test_spot_vs_mongo(self, sa, rid):
        _check_vs_hand(_api(sa, rid), hand(rid))


# Roster / card summary agree with /balances
class TestConsistency:
    def test_roster_matches(self, sa):
        rows = {r["id"]: r for r in sa.get(f"{BASE_URL}/api/fin/residents", params={"status": "all"}).json()["residents"]}
        for rid in [TINA] + SPOT:
            b = _api(sa, rid)["balances"]
            for k in BOX:
                assert rows[rid]["balances"][k] == b[k], (rid, k)

    def test_cards_match(self, sa):
        r = sa.get(f"{BASE_URL}/api/re/residents/{TINA}/cards")
        assert r.status_code == 200, r.text
        txt = str(r.json())
        fin = r.json()["financial"]
        assert fin["stat"] == "$45" and "line of credit $2,700" in fin["note"], fin


# TEST resident: verify / void / archive change the boxes
@pytest.fixture(scope="module")
def test_res():
    today = date.today()
    intake = (today - timedelta(days=15)).isoformat()
    mdb.re_residents.insert_one({"id": RID, "first_name": "TEST_Box", "last_name": f"QA_{TAG}", "status": "active",
                                 "intake_date": intake, "created_at": datetime.now(timezone.utc).isoformat()})
    yield {"intake": intake, "first_fri": fri(date.fromisoformat(intake))}
    for c in mdb.list_collection_names():
        if c.startswith(("fin_", "re_", "pr_", "problems")):
            mdb[c].delete_many({"resident_id": RID})
    mdb.re_residents.delete_one({"id": RID})


def _new_pc(sa, week, split, gross):
    body = {"entry": "paycheck_intake", "source": "outside_income", "resident_id": RID, "employer": "TEST_T1 Employer",
            "pay_period_start": (week - timedelta(days=6)).isoformat(), "pay_period_end": week.isoformat(), "for_week": week.isoformat(),
            "gross_amount": gross, "split": split, "notes": "TEST_T1", "order_note": "TEST_T1 boxes check", "client_token": f"TEST_T1-{uuid.uuid4()}"}
    r = sa.post(f"{BASE_URL}/api/fin/paychecks", json=body)
    assert r.status_code == 201, r.text
    return r.json()


class TestFlow:
    def test_flow(self, sa, test_res):
        d0 = _api(sa, RID)
        weeks = d0["box_detail"]["stay_weeks"]
        assert weeks >= 3
        assert d0["line_of_credit_total"] == weeks * 300.0, d0
        assert all(d0["balances"][k] == 0 for k in ("checking", "savings", "escrow", "program_fee"))
        wk = test_res["first_fri"]
        split = {"case_management": 125, "rent": 175, "savings": 40, "checking": 60}
        pc = _new_pc(sa, wk, split, 400)
        # pending → boxes unchanged
        assert _api(sa, RID)["balances"] == d0["balances"]
        v = sa.patch(f"{BASE_URL}/api/fin/paychecks/{pc['id']}/verify", json={"no_cash": True, "note": "TEST_T1 boxes check"})
        assert v.status_code == 200 and v.json()["status"] == "verified", v.text
        d1 = _api(sa, RID)
        b1 = d1["balances"]
        assert (b1["escrow"], b1["program_fee"], b1["savings"], b1["checking"]) == (175, 125, 40, 60), b1
        assert d1["line_of_credit_total"] == (weeks - 1) * 300.0, d1
        # roster agrees
        rows = {r["id"]: r for r in sa.get(f"{BASE_URL}/api/fin/residents", params={"status": "all"}).json()["residents"]}
        assert {k: rows[RID]["balances"][k] for k in BOX} == {k: b1[k] for k in BOX}
        # LP portal
        tok = sa.post(f"{BASE_URL}/api/re/residents/{RID}/portal-token")
        print("LP token status", tok.status_code)
        if tok.status_code == 201:
            t = tok.json().get("token")
            lp = requests.get(f"{BASE_URL}/api/lp/portal/resident/financials/v2", params={"token": t})
            assert lp.status_code == 200, lp.text
            assert {k: lp.json()["balances"][k] for k in BOX} == {k: b1[k] for k in BOX}
            assert lp.json()["savings"] == 40 and lp.json()["loan"] == b1["loan"]
        # withdrawals + borrowed (direct ledger rows on TEST resident)
        ts = datetime.now(timezone.utc).isoformat()
        mdb.fin_transactions.insert_many([
            {"id": f"TEST_T1-{uuid.uuid4()}", "resident_id": RID, "type": "savings_withdrawal", "bucket": "savings", "amount": 15, "direction": "debit", "created_at": ts},
            {"id": f"TEST_T1-{uuid.uuid4()}", "resident_id": RID, "type": "withdrawal", "bucket": "checking", "amount": 20, "direction": "debit", "created_at": ts},
            {"id": f"TEST_T1-{uuid.uuid4()}", "resident_id": RID, "type": "withdrawal", "bucket": "checking", "amount": 5, "direction": "debit", "voided": True, "created_at": ts},
            {"id": f"TEST_T1-{uuid.uuid4()}", "resident_id": RID, "type": "loan_taken", "bucket": "loan", "amount": 50, "direction": "debit", "reference_type": "resident_advance", "created_at": ts},
            {"id": f"TEST_T1-{uuid.uuid4()}", "resident_id": RID, "type": "loan_taken", "bucket": "loan", "amount": 300, "direction": "debit", "reference_type": "week_loc", "created_at": ts},
            {"id": f"TEST_T1-{uuid.uuid4()}", "resident_id": RID, "type": "loan_repaid", "bucket": "loan", "amount": 20, "direction": "credit", "reference_type": "manual", "created_at": ts}])
        d2 = _api(sa, RID)
        assert d2["balances"]["savings"] == 25 and d2["balances"]["checking"] == 40, d2["balances"]
        assert d2["line_of_credit_total"] == (weeks - 1) * 300.0 + 50 - 20, d2  # week_loc row not double counted
        # void-posted → back to start (+ the manual rows)
        r = sa.post(f"{BASE_URL}/api/fin/paychecks/{pc['id']}/void-posted", json={"notes": "TEST_T1 void boxes"})
        assert r.status_code == 200, r.text
        d3 = _api(sa, RID)
        assert d3["balances"]["escrow"] == 0 and d3["balances"]["program_fee"] == 0
        assert d3["balances"]["savings"] == -15 and d3["balances"]["checking"] == -20
        assert d3["line_of_credit_total"] == weeks * 300.0 + 30
        # archive path
        pc2 = _new_pc(sa, wk + timedelta(days=7), {"case_management": 125, "rent": 100}, 225)
        assert sa.patch(f"{BASE_URL}/api/fin/paychecks/{pc2['id']}/verify", json={"no_cash": True, "note": "TEST_T1 boxes check"}).status_code == 200
        d4 = _api(sa, RID)
        assert d4["balances"]["escrow"] == 100 and d4["balances"]["program_fee"] == 125
        assert d4["line_of_credit_total"] == weeks * 300.0 + 30 - 225  # partial week: owes 75 of that week
        a = sa.post(f"{BASE_URL}/api/fin/paychecks/{pc2['id']}/archive", json={"notes": "TEST_T1 archive boxes"})
        assert a.status_code == 200, a.text
        d5 = _api(sa, RID)
        assert d5["balances"]["escrow"] == 0 and d5["line_of_credit_total"] == weeks * 300.0 + 30
