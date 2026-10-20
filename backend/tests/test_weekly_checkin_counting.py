"""Weekly Check-In upgrades: prefill from paycheck, review-before-submit gate, 7-day counting + $15 session payout, summaries."""
import os
import uuid

import pytest
import requests
from pymongo import MongoClient

BASE_URL = os.environ.get("REACT_APP_BACKEND_URL").rstrip("/")
API = f"{BASE_URL}/api"
TIM = "74490b99-3db6-46ea-b815-2989fe133349"
ANDREW = "deca1816-c1e9-46b7-8105-fec506831842"
HEATHER = "988b98c4-307f-495f-bda3-7bdfd2fc0680"
CHARISSE = "9344682c-cb20-4533-9003-76e98fc0449e"
Z = [TIM, ANDREW, HEATHER]
STATE = {}


def _db():
    env = dict(line.strip().split("=", 1) for line in open("/app/backend/.env") if "=" in line and not line.startswith("#"))
    return MongoClient(env["MONGO_URL"].strip('"'))[env["DB_NAME"].strip('"')]


def _cleanup(db):
    ck_ids = [c["id"] for c in db.re_checkins.find({"resident_id": {"$in": Z}}, {"id": 1})]
    po_ids = [p["id"] for p in db.fin_session_payouts.find({"$or": [{"checkin_id": {"$in": ck_ids}}, {"resident_ids": {"$in": Z}, "source": "weekly_checkin"}]}, {"id": 1})]
    db.fin_transactions.delete_many({"reference_id": {"$in": po_ids}})
    db.fin_session_payouts.delete_many({"id": {"$in": po_ids}})
    db.re_checkins.delete_many({"resident_id": {"$in": Z}})
    db.re_resident_reviews.delete_many({"resident_id": {"$in": Z}})
    db.fin_paychecks.delete_many({"resident_id": {"$in": Z}, "notes": {"$regex": "^TEST_"}})


@pytest.fixture(scope="module")
def s():
    db = _db()
    _cleanup(db)
    r = requests.post(f"{API}/auth/login", json={"email": "qa.sa@theexchangealliance.org", "password": "QaSuper2026!x"}, timeout=30)
    assert r.status_code == 200, r.text
    ss = requests.Session()
    ss.headers.update({"Authorization": f"Bearer {r.json()['token']}"})
    STATE["me"] = ss.get(f"{API}/auth/me", timeout=30).json()
    STATE["sum0"] = ss.get(f"{API}/fin/session-payouts/summary", timeout=30).json()
    yield ss
    _cleanup(db)


def _pc(db, rid, end, gross, savings, status="verified"):
    db.fin_paychecks.insert_one({"id": str(uuid.uuid4()), "resident_id": rid, "pay_period_start": end, "pay_period_end": end, "gross_amount": gross,
                                 "split": {"tithe": 0, "rent": gross - savings, "case_management": 0, "savings": savings, "checking": 0},
                                 "employer": "TEST_Acme", "status": status, "notes": "TEST_pc", "created_at": "2026-10-18T00:00:00+00:00"})


def _ck(s, rid, day, **kw):
    r = s.post(f"{API}/re/checkins", json={"resident_id": rid, "checkin_date": day, "employment_status": "employed_full_time", "mood_rating": 4, **kw}, timeout=30)
    assert r.status_code == 201, r.text
    return r.json()


def _review(s, rid, *days):
    for d in days:
        _db().re_resident_reviews.insert_one({"id": "TEST_" + str(uuid.uuid4()), "resident_id": rid, "reviewed_at": f"{d}T09:00:00+00:00",
                                              "reviewed_by": {"id": "x", "name": "TEST"}, "summary": "TEST_dated"})
    r = s.post(f"{API}/re/residents/{rid}/reviews", json={"days": 7, "summary": "TEST_review summary", "note": "TEST_note"}, timeout=30)
    assert r.status_code == 200, r.text
    return r.json()


def _cover(s, cid, note="TEST_ area note"):
    """New rule: every not-ok profile area needs a >=5 char note before submit."""
    bad = [a["key"] for a in s.get(f"{API}/re/checkins/{cid}/areas", timeout=30).json()["areas"] if not a["ok"]]
    if bad:
        assert s.patch(f"{API}/re/checkins/{cid}/area-notes", json={"notes": {k: note for k in bad}}, timeout=30).status_code == 200


