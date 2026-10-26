# Amber Furr weekly LOC board (iteration 230): per-week LOC owed + pieces, balances, board agreement, defer 10/30 -> revert.
# Real data: the only write is a defer of 2026-10-30 rent which is reverted in the same test.
import os

import pytest
import requests

BASE_URL = os.environ["REACT_APP_BACKEND_URL"].rstrip("/")
RID = "1cfca123-2931-4e58-aa8c-b5077754e48f"
EXPECT = {"2026-08-07": 0, "2026-08-14": 0, "2026-08-21": 175, "2026-08-28": 300, "2026-09-04": 300, "2026-09-11": 258.44,
          "2026-09-18": 300, "2026-09-25": 330, "2026-10-02": 330, "2026-10-09": 250, "2026-10-16": 70, "2026-10-23": 30, "2026-10-30": 300}
NCN = {"2026-09-25": 30, "2026-10-02": 30, "2026-10-09": 50, "2026-10-16": 70, "2026-10-23": 30}


@pytest.fixture(scope="module")
def sa():
    r = requests.post(f"{BASE_URL}/api/auth/sign-in", json={"identifier": "qa.sa@theexchangealliance.org", "pin": "246810"})
    if r.status_code != 200:
        pytest.skip("sign-in failed")
    s = requests.Session()
    s.headers["Authorization"] = f"Bearer {r.json().get('token') or r.json().get('access_token')}"
    return s


def _weeks(sa):
    d = sa.get(f"{BASE_URL}/api/fin/flow/dues/{RID}").json()
    return d, {w["week_ending"]: w for w in d["weeks_detail"]}


def _bal(sa):
    return sa.get(f"{BASE_URL}/api/fin/residents/{RID}/balances").json()["balances"]


# Weekly LOC owed and pieces
def test_loc_owed_by_week(sa):
    d, w = _weeks(sa)
    for k, v in EXPECT.items():
        assert round(w[k]["loc_owed"], 2) == v, (k, w[k]["loc_owed"])
        x = w[k]
        assert round(x["week_rent_owed"] + x["week_cm_owed"] + x["loc_ncn"] + x["loc_behalf"], 2) == round(x["loc_owed"], 2), k
    for k, v in NCN.items():
        assert w[k]["loc_ncn"] == v, k
    assert (w["2026-10-09"]["week_rent_owed"], w["2026-10-09"]["week_cm_owed"], w["2026-10-09"]["loc_behalf"]) == (175, 25, 0)
    assert d["line_of_credit"] == d["week_line_of_credit"] == 2643.44
    assert w["2026-10-30"]["loc_balance"] == 2643.44


# Ledger balances + Finance Report board
def test_balances_and_board(sa):
    b = _bal(sa)
    assert round(b["loan"], 2) == -2643.44 and round(b["escrow"], 2) == 0 and round(b["program_fee"], 2) == 0 and round(b["penalty"], 2) == -108.44
    board = sa.get(f"{BASE_URL}/api/fin/flow/dues?month=2026-10").json()
    a = next(x for x in board["residents"] if x["id"] == RID)
    assert a["line_of_credit"] == 2643.44 and a["week_line_of_credit"] == 2643.44


# Historical months: board (ledger as-of) vs the week board running balance
@pytest.mark.parametrize("month,last_week", [("2026-08", "2026-08-28"), ("2026-09", "2026-09-25")])
def test_past_month_board_matches_week_balance(sa, month, last_week):
    _, w = _weeks(sa)
    board = sa.get(f"{BASE_URL}/api/fin/flow/dues?month={month}").json()
    a = next(x for x in board["residents"] if x["id"] == RID)
    assert a["line_of_credit"] == w[last_week]["loc_balance"], (month, a["line_of_credit"], w[last_week]["loc_balance"])


# Defer only changes its own week; revert restores
def test_defer_1030_rent_then_revert(sa):
    _, before = _weeks(sa)
    try:
        r = sa.post(f"{BASE_URL}/api/fin/flow/dues/{RID}/defer", json={"week": "2026-10-30", "kind": "rent", "deferred": True})
        assert r.status_code == 200, r.text
        d, w = _weeks(sa)
        assert w["2026-10-30"]["loc_owed"] == 125 and d["line_of_credit"] == 2468.44
        for k in EXPECT:
            if k != "2026-10-30":
                assert w[k]["loc_owed"] == before[k]["loc_owed"], k
        b = _bal(sa)
        assert round(b["loan"], 2) == -2468.44, b
        assert round(b["escrow"], 2) == 0, b
    finally:
        r = sa.post(f"{BASE_URL}/api/fin/flow/dues/{RID}/defer", json={"week": "2026-10-30", "kind": "rent", "deferred": False})
        assert r.status_code == 200
    d, w = _weeks(sa)
    assert d["line_of_credit"] == 2643.44 and w["2026-10-30"]["loc_owed"] == 300
    b = _bal(sa)
    assert round(b["loan"], 2) == -2643.44 and round(b["escrow"], 2) == 0
