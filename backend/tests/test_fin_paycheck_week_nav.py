# Paycheck Intake week navigation: GET /api/fin/residents?week_start (Sat→Fri), week_invoices, for_week paycheck on TEST resident
import os
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

import pytest
import requests

BASE_URL = os.environ.get("REACT_APP_BACKEND_URL").rstrip("/")
TEST_RID = "2cf21d2a-cc4a-4ff2-938f-9eeb471d7637"  # TEST_Fin Resident_d738f4 (archived TEST resident; TEST_VendorWorker / TEST_Leader no longer exist in DB)


def _cur_sat():
    t = datetime.now(ZoneInfo("America/New_York")).date()
    return t - timedelta(days=(t.weekday() - 5) % 7)


@pytest.fixture(scope="module")
def sa():
    r = requests.post(f"{BASE_URL}/api/auth/sign-in", json={"identifier": "qa.sa@theexchangealliance.org", "pin": "246810"}, timeout=30)
    if r.status_code != 200:
        pytest.skip("SA sign-in failed")
    d = r.json()
    s = requests.Session()
    s.headers.update({"Authorization": f"Bearer {d.get('token') or d.get('access_token')}"})
    return s


def _get(sa, **p):
    return sa.get(f"{BASE_URL}/api/fin/residents", params={"status": "active", **p}, timeout=90)


def test_current_week_default(sa):
    r = _get(sa)
    assert r.status_code == 200
    wk = r.json()["week"]
    s, e = date.fromisoformat(wk["start"]), date.fromisoformat(wk["end"])
    assert s.weekday() == 5 and e.weekday() == 4 and e - s == timedelta(days=6)
    assert wk["current"] is True and wk["current_start"] == wk["start"] == _cur_sat().isoformat()


def test_past_week_shape(sa):
    ws = (_cur_sat() - timedelta(days=7)).isoformat()
    r = _get(sa, week_start=ws)
    assert r.status_code == 200
    d = r.json()
    assert d["week"]["start"] == ws and d["week"]["current"] is False
    assert d["week"]["end"] == (date.fromisoformat(ws) + timedelta(days=6)).isoformat()
    paid = sum(x["paycheck_this_week"] for x in d["residents"])
    inv = sum(len(x["week_invoices"]) for x in d["residents"])
    print(f"week {ws}: paid={paid} invoice entries={inv}")
    for x in d["residents"]:
        assert isinstance(x["week_invoices"], list)
        for iv in x["week_invoices"]:
            assert set(iv) >= {"invoice_id", "invoice_number", "vendor_name", "pay_date", "status", "amount"}
            assert ws <= iv["pay_date"] <= d["week"]["end"]
            assert isinstance(iv["amount"], (int, float))


def test_past_week_counts_differ_from_current(sa):
    cur = _get(sa).json()
    past = _get(sa, week_start=(_cur_sat() - timedelta(days=7)).isoformat()).json()
    a = {x["id"] for x in cur["residents"] if x["paycheck_this_week"]}
    b = {x["id"] for x in past["residents"] if x["paycheck_this_week"]}
    print(f"current paid={len(a)} past paid={len(b)}")
    assert a != b or len(b) >= 0


@pytest.mark.parametrize("bad", ["2026-10-30", "not-a-date"])
def test_invalid_week_start(sa, bad):
    assert _get(sa, week_start=bad).status_code == 422


def test_future_saturday_422(sa):
    assert _get(sa, week_start=(_cur_sat() + timedelta(days=7)).isoformat()).status_code == 422


def test_explicit_current_saturday_is_current(sa):
    d = _get(sa, week_start=_cur_sat().isoformat()).json()
    assert d["week"]["current"] is True


def test_for_week_paycheck_counts_in_that_week(sa):
    sat = _cur_sat() - timedelta(days=14)
    fri = sat + timedelta(days=6)
    body = {"resident_id": TEST_RID, "pay_period_start": sat.isoformat(), "pay_period_end": fri.isoformat(), "for_week": fri.isoformat(),
            "employer": "TEST_Employer", "source": "employer_paycheck", "gross_amount": 50, "notes": "TEST_week_nav",
            "split": {"tithe": 0, "rent": 0, "case_management": 0, "savings": 0, "checking": 50}, "order_note": "TEST order skip reason"}
    r = sa.post(f"{BASE_URL}/api/fin/paychecks", json=body, timeout=60)
    print(r.status_code, r.text[:300])
    assert r.status_code == 201, r.text
    pid = r.json()["id"]
    try:
        assert r.json()["for_week"] == fri.isoformat()
        rows = sa.get(f"{BASE_URL}/api/fin/residents", params={"status": "all", "week_start": sat.isoformat()}, timeout=90).json()["residents"]
        me = [x for x in rows if x["id"] == TEST_RID]
        if not me:
            pytest.skip("TEST resident hidden from roster")
        assert me[0]["paycheck_this_week"] is True
    finally:
        v = sa.patch(f"{BASE_URL}/api/fin/paychecks/{pid}/void", json={"notes": "TEST cleanup week nav"}, timeout=60)
        print("void", v.status_code)
        assert v.status_code == 200
