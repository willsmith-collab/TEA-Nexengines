# Life Pass resident work-week bulk save: PUT/GET /api/lp/portal/work-schedule
import os
import pytest
import requests

BASE_URL = os.environ.get("REACT_APP_BACKEND_URL").rstrip("/")
RID = "11c36e04-c603-4f0b-81af-df5f81f1f002"
WEEK = "2026-11-09"  # Mon; TEST_LP has 'Group' 2026-11-10 13:00-14:00 ET
NEXT = "2026-11-16"


@pytest.fixture(scope="module")
def token():
    r = requests.post(f"{BASE_URL}/api/lp/auth/login-pin", json={"identifier": "8435550199", "pin": "482913"})
    if r.status_code != 200:
        pytest.skip(f"login failed {r.status_code} {r.text}")
    return r.json()["token"]


def put(token, week, days):
    return requests.put(f"{BASE_URL}/api/lp/portal/work-schedule", params={"token": token}, json={"week_start": week, "days": days})


def get(token, week):
    r = requests.get(f"{BASE_URL}/api/lp/portal/work-schedule", params={"token": token, "week_start": week})
    assert r.status_code == 200, r.text
    return r.json()


@pytest.fixture(scope="module", autouse=True)
def cleanup(token):
    put(token, WEEK, [])
    put(token, NEXT, [])
    yield
    put(token, WEEK, [])
    put(token, NEXT, [])


# Validation
class TestValidation:
    def test_missing_token_401(self):
        r = requests.put(f"{BASE_URL}/api/lp/portal/work-schedule", json={"week_start": WEEK, "days": []})
        assert r.status_code == 401

    def test_bad_token_401(self):
        r = put("rp_bogus", WEEK, [])
        assert r.status_code in (401, 403)

    def test_week_start_not_date_422(self, token):
        assert put(token, "notadate", []).status_code == 422

    @pytest.mark.parametrize("t", ["9:00", "0900", "ab:cd", "09:00:00"])
    def test_time_format_422(self, token, t):
        assert put(token, WEEK, [{"date": "2026-11-11", "start": t, "end": "17:00"}]).status_code == 422

    def test_too_many_days_422(self, token):
        days = [{"date": "2026-11-11", "start": "09:00", "end": "10:00"}] * 8
        assert put(token, WEEK, days).status_code == 422


# Save / conflict / update / clear
class TestFlow:
    def test_save_with_conflict(self, token):
        days = [{"date": "2026-11-09", "start": "08:00", "end": "16:00"},
                {"date": "2026-11-10", "start": "09:00", "end": "17:00"},   # clashes with Group 13-14
                {"date": "2026-11-11", "start": "22:00", "end": "06:00"}]   # overnight 8h
        r = put(token, WEEK, days)
        assert r.status_code == 200, r.text
        d = r.json()
        assert set(d) >= {"ok", "saved", "cleared", "conflicts"}
        assert d["ok"] is False
        assert d["saved"] == ["2026-11-09", "2026-11-11"]
        assert [c["date"] for c in d["conflicts"]] == ["2026-11-10"]
        assert d["conflicts"][0]["message"].startswith("You already have"), d["conflicts"][0]["message"]
        w = get(token, WEEK)
        by = {x["date"]: x for x in w["days"]}
        assert by["2026-11-09"]["hours"] == 8
        assert by["2026-11-11"]["hours"] == 8
        assert by["2026-11-10"]["hours"] == 0
        assert w["total_hours"] == 16
        sh = by["2026-11-09"]["shifts"][0]
        assert sh["created_by_resident_id"] == RID
        assert sh["start_time"].startswith("2026-11-09T13:00")  # 08:00 EST = 13:00Z

    def test_shift_in_calendar_list(self, token):
        r = requests.get(f"{BASE_URL}/api/lp/residents/{RID}/calendar-events", params={"token": token, "days_back": 0, "days_ahead": 365})
        assert r.status_code == 200
        mine = [e for e in r.json()["events"] if e["start_time"].startswith("2026-11-09T13:00") and e.get("created_by_resident")]
        assert len(mine) == 1 and mine[0]["can_edit"] is True

    def test_update_and_clear(self, token):
        r = put(token, WEEK, [{"date": "2026-11-09", "start": "10:00", "end": "14:00"}])
        assert r.status_code == 200, r.text
        d = r.json()
        assert d["ok"] is True and d["saved"] == ["2026-11-09"] and d["cleared"] == ["2026-11-11"]
        w = get(token, WEEK)
        by = {x["date"]: x for x in w["days"]}
        assert len(by["2026-11-09"]["shifts"]) == 1
        assert by["2026-11-09"]["hours"] == 4
        assert by["2026-11-09"]["shifts"][0]["created_by_resident_id"] == RID
        assert by["2026-11-11"]["hours"] == 0
        assert w["total_hours"] == 4

    def test_resave_same_idempotent(self, token):
        r = put(token, WEEK, [{"date": "2026-11-09", "start": "10:00", "end": "14:00"}])
        assert r.status_code == 200 and r.json()["ok"] is True
        assert get(token, WEEK)["total_hours"] == 4

    def test_non_monday_week_start_normalised(self, token):
        r = put(token, "2026-11-12", [{"date": "2026-11-09", "start": "10:00", "end": "14:00"}])
        assert r.status_code == 200 and r.json()["saved"] == ["2026-11-09"]

    def test_empty_week_clears(self, token):
        r = put(token, WEEK, [])
        assert r.status_code == 200 and r.json()["cleared"] == ["2026-11-09"]
        assert get(token, WEEK)["total_hours"] == 0
