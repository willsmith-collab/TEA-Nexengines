"""Fix this week (2-step) backend: waterfall week-first, POST /fix/moves all-or-nothing validation, for_week validation.
Non-destructive: only invalid requests (nothing posted)."""
import os
import requests
import pytest

BASE = os.environ["REACT_APP_BACKEND_URL"].rstrip("/") + "/api"
RID = "1cfca123-2931-4e58-aa8c-b5077754e48f"


@pytest.fixture(scope="module")
def h():
    r = requests.post(f"{BASE}/auth/sign-in", json={"identifier": "qa.sa@theexchangealliance.org", "pin": "246810"})
    assert r.status_code == 200, r.text
    d = r.json()
    return {"Authorization": f"Bearer {d.get('token') or d.get('access_token')}"}


def fixes(h):
    r = requests.get(f"{BASE}/fin/flow/dues/{RID}/fixes", headers=h)
    assert r.status_code == 200
    return r.json()["fixes"]


def bal(h):
    return requests.get(f"{BASE}/fin/residents/{RID}/balances", headers=h).json()["balances"]


# Waterfall: week-first CM then Rent then LOC
def test_waterfall_week_first(h):
    r = requests.get(f"{BASE}/fin/waterfall/{RID}", params={"amount": 200, "week": "2026-10-30"}, headers=h)
    assert r.status_code == 200
    d = r.json()
    assert d["needs"]["case_management"] == 125 and d["needs"]["rent"] == 175
    assert d["split"]["case_management"] == 125 and d["split"]["rent"] == 75
    assert d["split"]["loan"] == 0 and d["split"]["checking"] == 0
    assert [o["key"] for o in d["order"]] == ["case_management", "rent", "loan"]


def test_waterfall_big_amount_goes_to_loc_then_cash(h):
    d = requests.get(f"{BASE}/fin/waterfall/{RID}", params={"amount": 5000, "week": "2026-10-30"}, headers=h).json()
    assert d["needs"]["loan"] == round(2643.44 - 300, 2)
    assert d["split"]["loan"] == round(2643.44 - 300, 2)
    assert d["split"]["checking"] == round(5000 - 2643.44, 2)


def test_waterfall_covered_week(h):
    d = requests.get(f"{BASE}/fin/waterfall/{RID}", params={"amount": 100, "week": "2026-10-23"}, headers=h).json()
    assert d["needs"]["case_management"] == 0 and d["needs"]["rent"] == 0
    assert d["split"]["loan"] == 100


# Moves: invalid rows -> 422 per-row, nothing posted
def test_moves_invalid_rows_422_nothing_posted(h):
    n0, b0 = len(fixes(h)), bal(h)
    body = {"week": "2026-10-30", "moves": [
        {"from_bucket": "checking", "to_bucket": "escrow", "amount": 10, "note": "Fix week ending Oct 30"},  # valid
        {"from_bucket": "checking", "to_bucket": "escrow", "amount": 99999, "note": "Fix week ending Oct 30"},  # too big
        {"from_bucket": "checking", "to_bucket": "checking", "amount": 5, "note": "Fix week ending Oct 30"},  # same
        {"from_bucket": "checking", "to_bucket": "escrow", "amount": 0, "note": "Fix week ending Oct 30"},  # zero
        {"from_bucket": "checking", "to_bucket": "escrow", "amount": 5, "note": "ab"},  # note
        {"from_bucket": "checking", "to_bucket": "loan", "amount": 9999, "note": "pay down credit"},  # > LOC owed (also > cash)
    ]}
    r = requests.post(f"{BASE}/fin/flow/dues/{RID}/fix/moves", json=body, headers=h)
    assert r.status_code == 422, r.text
    det = r.json()["detail"]
    assert "Nothing was moved" in det["message"]
    rows = {x["row"]: x["error"] for x in det["rows"]}
    assert 1 not in rows
    assert "only has $" in rows[2]
    assert "different buckets" in rows[3]
    assert "above $0" in rows[4]
    assert "5 letters" in rows[5]
    assert 6 in rows
    assert len(fixes(h)) == n0
    assert bal(h) == b0


def test_moves_running_balance(h):
    # two rows each under cash but together over it
    c = bal(h)["checking"]
    body = {"week": "2026-10-30", "moves": [
        {"from_bucket": "checking", "to_bucket": "escrow", "amount": round(c - 1, 2), "note": "Fix week ending Oct 30"},
        {"from_bucket": "checking", "to_bucket": "program_fee", "amount": 5, "note": "Fix week ending Oct 30"}]}
    r = requests.post(f"{BASE}/fin/flow/dues/{RID}/fix/moves", json=body, headers=h)
    assert r.status_code == 422
    assert [x["row"] for x in r.json()["detail"]["rows"]] == [2]


def test_moves_empty_422(h):
    r = requests.post(f"{BASE}/fin/flow/dues/{RID}/fix/moves", json={"week": "2026-10-30", "moves": []}, headers=h)
    assert r.status_code == 422


def test_moves_requires_auth():
    r = requests.post(f"{BASE}/fin/flow/dues/{RID}/fix/moves", json={"week": "2026-10-30", "moves": []})
    assert r.status_code in (401, 403)


def test_moves_non_super_admin_forbidden():
    r = requests.post(f"{BASE}/auth/sign-in", json={"identifier": "qa.partner@theexchangealliance.org", "pin": "123456"})
    if r.status_code != 200:
        pytest.skip("partner login failed")
    d = r.json()
    hp = {"Authorization": f"Bearer {d.get('token') or d.get('access_token')}"}
    r = requests.post(f"{BASE}/fin/flow/dues/{RID}/fix/moves", headers=hp, json={"week": "2026-10-30", "moves": [
        {"from_bucket": "checking", "to_bucket": "escrow", "amount": 1, "note": "Fix week ending Oct 30"}]})
    assert r.status_code == 403


# for_week validation on paycheck submit (rejected before insert)
def test_paycheck_for_week_not_friday_422(h):
    r = requests.post(f"{BASE}/fin/paychecks", headers=h, json={
        "resident_id": RID, "source": "employer_paycheck", "gross_amount": 1, "pay_period_start": "2026-10-24", "pay_period_end": "2026-10-30",
        "split": {"checking": 1}, "for_week": "2026-10-29"})
    assert r.status_code == 422, r.text
