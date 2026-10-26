# Weekly LOC (rule 1/2/3) + Fix this week 'bucket' move tests — Amber Furr (read-mostly; defer toggle reverted)
import os
import pytest
import requests

BASE_URL = os.environ.get("REACT_APP_BACKEND_URL").rstrip("/")
RID = "1cfca123-2931-4e58-aa8c-b5077754e48f"
EXPECT = {"2026-08-07": 0, "2026-08-14": 0, "2026-08-21": 175, "2026-08-28": 300, "2026-09-04": 300, "2026-09-11": 258.44,
          "2026-09-18": 300, "2026-09-25": 300, "2026-10-02": 300, "2026-10-09": 200, "2026-10-16": 0, "2026-10-23": 0, "2026-10-30": 300}
KEYS = ("loc_owed", "loc_paid", "loc_balance", "rent_balance", "cm_balance", "rent_paid", "cm_paid")


@pytest.fixture(scope="module")
def s():
    x = requests.Session()
    r = x.post(f"{BASE_URL}/api/auth/sign-in", json={"identifier": "qa.sa@theexchangealliance.org", "pin": "246810"})
    if r.status_code != 200:
        pytest.skip(f"sign-in failed {r.status_code} {r.text[:200]}")
    tok = r.json().get("token") or r.json().get("access_token")
    if tok:
        x.headers["Authorization"] = f"Bearer {tok}"
    return x


def board(s):
    r = s.get(f"{BASE_URL}/api/fin/flow/dues/{RID}")
    assert r.status_code == 200, r.text[:300]
    return r.json()


def by_week(b):
    return {w["week_ending"]: w for w in b["weeks_detail"]}


# Rule 1: weekly LOC owed per week
def test_loc_owed_per_week(s):
    b = by_week(board(s))
    bad = {w: (b.get(w, {}).get("loc_owed"), v) for w, v in EXPECT.items() if abs((b.get(w, {}).get("loc_owed") or 0) - v) > 0.005}
    assert not bad, bad


def test_loc_totals(s):
    b = board(s)
    assert b["line_of_credit"] == pytest.approx(2433.44, abs=0.01)
    assert b["week_line_of_credit"] == pytest.approx(2433.44, abs=0.01)
    assert b["weeks_detail"][0]["loc_balance"] == pytest.approx(2433.44, abs=0.01)


def test_week_fields_present(s):
    for w in board(s)["weeks_detail"]:
        assert "paycheck_logged" in w and "cash_in_hand" in w
        assert isinstance(w["paycheck_logged"], (int, float))


def test_balances_loan(s):
    r = s.get(f"{BASE_URL}/api/fin/residents/{RID}/balances")
    assert r.status_code == 200, r.text[:300]
    d = r.json()
    bal = d.get("balances", d)
    assert bal["loan"] == pytest.approx(-2433.44, abs=0.01)


def test_finance_report_board(s):
    r = s.get(f"{BASE_URL}/api/fin/flow/dues", params={"month": "2026-10"})
    assert r.status_code == 200, r.text[:300]
    amber = next(x for x in r.json()["residents"] if x["id"] == RID)
    assert amber["line_of_credit"] == pytest.approx(2433.44, abs=0.01)


# Idempotency: repeat GETs keep the same numbers (sync doesn't drift)
def test_repeat_get_stable(s):
    a, b = board(s), board(s)
    assert a["line_of_credit"] == b["line_of_credit"]
    assert [(w["week_ending"], w["loc_owed"]) for w in a["weeks_detail"]] == [(w["week_ending"], w["loc_owed"]) for w in b["weeks_detail"]]


# Rule 2: defer on a later week doesn't change earlier weeks
def test_defer_later_week_no_earlier_change(s):
    before = by_week(board(s))
    assert not before["2026-10-30"]["rent_deferred"], "10/30 rent already deferred; skip"
    try:
        r = s.post(f"{BASE_URL}/api/fin/flow/dues/{RID}/defer", json={"week": "2026-10-30", "kind": "rent", "deferred": True})
        assert r.status_code == 200, r.text[:300]
        after = by_week(r.json())
        diffs = {w: {k: (before[w][k], after[w][k]) for k in KEYS if before[w][k] != after[w][k]} for w in before if w < "2026-10-30"}
        diffs = {w: v for w, v in diffs.items() if v}
        assert not diffs, diffs
        assert after["2026-10-30"]["loc_owed"] == pytest.approx(125, abs=0.01)
        assert r.json()["line_of_credit"] == pytest.approx(2433.44 - 175, abs=0.01)
    finally:
        r = s.post(f"{BASE_URL}/api/fin/flow/dues/{RID}/defer", json={"week": "2026-10-30", "kind": "rent", "deferred": False})
        assert r.status_code == 200
    back = board(s)
    assert back["line_of_credit"] == pytest.approx(2433.44, abs=0.01)
    assert by_week(back)["2026-10-30"]["loc_owed"] == pytest.approx(300, abs=0.01)


def fix(s, **kw):
    body = {"action": "bucket", "week": "2026-10-23", "from_bucket": "checking", "to_bucket": "escrow", "amount": 10, "note": "qa test move", "preview": True}
    body.update(kw)
    return s.post(f"{BASE_URL}/api/fin/flow/dues/{RID}/fix", json=body)


# Fix this week > bucket move preview (no writes)
def test_bucket_preview(s):
    b0 = board(s)
    fx0 = s.get(f"{BASE_URL}/api/fin/flow/dues/{RID}/fixes").json()["fixes"]
    bal0 = s.get(f"{BASE_URL}/api/fin/residents/{RID}/balances").json()
    r = fix(s)
    if r.status_code == 422 and "only has" in r.text:
        pytest.skip(f"Cash in Hand too low for $10 preview: {r.text}")
    assert r.status_code == 200, r.text[:300]
    p = r.json()
    print(p)
    assert p["preview"] is True
    assert all(w >= "2026-10-23" for w in p["changed_weeks"]), p["changed_weeks"]
    assert set(p["balances"]) == {"checking", "escrow"}
    assert p["balances"]["checking"]["after"] == pytest.approx(p["balances"]["checking"]["before"] - 10, abs=0.01)
    assert p["balances"]["escrow"]["after"] == pytest.approx(p["balances"]["escrow"]["before"] + 10, abs=0.01)
    assert "line_of_credit" in p
    b1 = board(s)
    assert b1["line_of_credit"] == b0["line_of_credit"]
    assert len(s.get(f"{BASE_URL}/api/fin/flow/dues/{RID}/fixes").json()["fixes"]) == len(fx0)
    assert s.get(f"{BASE_URL}/api/fin/residents/{RID}/balances").json() == bal0


def test_bucket_short_note(s):
    r = fix(s, note="abcd")
    assert r.status_code == 422


def test_bucket_same_bucket(s):
    r = fix(s, to_bucket="checking")
    assert r.status_code == 422


def test_bucket_over_balance(s):
    r = fix(s, amount=99999999)
    assert r.status_code == 422
    assert "only has" in r.text


def test_bucket_bad_bucket_and_amount(s):
    assert fix(s, to_bucket="bogus").status_code == 422
    assert fix(s, amount=0).status_code == 422
    assert fix(s, week="2026-10-22").status_code == 422
    assert fix(s, week="2020-01-03").status_code == 422
