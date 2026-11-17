# Iter 349: every paycheck must have an invoice — POST /api/fin/labor-invoices auto-logs the paycheck (pc_sync),
# pay_date for the Sun→Sat work week lands on the roster Friday, paychecks-owed excludes the logged line; regression guards.
import os
import pytest
import requests
from pymongo import MongoClient

BASE_URL = os.environ.get("REACT_APP_BACKEND_URL").rstrip("/")
RID = "7e57ead0-0000-4000-8000-00000000a348"  # TEST_PCInv QA (temp resident, re-activated for this run)
LIFE = "a59e5054-228a-43d4-82fd-8ae807cd0f4b"  # LIFE LLC / OUTSIDE SOURCE INCOME vendor
T = 120


def _db():
    env = dict(l.strip().split("=", 1) for l in open("/app/backend/.env") if "=" in l and not l.startswith("#"))
    return MongoClient(env["MONGO_URL"].strip('"'))[env["DB_NAME"].strip('"')]


@pytest.fixture(scope="module")
def s():
    r = requests.post(f"{BASE_URL}/api/auth/sign-in", json={"identifier": "qa.sa@theexchangealliance.org", "pin": "246810"}, timeout=60)
    if r.status_code != 200:
        pytest.skip(f"login failed {r.status_code}")
    ss = requests.Session()
    tok = r.json().get("token") or r.json().get("access_token")
    if tok:
        ss.headers["Authorization"] = f"Bearer {tok}"
    ss.cookies.update(r.cookies)
    return ss


@pytest.fixture(scope="module")
def made(s):
    d = {"pcs": [], "invs": []}
    yield d
    db = _db()
    for iid in d["invs"]:
        for ln in db.fin_invoice_lines.find({"invoice_id": iid}, {"_id": 0, "paycheck_id": 1}):
            if ln.get("paycheck_id"):
                d["pcs"].append(ln["paycheck_id"])
        r = s.patch(f"{BASE_URL}/api/fin/invoices/{iid}/void", json={"void_reason": "TEST_ iter349 cleanup"}, timeout=T)
        print("void inv", iid, r.status_code, r.text[:120])
    for pid in set(d["pcs"]):
        g = s.get(f"{BASE_URL}/api/fin/paychecks/{pid}", timeout=T)
        st = g.json().get("status") if g.status_code == 200 else None
        if st == "voided":
            continue
        if st == "verified":
            r = s.post(f"{BASE_URL}/api/fin/paychecks/{pid}/void-posted", json={"notes": "TEST_ iter349 cleanup"}, timeout=T)
        else:
            r = s.patch(f"{BASE_URL}/api/fin/paychecks/{pid}/void", json={"notes": "TEST_ iter349 cleanup"}, timeout=T)
        print("void pc", pid, st, r.status_code, r.text[:120])


def _pc(**kw):
    b = {"resident_id": RID, "pay_period_start": "2025-01-04", "pay_period_end": "2025-01-10", "employer": "TEST_Emp", "gross_amount": 50,
         "split": {"rent": 50}, "entry": "paycheck_intake", "notes": "TEST_ iter349", "received": {"check": 50, "cash": 0}}
    b.update(kw)
    return b


def test_invoice_autologs_paycheck(s, made):
    body = {"vendor_id": LIFE, "period_start": "2026-11-08", "period_end": "2026-11-14", "invoice_date": "2026-11-14",
            "lines": [{"resident_id": RID, "reg_hours": 10, "ot_hours": 0, "pay_rate": 12, "bill_rate": 15}]}
    r = s.post(f"{BASE_URL}/api/fin/labor-invoices", json=body, timeout=T)
    print(r.status_code, r.text[:300])
    assert r.status_code in (200, 201), r.text[:300]
    inv = r.json()
    made["invs"].append(inv["id"])
    assert inv["pay_date"] == "2026-11-20"  # Sun→Sat work week pays on the roster week's Friday
    db = _db()
    ln = db.fin_invoice_lines.find_one({"invoice_id": inv["id"], "resident_id": RID}, {"_id": 0})
    assert ln and ln.get("paycheck_id"), f"line has no paycheck_id: {ln}"
    made["pcs"].append(ln["paycheck_id"])
    g = s.get(f"{BASE_URL}/api/fin/paychecks/{ln['paycheck_id']}", timeout=T)
    assert g.status_code == 200
    pc = g.json()
    print("pc", {k: pc.get(k) for k in ("status", "gross_amount", "source", "invoice_id", "invoice_line_id", "pay_period_end")})
    assert pc["resident_id"] == RID and abs(pc["gross_amount"] - 120) < 0.01
    assert pc["status"] != "voided"
    made["inv"] = inv


def test_paychecks_owed_excludes_logged_line(s, made):
    inv = made.get("inv") or pytest.skip("no invoice")
    r = s.get(f"{BASE_URL}/api/fin/paychecks-owed", timeout=T)
    assert r.status_code == 200
    ids = [o["invoice_id"] for o in r.json().get("owed", [])]
    assert inv["id"] not in ids


def test_duplicate_week_invoice_409(s, made):
    made.get("inv") or pytest.skip("no invoice")
    body = {"vendor_id": LIFE, "period_start": "2026-11-08", "period_end": "2026-11-14", "invoice_date": "2026-11-14",
            "lines": [{"resident_id": RID, "reg_hours": 1, "pay_rate": 12, "bill_rate": 15}]}
    r = s.post(f"{BASE_URL}/api/fin/labor-invoices", json=body, timeout=T)
    print(r.status_code, r.text[:200])
    if r.status_code in (200, 201):
        made["invs"].append(r.json()["id"])
    assert r.status_code == 409


@pytest.mark.parametrize("src", ["employer_paycheck", "outside_income"])
def test_typed_paycheck_blocked(s, src):
    r = s.post(f"{BASE_URL}/api/fin/paychecks", json=_pc(source=src), timeout=T)
    assert r.status_code == 422
    assert "Every paycheck must come from an invoice" in r.json()["detail"]


def test_cash_payment_allowed(s, made):
    r = s.post(f"{BASE_URL}/api/fin/paychecks", json=_pc(source="cash_payment", received={"check": 0, "cash": 50}), timeout=T)
    assert r.status_code == 201, r.text[:300]
    made["pcs"].append(r.json()["id"])
    assert r.json()["source"] == "cash_payment"


def test_legacy_backfill_allowed(s, made):
    r = s.post(f"{BASE_URL}/api/fin/paychecks", json=_pc(source="employer_paycheck", legacy_backfill=True, received=None, pay_period_start="2024-12-28",
                                                         pay_period_end="2025-01-03", gross_amount=61, split={"rent": 61}), timeout=T)
    assert r.status_code == 201, r.text[:300]
    made["pcs"].append(r.json()["id"])
