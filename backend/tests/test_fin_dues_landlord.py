# Finance dues: rent owed to landlord = rent collected (paycheck splits) - landlord checks (fin_landlord_escrow debits)
import os
import pytest
import requests

BASE_URL = os.environ.get("REACT_APP_BACKEND_URL").rstrip("/")


@pytest.fixture(scope="module")
def s():
    r = requests.post(f"{BASE_URL}/api/auth/sign-in", json={"identifier": "qa.sa@theexchangealliance.org", "pin": "246810"})
    if r.status_code != 200:
        pytest.skip(f"sign-in failed {r.status_code}")
    tok = r.json().get("token") or r.json().get("access_token")
    ss = requests.Session()
    ss.headers.update({"Authorization": f"Bearer {tok}"})
    return ss


def get(s, **p):
    r = s.get(f"{BASE_URL}/api/fin/flow/dues", params=p)
    assert r.status_code == 200, r.text
    return r.json()["to_date"]


def test_october_totals(s):
    t = get(s, month="2026-10")
    # iter 180: rent_collected is settled rent from the invoice-first dues model
    assert t["landlord_paid"] == 24471.06
    assert t["owed_to_landlord"] == round(t["rent_collected"] - t["landlord_paid"], 2)
    assert len(t["landlord_checks"]) == 13


def test_checks_shape_and_order(s):
    c = get(s, month="2026-10")["landlord_checks"]
    for x in c:
        assert set(["id", "date", "amount", "notes", "legacy"]) <= set(x)
        assert isinstance(x["legacy"], bool) and len(x["date"]) == 10
    ds = [x["date"] for x in c]
    assert ds == sorted(ds, reverse=True)
    assert round(sum(x["amount"] for x in c), 2) == 24471.06


def test_august_running_balance(s):
    t = get(s, month="2026-08")
    assert len(t["landlord_checks"]) == 11
    assert t["landlord_paid"] == 16846.06
    assert t["owed_to_landlord"] == round(t["rent_collected"] - t["landlord_paid"], 2)
    assert all(x["date"] <= "2026-08-31" for x in t["landlord_checks"])


def test_week_running_balance(s):
    t = get(s, week="2026-09-18")
    assert len(t["landlord_checks"]) == 11
    assert t["owed_to_landlord"] == round(t["rent_collected"] - t["landlord_paid"], 2)


def test_week_after_sep21_check(s):
    t = get(s, week="2026-09-25")
    assert len(t["landlord_checks"]) == 12
    assert t["landlord_paid"] == round(16846.06 + 4775, 2)


def test_partner_forbidden():
    r = requests.post(f"{BASE_URL}/api/auth/sign-in", json={"identifier": "qa.partner@theexchangealliance.org", "pin": "123456"})
    if r.status_code != 200:
        pytest.skip("partner sign-in failed")
    tok = r.json().get("token") or r.json().get("access_token")
    r2 = requests.get(f"{BASE_URL}/api/fin/flow/dues", params={"month": "2026-10"}, headers={"Authorization": f"Bearer {tok}"})
    assert r2.status_code == 403
