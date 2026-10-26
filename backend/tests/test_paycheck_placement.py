"""Paycheck 'went to' line + placing statement lines on the paycheck's week (read-only: dry run only)."""
import os

import pytest
import requests

BASE_URL = os.environ.get("REACT_APP_BACKEND_URL").rstrip("/")
RID = "1cfca123-2931-4e58-aa8c-b5077754e48f"  # Amber Furr (QA resident)


@pytest.fixture(scope="module")
def sa():
    s = requests.Session()
    r = s.post(f"{BASE_URL}/api/auth/sign-in", json={"identifier": "qa.sa@theexchangealliance.org", "pin": "246810"})
    if r.status_code != 200:
        pytest.skip("sign-in failed")
    s.headers["Authorization"] = f"Bearer {r.json().get('token') or r.json().get('access_token')}"
    return s


@pytest.fixture(scope="module")
def board(sa):
    return {w["week_ending"]: w for w in sa.get(f"{BASE_URL}/api/fin/flow/dues/{RID}").json()["weeks_detail"]}


def test_split_line_adds_up(board):
    seen = 0
    for w in board.values():
        for p in w["paychecks_went"]:
            seen += 1
            assert round(sum(p["parts"].values()) + p["unplaced"], 2) == p["gross"]
    assert seen >= 6


def test_aug28_paycheck_listed(board):
    p = board["2026-08-28"]["paychecks_went"]
    assert any(x["gross"] == 41.56 and round(sum(x["parts"].values()) + x["unplaced"], 2) == 41.56 for x in p)


def test_unplaced_shows(board):
    assert any(abs(p["unplaced"]) > 0.004 for p in board["2026-08-07"]["paychecks_went"])


def test_two_paycheck_week_lists_each(board):
    assert len(board["2026-10-23"]["paychecks_went"]) >= 2


def test_redating_dry_run_keeps_totals(sa):
    d = sa.get(f"{BASE_URL}/api/fin/flow/placement/{RID}").json()
    assert d["totals"]["before"] == d["totals"]["after"]
    row = next(x for x in d["rows"] if x["reference"] == "D397EFB8")
    assert (row["from_week"], row["to_week"]) == ("2026-09-11", "2026-08-28")
    assert row["placed"] or row["status"] == "auto"
    deferred = [x for x in d["rows"] if x["status"] == "deferred"]
    assert all(not x["placed"] for x in deferred)


def test_redated_week_on_board(board):
    assert board["2026-08-28"]["cm_paid"] == 41.56
    assert board["2026-09-11"]["cm_paid"] == 0 and board["2026-09-11"]["week_cm_owed"] == 125


def test_partner_blocked():
    r = requests.get(f"{BASE_URL}/api/fin/flow/placement/{RID}")
    assert r.status_code in (401, 403)
