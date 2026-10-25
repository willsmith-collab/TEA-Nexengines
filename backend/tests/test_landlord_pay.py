# Pay landlord (fin/landlord/pay) – screen, validation, record + void round trip
import os
from datetime import datetime
from zoneinfo import ZoneInfo
import pytest
import requests

BASE_URL = os.environ.get("REACT_APP_BACKEND_URL").rstrip("/")
API = f"{BASE_URL}/api/fin/landlord/pay"


def _tok(ident, pin):
    r = requests.post(f"{BASE_URL}/api/auth/sign-in", json={"identifier": ident, "pin": pin}, timeout=30)
    if r.status_code != 200:
        pytest.skip(f"sign-in failed {r.status_code}")
    d = r.json()
    return d.get("token") or d.get("access_token")


@pytest.fixture(scope="module")
def sa():
    s = requests.Session()
    s.headers["Authorization"] = f"Bearer {_tok('qa.sa@theexchangealliance.org', '246810')}"
    return s


@pytest.fixture(scope="module")
def partner():
    s = requests.Session()
    s.headers["Authorization"] = f"Bearer {_tok('qa.partner@theexchangealliance.org', '123456')}"
    return s


def today():
    return datetime.now(ZoneInfo("America/New_York")).strftime("%Y-%m-%d")


def test_screen(sa):
    r = sa.get(API, timeout=60)
    assert r.status_code == 200, r.text
    d = r.json()
    o = d["owed"]
    for k in ("rent_collected", "landlord_paid", "deducted", "owed_to_landlord", "since"):
        assert k in o
    assert o["since"] == "2026-05-01"
    assert abs(o["rent_collected"] - o["landlord_paid"] - o["deducted"] - o["owed_to_landlord"]) < 0.02
    names = {x["name"] for x in d["landlords"]}
    print("landlords", names, "owed", o, "residents", len(d["residents"]))
    assert "Kingston Plantation / Hilton Myrtle Beach Resort" in names
    assert d["methods"] == ["check", "ach", "cash", "money_order", "card", "other"]
    assert len(d["residents"]) == 45
    assert isinstance(d["recent"], list)


@pytest.mark.parametrize("body", [
    {"amount": 0, "method": "check", "check_number": "X", "payee": "P"},
    {"amount": -5, "method": "check", "check_number": "X", "payee": "P"},
    {"amount": 1, "method": "check", "payee": "P"},
    {"amount": 1, "method": "check", "check_number": "  ", "payee": "P"},
    {"amount": 1, "method": "cash"},
    {"amount": 1, "method": "bitcoin", "payee": "P"},
    {"amount": 1, "method": "cash", "payee": "P", "date": "2026"},
])
def test_validation(sa, body):
    r = sa.post(API, json={"date": today(), **body}, timeout=30)
    assert r.status_code == 422, r.text


def test_partner_forbidden(partner):
    assert partner.get(API, timeout=30).status_code == 403
    r = partner.post(API, json={"date": today(), "amount": 1, "method": "cash", "payee": "X"}, timeout=30)
    assert r.status_code == 403


def test_pay_and_void_roundtrip(sa):
    d = sa.get(API, timeout=60).json()
    before = d["owed"]["owed_to_landlord"]
    vid = next(x["id"] for x in d["landlords"] if x["name"] == "Kingston Plantation / Hilton Myrtle Beach Resort")
    rid = d["residents"][0]["id"]
    r = sa.post(API, json={"date": today(), "amount": 1.00, "method": "check", "check_number": "TEST-1", "vendor_id": vid,
                           "resident_ids": [rid], "covers_from": "2026-05-01", "covers_to": "2026-05-31", "memo": "QA test - void me"}, timeout=60)
    assert r.status_code == 200, r.text
    j = r.json()
    p = j["payment"]
    pid = p["id"]
    try:
        assert p["amount"] == 1.0 and p["payee"] == "Kingston Plantation / Hilton Myrtle Beach Resort" and p["check_number"] == "TEST-1"
        assert p["date"] == today() and p["vendor_id"] == vid and p["resident_names"][0]
        assert round(before - j["owed"]["owed_to_landlord"], 2) == 1.00
        g = sa.get(API, timeout=60).json()
        assert any(x["id"] == pid for x in g["recent"])
        assert round(before - g["owed"]["owed_to_landlord"], 2) == 1.00
        # void reason too short
        assert sa.post(f"{API}/{pid}/void", json={"reason": "x"}, timeout=30).status_code == 422
    finally:
        v = sa.post(f"{API}/{pid}/void", json={"reason": "qa test"}, timeout=60)
    assert v.status_code == 200, v.text
    assert round(v.json()["owed"]["owed_to_landlord"], 2) == round(before, 2)
    assert sa.post(f"{API}/{pid}/void", json={"reason": "qa test"}, timeout=30).status_code == 404
    g = sa.get(API, timeout=60).json()
    row = next(x for x in g["recent"] if x["id"] == pid)
    assert row["voided"] is True and row["void_reason"] == "qa test"
    assert round(g["owed"]["owed_to_landlord"], 2) == round(before, 2)


def test_someone_else_payee_and_void(sa):
    before = sa.get(API, timeout=60).json()["owed"]["owed_to_landlord"]
    r = sa.post(API, json={"date": today(), "amount": 1.00, "method": "cash", "payee": "TEST_Payee", "memo": "QA test - void me"}, timeout=60)
    assert r.status_code == 200, r.text
    pid = r.json()["payment"]["id"]
    assert r.json()["payment"]["payee"] == "TEST_Payee" and r.json()["payment"]["vendor_id"] is None
    v = sa.post(f"{API}/{pid}/void", json={"reason": "qa test"}, timeout=60)
    assert v.status_code == 200 and round(v.json()["owed"]["owed_to_landlord"], 2) == round(before, 2)
