# Iter 348: every paycheck must come from an invoice — POST /api/fin/paychecks guard, cash payment + legacy backfill still allowed, portal 410
import os
import pytest
import requests

BASE_URL = os.environ.get("REACT_APP_BACKEND_URL").rstrip("/")
RID = "7e57ead0-0000-4000-8000-00000000a348"  # TEST_PCInv QA (temp resident created by T1 iter348; TEST_Leader QA no longer exists)
T = 120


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
    ids = []
    yield ids
    for pid in ids:  # cleanup: void what we created
        g = s.get(f"{BASE_URL}/api/fin/paychecks/{pid}", timeout=T)
        st = g.json().get("status") if g.status_code == 200 else None
        if st == "verified":
            r = s.post(f"{BASE_URL}/api/fin/paychecks/{pid}/void-posted", json={"notes": "TEST_ iter348 cleanup"}, timeout=T)
        else:
            r = s.patch(f"{BASE_URL}/api/fin/paychecks/{pid}/void", json={"notes": "TEST_ iter348 cleanup"}, timeout=T)
        print("cleanup", pid, st, r.status_code, r.text[:150])


def _body(**kw):
    b = {"resident_id": RID, "pay_period_start": "2025-01-04", "pay_period_end": "2025-01-10", "employer": "TEST_Emp", "gross_amount": 50,
         "split": {"rent": 50}, "entry": "paycheck_intake", "notes": "TEST_ iter348", "received": {"check": 50, "cash": 0}}
    b.update(kw)
    return b


@pytest.mark.parametrize("src", ["employer_paycheck", "outside_income"])
def test_typed_paycheck_blocked(s, src):
    r = s.post(f"{BASE_URL}/api/fin/paychecks", json=_body(source=src), timeout=T)
    print(r.status_code, r.text[:300])
    assert r.status_code == 422
    assert "Every paycheck must come from an invoice" in r.json()["detail"]
    assert "LIFE LLC / OUTSIDE SOURCE INCOME" in r.json()["detail"]


def test_cash_payment_allowed(s, made):
    r = s.post(f"{BASE_URL}/api/fin/paychecks", json=_body(source="cash_payment", received={"check": 0, "cash": 50}), timeout=T)
    print(r.status_code, r.text[:400])
    assert r.status_code == 201, r.text[:300]
    d = r.json()
    made.append(d["id"])
    assert d["source"] == "cash_payment" and abs(d["gross_amount"] - 50) < 0.01


def test_legacy_backfill_allowed(s, made):
    r = s.post(f"{BASE_URL}/api/fin/paychecks", json=_body(source="employer_paycheck", legacy_backfill=True, received=None, pay_period_start="2024-12-28", pay_period_end="2025-01-03", gross_amount=61, split={"rent": 61}), timeout=T)
    print(r.status_code, r.text[:400])
    assert r.status_code == 201, r.text[:300]
    made.append(r.json()["id"])
    assert r.json().get("legacy_backfill") in (True, None)


def test_portal_self_report_gone(s):
    r = s.post(f"{BASE_URL}/api/lp/portal/resident/financials/paychecks", json={"gross_amount": 10, "pay_period_start": "2025-01-04", "pay_period_end": "2025-01-10", "employer": "TEST_"}, timeout=T)
    print(r.status_code, r.text[:200])
    assert r.status_code == 410
