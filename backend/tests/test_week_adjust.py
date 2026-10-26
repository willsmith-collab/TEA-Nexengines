# Week card "type the amount" (action adjust) — validation + auth only; no money is booked by these tests.
import os
import pytest
import requests

BASE_URL = os.environ.get("REACT_APP_BACKEND_URL").rstrip("/")
RID = "1cfca123-2931-4e58-aa8c-b5077754e48f"
WK = "2026-10-30"
URL = f"{BASE_URL}/api/fin/flow/dues/{RID}/fix"


def _tok(ident, pin):
    r = requests.post(f"{BASE_URL}/api/auth/sign-in", json={"identifier": ident, "pin": pin})
    if r.status_code != 200:
        return None
    d = r.json()
    return d.get("token") or d.get("access_token")


@pytest.fixture(scope="module")
def sa():
    t = _tok("qa.sa@theexchangealliance.org", "246810")
    if not t:
        pytest.skip("SA sign-in failed")
    return {"Authorization": f"Bearer {t}"}


@pytest.fixture(scope="module")
def week(sa):
    d = requests.get(f"{BASE_URL}/api/fin/flow/dues/{RID}", headers=sa).json()
    return next(w for w in d["weeks_detail"] if w["week_ending"] == WK)


# Validation
def test_short_note_422(sa):
    r = requests.post(URL, headers=sa, json={"action": "adjust", "week": WK, "field": "rent_paid", "target": 25, "note": "abcd"})
    assert r.status_code == 422
    assert "5 letters" in r.json()["detail"]


def test_unknown_field_422(sa):
    r = requests.post(URL, headers=sa, json={"action": "adjust", "week": WK, "field": "bogus", "target": 25, "note": "QA typed test"})
    assert r.status_code == 422
    assert "Pick a number" in r.json()["detail"]


def test_same_amount_422(sa, week):
    r = requests.post(URL, headers=sa, json={"action": "adjust", "week": WK, "field": "rent_paid", "target": week["rent_paid"], "note": "QA typed test"})
    assert r.status_code == 422
    assert r.json()["detail"] == "That's already the amount"


def test_negative_target_422(sa):
    r = requests.post(URL, headers=sa, json={"action": "adjust", "week": WK, "field": "rent_paid", "target": -5, "note": "QA typed test"})
    assert r.status_code == 422


def test_missing_target_422(sa):
    r = requests.post(URL, headers=sa, json={"action": "adjust", "week": WK, "field": "rent_paid", "note": "QA typed test"})
    assert r.status_code == 422


def test_non_friday_422(sa):
    r = requests.post(URL, headers=sa, json={"action": "adjust", "week": "2026-10-29", "field": "rent_paid", "target": 25, "note": "QA typed test"})
    assert r.status_code == 422


def test_week_not_on_board_422(sa):
    r = requests.post(URL, headers=sa, json={"action": "adjust", "week": "2020-01-03", "field": "rent_paid", "target": 25, "note": "QA typed test"})
    assert r.status_code == 422


# Auth
def test_no_auth(sa):
    r = requests.post(URL, json={"action": "adjust", "week": WK, "field": "rent_paid", "target": 25, "note": "QA typed test"})
    assert r.status_code in (401, 403)


def test_partner_forbidden():
    t = _tok("qa.partner@theexchangealliance.org", "123456")
    if not t:
        pytest.skip("partner sign-in failed")
    r = requests.post(URL, headers={"Authorization": f"Bearer {t}"}, json={"action": "adjust", "week": WK, "field": "rent_paid", "target": 25, "note": "QA typed test"})
    assert r.status_code in (401, 403)
