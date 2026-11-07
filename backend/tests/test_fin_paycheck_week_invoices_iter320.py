# Paycheck Intake week_invoices: sorted by pay_date, multi-invoice rows, and line_pay=0 is not replaced by line_total
import os
import uuid

import pytest
import requests
from pymongo import MongoClient

BASE_URL = os.environ.get("REACT_APP_BACKEND_URL").rstrip("/")
TEST_RID = "2cf21d2a-cc4a-4ff2-938f-9eeb471d7637"  # TEST_Fin Resident_d738f4 (archived TEST resident)
WEEK = "2026-10-31"


def _db():
    env = {}
    for ln in open("/app/backend/.env"):
        if "=" in ln:
            k, v = ln.strip().split("=", 1)
            env[k] = v.strip('"')
    return MongoClient(env["MONGO_URL"])[env["DB_NAME"]]


@pytest.fixture(scope="module")
def sa():
    r = requests.post(f"{BASE_URL}/api/auth/sign-in", json={"identifier": "qa.sa@theexchangealliance.org", "pin": "246810"}, timeout=30)
    if r.status_code != 200:
        pytest.skip("SA sign-in failed")
    d = r.json()
    s = requests.Session()
    s.headers.update({"Authorization": f"Bearer {d.get('token') or d.get('access_token')}"})
    return s


def _get(sa, status="active", week=WEEK):
    r = sa.get(f"{BASE_URL}/api/fin/residents", params={"status": status, "week_start": week}, timeout=90)
    assert r.status_code == 200, r.text
    return r.json()


def test_week_invoices_sorted_by_pay_date(sa):
    d = _get(sa)
    multi = [x for x in d["residents"] if len(x["week_invoices"]) > 1]
    print("multi-invoice residents:", [(x["first_name"], x["last_name"], len(x["week_invoices"])) for x in multi])
    assert multi, "expected residents with >1 invoice in week 2026-10-31"
    for x in d["residents"]:
        dates = [iv["pay_date"] for iv in x["week_invoices"]]
        assert dates == sorted(dates), (x["first_name"], dates)
        ids = [iv["invoice_id"] for iv in x["week_invoices"]]
        assert len(ids) == len(set(ids)), "one entry per invoice"


def test_holly_marcus_has_multiple_invoices(sa):
    d = _get(sa)
    h = [x for x in d["residents"] if x["first_name"].startswith("Holly") and x["last_name"].startswith("Marcus")]
    assert h, "Holly Marcus not in active roster"
    print("Holly:", h[0]["week_invoices"])
    assert len(h[0]["week_invoices"]) >= 2


@pytest.fixture
def zero_pay_invoice():
    db = _db()
    inv_id, ln1, ln2 = f"TEST_{uuid.uuid4()}", f"TEST_{uuid.uuid4()}", f"TEST_{uuid.uuid4()}"
    vendor = db.fin_vendors.find_one({}, {"_id": 0, "id": 1}) if "fin_vendors" in db.list_collection_names() else None
    db.fin_invoices.insert_one({"id": inv_id, "vendor_id": (vendor or {}).get("id", "none"), "flow": "receivable", "invoice_number": "TEST_ZERO",
                                "pay_date": "2026-11-02", "status": "approved", "voided": False, "resident_ids": [TEST_RID], "total_amount": 50.0})
    db.fin_invoice_lines.insert_many([
        {"id": ln1, "invoice_id": inv_id, "resident_id": TEST_RID, "line_pay": 0, "line_total": 50.0},
        {"id": ln2, "invoice_id": inv_id, "resident_id": TEST_RID, "line_pay": None, "line_total": 7.5},
    ])
    yield inv_id
    db.fin_invoice_lines.delete_many({"id": {"$in": [ln1, ln2]}})
    db.fin_invoices.delete_one({"id": inv_id})


def test_line_pay_zero_not_replaced(sa, zero_pay_invoice):
    row = None
    for st in ("archived", "all"):
        d = _get(sa, status=st)
        row = next((x for x in d["residents"] if x["id"] == TEST_RID), None)
        if row:
            break
    assert row, "TEST resident not returned"
    iv = next(i for i in row["week_invoices"] if i["invoice_id"] == zero_pay_invoice)
    print("zero-pay invoice:", iv)
    # line_pay 0 contributes 0 (not 50); legacy line_pay None falls back to line_total 7.5
    assert iv["amount"] == 7.5
