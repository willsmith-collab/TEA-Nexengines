# Paycheck waterfall, resident advance, weekly assessments, service value (iteration 202). Cleanup: python3 /tmp/clean.py
import os
from datetime import datetime, timezone
import pytest
import requests
from pymongo import MongoClient

BASE_URL = os.environ.get("REACT_APP_BACKEND_URL").rstrip("/")
RID = "ab858666-bdfe-4aba-bad9-601994d201ba"
ENV = dict(l.strip().split("=", 1) for l in open("/app/backend/.env") if "=" in l)
DB = MongoClient(ENV["MONGO_URL"].strip('"'))[ENV["DB_NAME"].strip('"')]
S = {}


def _login(email, pin):
    r = requests.post(f"{BASE_URL}/api/auth/sign-in", json={"identifier": email, "pin": pin})
    if r.status_code != 200:
        pytest.skip(f"sign-in failed {email}")
    d = r.json()
    s = requests.Session()
    s.headers["Authorization"] = f"Bearer {d.get('token') or d.get('access_token')}"
    return s


@pytest.fixture(scope="module")
def sa():
    return _login("qa.sa@theexchangealliance.org", "246810")


@pytest.fixture(scope="module")
def partner():
    return _login("qa.partner@theexchangealliance.org", "123456")


def _bal(s):
    return s.get(f"{BASE_URL}/api/fin/residents/{RID}/balances").json()["balances"]


def _pc(s, split, emp="TEST_WF"):
    full = {"tithe": 0, "rent": 0, "case_management": 0, "savings": 0, "loan": 0, "checking": 0, **split}
    return s.post(f"{BASE_URL}/api/fin/paychecks", json={"resident_id": RID, "pay_period_start": "2026-10-12", "pay_period_end": "2026-10-18",
                                                          "employer": emp, "gross_amount": round(sum(full.values()), 2), "split": full, "notes": "TEST_ wf"})


def _problems(s, code):
    return [p for p in s.get(f"{BASE_URL}/api/problems").json()["problems"] if p["code"] == code]


# Waterfall plan
class TestWaterfallPlan:
    def test_plan_order(self, sa):
        r = sa.get(f"{BASE_URL}/api/fin/waterfall/{RID}?amount=500")
        assert r.status_code == 200, r.text
        d = r.json()
        n, sp = d["needs"], d["split"]
        print("needs", n, "split", sp)
        assert set(n) == {"case_management", "rent", "loan"}
        assert sp["case_management"] == round(min(500, n["case_management"]), 2)
        left = 500 - sp["case_management"]
        assert sp["rent"] == round(min(left, n["rent"]), 2)
        assert round(sum(sp.values()), 2) == 500
        S["needs"] = n

    def test_plan_big_amount_fills_checking(self, sa):
        n = S["needs"]
        amt = round(n["case_management"] + n["rent"] + n["loan"] + 10, 2)
        sp = sa.get(f"{BASE_URL}/api/fin/waterfall/{RID}?amount={amt}").json()["split"]
        assert sp["loan"] == n["loan"] and abs(sp["checking"] - 10) < 0.01

    def test_partner_403(self, partner):
        assert partner.get(f"{BASE_URL}/api/fin/waterfall/{RID}?amount=100").status_code == 403


# Paycheck waterfall breaks + Problems Inbox
class TestWaterfallBreaks:
    def test_rent_before_cm(self, sa):
        r = _pc(sa, {"rent": 100})
        assert r.status_code == 201, r.text
        codes = [b["code"] for b in r.json()["waterfall"]["breaks"]]
        assert "rent_before_cm" in codes
        S["pc_rent"] = r.json()["id"]

    def test_released_with_deficit(self, sa):
        r = _pc(sa, {"checking": 50})
        assert r.status_code == 201
        assert [b["code"] for b in r.json()["waterfall"]["breaks"]] == ["released_with_deficit"]
        S["pc_rel"] = r.json()["id"]

    def test_following_split_no_breaks(self, sa):
        sp = sa.get(f"{BASE_URL}/api/fin/waterfall/{RID}?amount=200").json()["split"]
        r = _pc(sa, sp)
        assert r.status_code == 201
        assert r.json()["waterfall"]["breaks"] == []
        assert "needs" in r.json()["waterfall"] and "expected" in r.json()["waterfall"]

    def test_problems_and_review(self, sa):
        ids = {p["id"] for p in _problems(sa, "waterfall_break")}
        assert f"waterfall_break:{S['pc_rent']}" in ids and f"waterfall_break:{S['pc_rel']}" in ids
        assert sa.post(f"{BASE_URL}/api/fin/paychecks/{S['pc_rent']}/waterfall-review", json={"note": " "}).status_code == 422
        r = sa.post(f"{BASE_URL}/api/fin/paychecks/{S['pc_rent']}/waterfall-review", json={"note": "TEST_ ok"})
        assert r.status_code == 200, r.text
        ids = {p["id"] for p in _problems(sa, "waterfall_break")}
        assert f"waterfall_break:{S['pc_rent']}" not in ids and f"waterfall_break:{S['pc_rel']}" in ids


