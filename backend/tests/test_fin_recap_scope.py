# Finance recap: all time / month / week scope (iteration 185)
import os
import pytest
import requests

BASE_URL = os.environ.get("REACT_APP_BACKEND_URL").rstrip("/")
SA = {"identifier": "qa.sa@theexchangealliance.org", "pin": "246810"}
PARTNER = {"identifier": "qa.partner@theexchangealliance.org", "pin": "123456"}


def _session(creds):
    s = requests.Session()
    r = s.post(f"{BASE_URL}/api/auth/sign-in", json=creds)
    if r.status_code != 200:
        pytest.skip(f"sign-in failed {r.status_code} {r.text[:200]}")
    tok = r.json().get("token") or r.json().get("access_token")
    if tok:
        s.headers["Authorization"] = f"Bearer {tok}"
    return s


@pytest.fixture(scope="module")
def sa():
    return _session(SA)


def _check_totals(d):
    assert round(sum(w["inflow"] for w in d["trend"]), 2) == d["totals"]["inflow"]
    assert round(sum(w["outflow"] for w in d["trend"]), 2) == d["totals"]["outflow"]
    assert not any(x["key"] == "rent_overdue" for x in d["open_items"])
    assert len(d["recent"]) <= 20
    assert d["as_of"] == d["date_to"]


def test_all_time(sa):
    r = sa.get(f"{BASE_URL}/api/fin/recap")
    assert r.status_code == 200, r.text
    d = r.json()
    assert d["label"] == "All time" and d["step"] == "month" and d["scope"] == "all"
    months = [w["week_start"][:7] for w in d["trend"]]
    assert len(months) == len(set(months))
    assert d["trend"][0]["week_start"][:7] == d["date_from"][:7]
    assert d["trend"][-1]["week_end"] == d["date_to"]
    # contiguous months
    for a, b in zip(d["trend"], d["trend"][1:]):
        assert b["week_start"] > a["week_end"]
    _check_totals(d)
    print("all-time bars", len(d["trend"]), d["totals"], d["date_from"], d["date_to"])


def test_month(sa):
    r = sa.get(f"{BASE_URL}/api/fin/recap", params={"month": "2026-05"})
    assert r.status_code == 200, r.text
    d = r.json()
    assert d["date_from"] == "2026-05-01" and d["date_to"] == "2026-05-31"
    assert d["step"] == "week" and d["scope"] == "month" and d["label"] == "2026-05"
    assert d["trend"][0]["week_start"] == "2026-05-01" and d["trend"][-1]["week_end"] == "2026-05-31"
    for t in d["recent"]:
        assert "2026-05-01" <= t["created_at"][:10] <= "2026-05-31"
    _check_totals(d)
    print("month bars", [(w["week_start"], w["week_end"]) for w in d["trend"]], d["totals"])


def test_week(sa):
    r = sa.get(f"{BASE_URL}/api/fin/recap", params={"week": "2026-05-22"})
    assert r.status_code == 200, r.text
    d = r.json()
    assert d["date_from"] == "2026-05-16" and d["date_to"] == "2026-05-22"
    assert d["step"] == "day" and d["scope"] == "week" and len(d["trend"]) == 7
    for t in d["recent"]:
        assert "2026-05-16" <= t["created_at"][:10] <= "2026-05-22"
    _check_totals(d)


def test_week_any_day_maps_to_friday(sa):
    d = sa.get(f"{BASE_URL}/api/fin/recap", params={"week": "2026-05-18"}).json()
    assert d["date_to"] == "2026-05-22"


def test_balances_as_of_period_end(sa):
    a = sa.get(f"{BASE_URL}/api/fin/recap").json()
    m = sa.get(f"{BASE_URL}/api/fin/recap", params={"month": "2026-05"}).json()
    print("all", a["balances"])
    print("may", m["balances"])
    assert [b["bucket"] for b in a["balances"]] == [b["bucket"] for b in m["balances"]]


def test_month_sum_equals_week_sums(sa):
    m = sa.get(f"{BASE_URL}/api/fin/recap", params={"month": "2026-05"}).json()
    a = sa.get(f"{BASE_URL}/api/fin/recap").json()
    may = next(w for w in a["trend"] if w["week_start"].startswith("2026-05"))
    assert may["inflow"] == m["totals"]["inflow"] and may["outflow"] == m["totals"]["outflow"]


def test_invalid_params(sa):
    r1 = sa.get(f"{BASE_URL}/api/fin/recap", params={"week": "bad"})
    r2 = sa.get(f"{BASE_URL}/api/fin/recap", params={"month": "bad"})
    print("invalid", r1.status_code, r2.status_code, r2.text[:120])
    assert r1.status_code == 422
    assert r2.status_code in (400, 422)


def test_future_month(sa):
    r = sa.get(f"{BASE_URL}/api/fin/recap", params={"month": "2027-03"})
    print("future", r.status_code, r.text[:300])


def test_unauth():
    r = requests.get(f"{BASE_URL}/api/fin/recap")
    assert r.status_code in (401, 403)


def test_non_sa_forbidden():
    s = _session(PARTNER)
    r = s.get(f"{BASE_URL}/api/fin/recap")
    assert r.status_code == 403, r.text
