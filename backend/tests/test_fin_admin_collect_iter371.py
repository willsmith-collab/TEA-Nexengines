# Financial Admin board (iter371): PACT counted in week received (Sat..Fri ET), 2-week checks, no weeks before Nov 13 2026, total_waiting. READ-ONLY.
import os
from datetime import date, timedelta

import pytest
import requests
from dotenv import load_dotenv

load_dotenv("/app/frontend/.env")
BASE_URL = os.environ.get("REACT_APP_BACKEND_URL").rstrip("/")
ESSER, HYDER, KEVIN = "3233e3d5-be3c-45b8-80a0-9d55d7295dc0", "c279cedd-de4b-43b3-a1b0-7274e9a776da", "045eda4c-11f5-4965-9ba8-90c799a3f8f7"
FIRST = date(2026, 11, 13)


@pytest.fixture(scope="module")
def board():
    r = requests.post(f"{BASE_URL}/api/auth/sign-in", json={"identifier": "qa.sa@theexchangealliance.org", "pin": "246810"}, timeout=30)
    if r.status_code != 200:
        pytest.skip("sign-in failed")
    b = requests.get(f"{BASE_URL}/api/fin/fin-admin", headers={"Authorization": f"Bearer {r.json()['token']}"}, timeout=180)
    assert b.status_code == 200, b.text
    return b.json()


def wk(board, w):
    return next(x for x in board["weeks"] if x["week"] == w)


def paid(board, w, rid):
    return next((x for x in wk(board, w)["paid"] if x["resident_id"] == rid), None)


class TestWeeks:
    def test_weeks_from_coming_friday_to_first(self, board):
        t = date.today()
        coming = t + timedelta(days=(4 - t.weekday()) % 7)
        ws = [date.fromisoformat(w["week"]) for w in board["weeks"]]
        assert ws[0] == max(coming, FIRST)
        assert min(ws) >= FIRST and ws[-1] == FIRST
        assert all(d.weekday() == 4 for d in ws)
        assert all((ws[i] - ws[i + 1]).days == 7 for i in range(len(ws) - 1))


class TestCustomerCase:
    def test_esser_week_1127(self, board):
        x = paid(board, "2026-11-27", ESSER)
        assert x and x["pact"] == 125 and x["earns"] == 15

    def test_kevin_two_week_check_1127(self, board):
        x = paid(board, "2026-11-27", KEVIN)
        assert x and x["pact"] == 250 and x["earns"] == 30

    def test_hyder_week_1120(self, board):
        x = paid(board, "2026-11-20", HYDER)
        assert x and x["pact"] == 125

    def test_kevin_week_1113(self, board):
        x = paid(board, "2026-11-13", KEVIN)
        assert x and x["pact"] == 125


class TestMath:
    def test_earned_sum(self, board):
        for w in board["weeks"]:
            for x in w["paid"]:
                assert abs(x["earns"] - round(15 * x["pact"] / 125, 2)) < 0.011
            assert abs(w["earned"] - sum(15 * x["pact"] / 125 for x in w["paid"])) < 0.05
            assert w["due"] == len(w["paid"]) + len(w["unpaid"]) + len(w["waiting"])
            assert not any(x["name"].upper().startswith("TEST") for x in w["paid"] + w["unpaid"] + w["waiting"])

    def test_total_waiting(self, board):
        t = board["total_waiting"]
        assert set(t) >= {"amount", "pact", "residents", "people"}
        assert abs(t["amount"] - 15 * t["pact"] / 125) < 0.011
        assert t["residents"] == len(t["people"])
        assert abs(t["pact"] - sum(p["pending"] for p in t["people"])) < 0.05
        for p in t["people"]:
            assert p["pending"] > 0 and abs(p["would_earn"] - round(15 * p["pending"] / 125, 2)) < 0.011

    def test_unauth(self):
        assert requests.get(f"{BASE_URL}/api/fin/fin-admin", timeout=30).status_code in (401, 403)