# Resident advance
class TestAdvance:
    def test_advance_raises_loc(self, sa):
        before = -_bal(sa)["loan"]
        r = sa.post(f"{BASE_URL}/api/fin/moves/{RID}", json={"kind": "advance", "amount": 12.34, "note": "TEST_ bus pass", "category": "Transportation"})
        assert r.status_code == 201, r.text
        row = r.json()["rows"][0]
        assert row["type"] == "loan_taken" and row["reference_type"] == "resident_advance" and row.get("staff_id") and row["bucket"] == "loan"
        assert abs((-_bal(sa)["loan"]) - before - 12.34) < 0.005

    def test_invalid_category(self, sa):
        r = sa.post(f"{BASE_URL}/api/fin/moves/{RID}", json={"kind": "advance", "amount": 5, "note": "TEST_ x", "category": "Candy"})
        assert r.status_code == 422

    def test_missing_category_flagged_and_fixed(self, sa):
        r = sa.post(f"{BASE_URL}/api/fin/moves/{RID}", json={"kind": "advance", "amount": 3, "note": "TEST_ nocat", "category": ""})
        assert r.status_code == 201, r.text
        tid = r.json()["rows"][0]["id"]
        assert f"advance_missing_info:{tid}" in {p["id"] for p in _problems(sa, "advance_missing_info")}
        assert sa.post(f"{BASE_URL}/api/problems/advance/{tid}/fix", json={"category": "Nope", "note": "TEST_ f"}).status_code == 422
        r = sa.post(f"{BASE_URL}/api/problems/advance/{tid}/fix", json={"category": "Food", "note": "TEST_ fixed"})
        assert r.status_code == 200, r.text
        assert f"advance_missing_info:{tid}" not in {p["id"] for p in _problems(sa, "advance_missing_info")}


# Weekly assessments (rolls retired: week_loc books per-week shortfalls; Monday job only posts charges). Uses a throwaway TEST_ resident.
TRID = "test-assess-qa-0001"


@pytest.fixture(scope="class")
def tres():
    def wipe():
        for c in ("fin_transactions", "fin_assessments", "fin_dues_deferrals", "fin_dues_first_week"):
            DB[c].delete_many({"resident_id": TRID})
        DB.re_residents.delete_many({"id": TRID})
    wipe()
    DB.re_residents.insert_one({"id": TRID, "first_name": "TEST_Assess", "last_name": "QA", "status": "active",
                                "intake_date": "2026-10-05", "created_at": "2026-10-05T12:00:00+00:00"})
    yield TRID
    wipe()


