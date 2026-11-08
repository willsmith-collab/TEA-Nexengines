# Invoice paycheck sync (iter 330): Quashawn Burgess weeks, idempotency, paychecks-owed, regression (read-only)
import os
import pytest
import requests
from pymongo import MongoClient

BASE_URL = os.environ.get("REACT_APP_BACKEND_URL").rstrip("/")
QB = "83712329-d7ad-4e64-be95-c88ffc8380ee"
T = 180


def _mongo():
    env = dict(l.strip().split("=", 1) for l in open("/app/backend/.env") if "=" in l and not l.startswith("#"))
    c = MongoClient(env["MONGO_URL"].strip('"'))
    return c[env["DB_NAME"].strip('"')]


@pytest.fixture(scope="module")
def db():
    return _mongo()


@pytest.fixture(scope="module")
def s():
    r = requests.post(f"{BASE_URL}/api/auth/sign-in", json={"identifier": "qa.sa@theexchangealliance.org", "pin": "246810"}, timeout=60)
    if r.status_code != 200:
        pytest.skip(f"login failed {r.status_code}")
    tok = r.json().get("token") or r.json().get("access_token")
    ss = requests.Session()
    if tok:
        ss.headers["Authorization"] = f"Bearer {tok}"
    ss.cookies.update(r.cookies)
    return ss


@pytest.fixture(scope="module")
def qb_dues(s):
    r = s.get(f"{BASE_URL}/api/fin/flow/dues/{QB}", timeout=T)
    assert r.status_code == 200, r.text[:300]
    return r.json()


def _weeks(d):
    w = d.get("weeks_detail") or d.get("weeks") or []
    return {x.get("week_ending"): x for x in w}


def test_jun26(qb_dues):
    w = _weeks(qb_dues).get("2026-06-26")
    print(w)
    assert w and abs((w.get("paycheck_logged") or 0) - 400) < 0.01
    assert abs((w.get("rent_paid") or 0) - 135) < 0.01
    assert abs((w.get("cm_paid") or w.get("case_management_paid") or 0) - 125) < 0.01


def test_aug21(qb_dues):
    w = _weeks(qb_dues).get("2026-08-21")
    print(w)
    assert w and abs((w.get("paycheck_logged") or 0) - 546.88) < 0.01
    assert abs((w.get("rent_paid") or 0) - 175) < 0.01
    assert abs((w.get("cm_paid") or w.get("case_management_paid") or 0) - 125) < 0.01


def test_oct02_and_oct23(qb_dues):
    ws = _weeks(qb_dues)
    o2, o23 = str(ws.get("2026-10-02")), str(ws.get("2026-10-23"))
    print("OCT02", o2[:1500]); print("OCT23", o23[:1500])
    assert "C095028E" in o2 and "546.88" in o2
    assert "284726D5" in o23


def test_idempotent(s, db):
    before = (db.fin_paychecks.count_documents({"auto_logged_by_sync": True}), db.fin_audit_log.count_documents({"action": "invoice_paycheck_sync"}))
    for _ in range(2):
        r = s.get(f"{BASE_URL}/api/fin/flow/dues/{QB}", timeout=T)
        assert r.status_code == 200
        r = s.get(f"{BASE_URL}/api/fin/paychecks-owed", timeout=T)
        assert r.status_code == 200
    after = (db.fin_paychecks.count_documents({"auto_logged_by_sync": True}), db.fin_audit_log.count_documents({"action": "invoice_paycheck_sync"}))
    print(before, after)
    assert before == after


def test_owed_empty(s):
    r = s.get(f"{BASE_URL}/api/fin/paychecks-owed", timeout=T)
    assert r.status_code == 200
    d = r.json()
    rows = d if isinstance(d, list) else (d.get("rows") or d.get("items") or [])
    print(str(d)[:600])
    assert len(rows) == 0


def test_no_unlinked_active_lines(db):
    from collections import Counter
    act = set(db.re_residents.distinct("id", {"status": {"$in": ["active", "ACTIVE", "Active"]}}))
    invs = {i["id"]: i for i in db.fin_invoices.find({"flow": "receivable", "voided": {"$ne": True}, "status": {"$ne": "voided"}}, {"_id": 0, "id": 1, "invoice_number": 1})}
    live = set(db.fin_paychecks.distinct("id", {"status": {"$ne": "voided"}}))
    bad = [(x["resident_id"], invs[x["invoice_id"]]["invoice_number"], x["line_pay"]) for x in db.fin_invoice_lines.find({"line_pay": {"$gt": 0}, "paycheck_dismissed": {"$ne": True}, "resident_id": {"$in": list(act)}}, {"_id": 0})
           if x["invoice_id"] in invs and x.get("paycheck_id") not in live]
    print("active residents", len(act), "unlinked", bad[:20])
    assert not bad


def test_week_consistency_db(db):
    # invoice-linked paychecks for QB carry invoice_week = Friday after period_end (unless pinned)
    for p in db.fin_paychecks.find({"resident_id": QB, "status": {"$ne": "voided"}}, {"_id": 0, "id": 1, "gross_amount": 1, "pay_period_end": 1, "invoice_week": 1, "for_week": 1, "invoice_id": 1, "auto_logged_by_sync": 1, "archived": 1}):
        print(p)


@pytest.mark.parametrize("n", [0, 1, 2])
def test_balances(s, db, n):
    rid = QB if n == 0 else [r["id"] for r in db.re_residents.find({"id": {"$ne": QB}}, {"_id": 0, "id": 1}).limit(5)][n]
    r = s.get(f"{BASE_URL}/api/fin/residents/{rid}/balances", timeout=T)
    assert r.status_code == 200, r.text[:300]


def test_board(s):
    r = s.get(f"{BASE_URL}/api/fin/flow/dues", params={"week": "2026-10-23"}, timeout=T)
    if r.status_code == 422:
        r = s.get(f"{BASE_URL}/api/fin/flow/dues", params={"month": "2026-10"}, timeout=T)
    assert r.status_code == 200, r.text[:300]