def _submit(s, cid):
    _cover(s, cid)
    return s.patch(f"{API}/re/checkins/{cid}/submit", timeout=30)


# --- prefill ---
def test_prefill_latest_non_voided(s):
    db = _db()
    _pc(db, TIM, "2026-10-09", 200, 20)
    _pc(db, TIM, "2026-10-16", 400, 50)
    _pc(db, TIM, "2026-10-17", 999, 99, status="voided")
    r = s.get(f"{API}/re/checkins/prefill", params={"resident_id": TIM, "checkin_date": "2026-10-16"}, timeout=30)
    assert r.status_code == 200, r.text
    d = r.json()
    for k in ("income_this_week", "savings_contribution", "paycheck", "review", "last_counted", "counts_from"):
        assert k in d
    assert d["income_this_week"] == 400 and d["savings_contribution"] == 50
    assert d["paycheck"]["pay_period_end"] == "2026-10-16" and d["paycheck"]["employer"] == "TEST_Acme"
    assert d["review"] is None and d["last_counted"] is None and d["counts_from"] is None


def test_prefill_no_paycheck(s):
    d = s.get(f"{API}/re/checkins/prefill", params={"resident_id": ANDREW}, timeout=30).json()
    assert d["income_this_week"] is None and d["paycheck"] is None


def test_prefill_real_resident_readonly(s):
    d = s.get(f"{API}/re/checkins/prefill", params={"resident_id": CHARISSE}, timeout=30).json()
    assert d["income_this_week"] == 300 and d["paycheck"]["pay_period_end"] == "2026-10-16"


def test_prefill_unknown_resident(s):
    assert s.get(f"{API}/re/checkins/prefill", params={"resident_id": "nope-xyz"}, timeout=30).status_code == 404


def test_prefill_no_auth():
    assert requests.get(f"{API}/re/checkins/prefill", params={"resident_id": TIM}, timeout=30).status_code in (401, 403)


# --- review gate (review is now one of the 10 check-in areas; a note can cover it) ---
def test_submit_blocked_without_review(s):
    c = _ck(s, HEATHER, "2026-10-10")
    STATE["heather_ck"] = c["id"]
    r = s.patch(f"{API}/re/checkins/{c['id']}/submit", timeout=30)
    assert r.status_code == 422
    assert "Weekly Review" in r.json()["detail"] and "Review every area" in r.json()["detail"]
    assert s.get(f"{API}/re/checkins/{c['id']}", timeout=30).json()["status"] == "draft"


def test_submit_blocked_with_stale_review(s):
    db = _db()
    db.re_resident_reviews.insert_one({"id": "TEST_" + str(uuid.uuid4()), "resident_id": HEATHER, "reviewed_at": "2026-10-01T10:00:00+00:00",
                                       "reviewed_by": {"id": "x", "name": "TEST"}, "summary": "TEST_old"})
    assert s.patch(f"{API}/re/checkins/{STATE['heather_ck']}/submit", timeout=30).status_code == 422


def test_submit_ok_with_inserted_review(s):
    db = _db()
    db.re_resident_reviews.insert_one({"id": "TEST_" + str(uuid.uuid4()), "resident_id": HEATHER, "reviewed_at": "2026-10-05T10:00:00+00:00",
                                       "reviewed_by": {"id": "x", "name": "TEST"}, "summary": "TEST_ok"})
    p = s.get(f"{API}/re/checkins/prefill", params={"resident_id": HEATHER, "checkin_date": "2026-10-10"}, timeout=30).json()
    assert p["review"]["reviewed_at"].startswith("2026-10-05")
    rv = next(a for a in s.get(f"{API}/re/checkins/{STATE['heather_ck']}/areas", timeout=30).json()["areas"] if a["key"] == "review")
    assert rv["ok"] is True
    r = _submit(s, STATE['heather_ck'])
    assert r.status_code == 200, r.text
    assert r.json()["status"] == "submitted" and r.json()["counted"] is True