class TestAssessments:
    def test_cron_bad_bearer(self):
        assert requests.post(f"{BASE_URL}/api/cron/weekly-dues", headers={"Authorization": "Bearer nope"}, json={}).status_code == 401
        assert requests.post(f"{BASE_URL}/api/cron/weekly-dues", json={}).status_code == 401

    def test_partner_cannot_run(self, partner):
        assert partner.post(f"{BASE_URL}/api/fin/assessments/run", json={"monday": "2026-10-19", "resident_id": TRID}).status_code == 403

    def test_settle_retired(self):
        import asyncio, sys
        sys.path.insert(0, "/app/backend")
        from finance_engine.assessments import settle
        assert asyncio.run(settle(None, {}, TRID)) == 0

    def test_run_idempotent_no_rolls(self, sa, tres):
        S["flow_before"] = sa.get(f"{BASE_URL}/api/fin/flow?week=2026-10-23").json()["summary"]
        r = sa.post(f"{BASE_URL}/api/fin/assessments/run", json={"monday": "2026-10-19", "resident_id": tres})
        assert r.status_code == 200, r.text
        assert r.json()["posted"] == 2 and r.json()["rolled"] == 0
        rows = list(DB.fin_transactions.find({"resident_id": tres, "reference_type": "weekly_assessment"}, {"_id": 0}))
        fees = [t for t in rows if t["description"].startswith("Weekly")]
        assert sorted((t["bucket"], t["amount"], t["direction"]) for t in fees) == [("escrow", 175.0, "debit"), ("program_fee", 125.0, "debit")]
        assert not [t for t in rows if t["type"] == "assessment_roll"]
        assert sa.post(f"{BASE_URL}/api/fin/assessments/run", json={"monday": "2026-10-19", "resident_id": tres}).json()["posted"] == 0

    def test_flow_unchanged(self, sa, tres):
        after = sa.get(f"{BASE_URL}/api/fin/flow?week=2026-10-23").json()["summary"]
        for k in ("in", "out", "internal", "held"):
            assert after.get(k) == S["flow_before"].get(k), (k, after.get(k), S["flow_before"].get(k))

    def test_week_loc_pairs_charged_week(self, sa, tres):
        d = sa.get(f"{BASE_URL}/api/fin/flow/dues/{tres}").json()  # syncs week_loc
        w = {x["week_ending"]: x for x in d["weeks_detail"]}
        assert w["2026-10-23"]["week_rent_owed"] == 175 and w["2026-10-23"]["week_cm_owed"] == 125
        pairs = list(DB.fin_transactions.find({"resident_id": tres, "reference_type": "week_loc_pair", "week_loc_week": "2026-10-23", "voided": {"$ne": True}}, {"_id": 0}))
        assert sorted((t["bucket"], t["amount"], t["direction"]) for t in pairs) == [("escrow", 175.0, "credit"), ("program_fee", 125.0, "credit")]
        b = sa.get(f"{BASE_URL}/api/fin/residents/{tres}/balances").json()["balances"]
        assert round(b["escrow"], 2) == 0 and round(b["program_fee"], 2) == 0
        assert round(-b["loan"], 2) == d["line_of_credit"]
        assert not DB.fin_transactions.find_one({"resident_id": tres, "type": "assessment_roll"})


# Service value (KPI)
class TestServiceValue:
    def test_zero_and_one_verified(self, sa, partner):
        m = datetime.now(timezone.utc).strftime("%Y-%m")
        d0 = sa.get(f"{BASE_URL}/api/fin/service-value?month={m}").json()
        a = DB.re_pillar_assignments.find_one({"archived": {"$ne": True}}, {"_id": 0})
        if not a:
            pytest.skip("no pillar assignments")
        old = {"status": a.get("status"), "verified_at": a.get("verified_at")}
        try:
            DB.re_pillar_assignments.update_one({"id": a["id"]}, {"$set": {"status": "verified", "verified_at": datetime.now(timezone.utc).isoformat()}})
            d = sa.get(f"{BASE_URL}/api/fin/service-value?month={m}").json()
            assert d["pillars"] == d0["pillars"] + 1
            assert d["total"] == d0["total"] + 75 and d["program"] == d0["program"] + 37.5 and d["resident"] == d0["resident"] + 37.5
            assert any(x["resident_id"] == a["resident_id"] for x in d["by_resident"])
            rv = sa.get(f"{BASE_URL}/api/re/residents/{a['resident_id']}/service-value")
            assert rv.status_code == 200 and rv.json()["total"] >= 75
            assert partner.get(f"{BASE_URL}/api/fin/service-value?month={m}").status_code == 403
            assert partner.get(f"{BASE_URL}/api/re/residents/{a['resident_id']}/service-value").status_code in (403, 404)
            wk = sa.get(f"{BASE_URL}/api/fin/service-value?week=2026-10-23")
            assert wk.status_code == 200
            print("week sv", wk.json()["pillars"], "month", d["pillars"])
        finally:
            DB.re_pillar_assignments.update_one({"id": a["id"]}, {"$set": old})
