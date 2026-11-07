# Expected paychecks: entries logged via Paycheck Intake read as posted (iteration 325)
import os
import pytest
import requests

BASE_URL = os.environ.get("REACT_APP_BACKEND_URL").rstrip("/")
TINA = "9423e474-7a2c-4974-a78d-39e6d84e2e75"
DUSTIN = "bf5c9736-ad98-49d0-a828-4be093142b67"


@pytest.fixture(scope="module")
def s():
    r = requests.post(f"{BASE_URL}/api/auth/sign-in", json={"identifier": "qa.sa@theexchangealliance.org", "pin": "246810"})
    if r.status_code != 200:
        pytest.skip("SA sign-in failed")
    ses = requests.Session()
    ses.headers["Authorization"] = f"Bearer {r.json().get('token') or r.json().get('access_token')}"
    return ses


def test_tina_logged_entries_posted(s):
    rows = s.get(f"{BASE_URL}/api/fin/expected-paychecks", params={"resident_id": TINA, "status": "all"}).json()["entries"]
    by_amt = {e["amount"]: e for e in rows}
    for amt in (497.75, 467.25):
        assert by_amt[amt]["status"] == "posted"
        assert isinstance(by_amt[amt].get("paycheck_id"), str)


def test_tina_default_none(s):
    assert s.get(f"{BASE_URL}/api/fin/expected-paychecks", params={"resident_id": TINA}).json()["entries"] == []


def test_dustin_has_expected(s):
    rows = s.get(f"{BASE_URL}/api/fin/expected-paychecks", params={"resident_id": DUSTIN}).json()["entries"]
    assert {e["pay_date"] for e in rows} >= {"2026-10-30", "2026-11-06"}
    assert all(e["status"] == "expected" and "_id" not in e for e in rows)


def test_week_invoices_for_dustin(s):
    d = s.get(f"{BASE_URL}/api/fin/residents", params={"status": "all", "week_start": "2026-10-24"}).json()
    assert d["week"]["start"] == "2026-10-24" and d["week"]["end"] == "2026-10-30"
    r = next(x for x in d["residents"] if x["id"] == DUSTIN)
    assert r.get("week_invoices"), "Dustin should have a week invoice line for 10-24 → 10-30"


def test_requires_auth():
    assert requests.get(f"{BASE_URL}/api/fin/expected-paychecks", params={"resident_id": TINA}).status_code in (401, 403)