# --- counting + payout ---
def test_first_checkin_counted_with_payout(s):
    _review(s, TIM, "2026-10-10", "2026-10-16", "2026-10-24")
    c = _ck(s, TIM, "2026-10-10", income_this_week=400, savings_contribution=50)
    r = _submit(s, c['id'])
    assert r.status_code == 200, r.text
    d = r.json()
    assert d["counted"] is True and d["program_cost"] == 30 and d["payout_amount"] == 15 and d["in_kind_amount"] == 15
    assert d["not_counted_reason"] is None and isinstance(d.get("payout_id"), str)
    STATE["tim1"], STATE["po1"] = d, d["payout_id"]
    po = s.get(f"{API}/fin/session-payouts/{d['payout_id']}", timeout=30).json()
    assert po["gross_amount"] == 15 and po["program_cost"] == 30 and po["in_kind_amount"] == 15
    assert po["status"] == "draft" and po["source"] == "weekly_checkin" and po["checkin_id"] == c["id"]
    assert po["staff_id"] == d["completed_by"]["id"] == STATE["me"]["id"]
    assert po["resident_ids"] == [TIM] and po["session_date"] == "2026-10-10"


def test_prefill_after_counted(s):
    d = s.get(f"{API}/re/checkins/prefill", params={"resident_id": TIM, "checkin_date": "2026-10-16"}, timeout=30).json()
    assert d["last_counted"] == "2026-10-10" and d["counts_from"] == "2026-10-17"
    assert d["review"] is not None


def test_second_checkin_under_7_days_not_counted(s):
    c = _ck(s, TIM, "2026-10-16")
    d = _submit(s, c['id']).json()
    assert d["status"] == "submitted" and d["counted"] is False
    assert d["program_cost"] == 0 and d["payout_amount"] == 0 and d.get("payout_id") is None
    assert "6 days" in d["not_counted_reason"] and "2026-10-10" in d["not_counted_reason"]
    assert _db().fin_session_payouts.count_documents({"checkin_id": c["id"]}) == 0


def test_third_checkin_after_7_days_counted(s):
    c = _ck(s, TIM, "2026-10-24")
    d = _submit(s, c['id']).json()
    assert d["counted"] is True and d["payout_id"]
    assert _db().fin_session_payouts.count_documents({"checkin_id": c["id"], "status": "draft"}) == 1


def test_exactly_7_days_counted(s):
    _review(s, ANDREW, "2026-10-10", "2026-10-17")
    a = _submit(s, _ck(s, ANDREW, '2026-10-10')['id']).json()
    b = _submit(s, _ck(s, ANDREW, '2026-10-17')['id']).json()
    assert a["counted"] is True and b["counted"] is True


def test_resubmit_conflict(s):
    assert s.patch(f"{API}/re/checkins/{STATE['tim1']['id']}/submit", timeout=30).status_code == 409


# --- approve + pay via existing endpoints ---
def test_payout_approve_and_pay(s):
    pid = STATE["po1"]
    r = s.patch(f"{API}/fin/session-payouts/{pid}/approve", json={"note": "TEST"}, timeout=30)
    assert r.status_code == 200, r.text
    assert r.json()["status"] == "approved"
    r = s.patch(f"{API}/fin/session-payouts/{pid}/pay", json={"note": "TEST"}, timeout=30)
    assert r.status_code == 200, r.text
    assert r.json()["status"] == "paid" and r.json()["ledger_txn_id"]


# --- summary + capability metric ---
def test_summary_checkins(s):
    d = s.get(f"{API}/fin/session-payouts/summary", timeout=30).json()
    c0 = STATE["sum0"]["checkins"]
    ck = d["checkins"]
    assert set(ck) >= {"counted", "program_cost", "payout", "in_kind"}
    # counted: heather 1, tim 2, andrew 2 = 5
    assert ck["counted"] - c0["counted"] == 5
    assert ck["program_cost"] - c0["program_cost"] == 150
    assert ck["payout"] - c0["payout"] == 75 and ck["in_kind"] - c0["in_kind"] == 75


def test_capability_metric_cap_fin_06(s):
    m = requests.get(f"{API}/nex-os/capability-metrics", timeout=30).json()["metrics"]["cap_fin_06"]["metric"]
    assert "CHECK-INS" in m and "COST" in m and "IN-KIND" in m
    ck = s.get(f"{API}/fin/session-payouts/summary", timeout=30).json()["checkins"]
    assert f"{ck['counted']} CHECK-INS" in m
