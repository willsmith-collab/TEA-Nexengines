# Landlord owed by month (GET /fin/landlord/pay/by-month) + owed() double-subtract fix. Read-only: never records payments.
import os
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
def staff():
    s = requests.Session()
    s.headers["Authorization"] = f"Bearer {_tok('test.staffdocs@theexchangealliance.org', '975310')}"
    return s


@pytest.fixture(scope="module")
def bm(sa):
    r = sa.get(f"{API}/by-month", timeout=120)
    assert r.status_code == 200, r.text
    return r.json()


@pytest.fixture(scope="module")
def screen(sa):
    r = sa.get(API, timeout=120)
    assert r.status_code == 200, r.text
    return r.json()


def test_shape(bm):
    assert set(bm) >= {"months", "total_owed", "since"}
    assert bm["since"] == "2026-05-01"
    for m in bm["months"]:
        assert set(m) >= {"month", "rent_collected", "rent_waiting", "landlord_paid", "deducted", "owed", "running", "checks"}
    ms = [m["month"] for m in bm["months"]]
    assert ms == sorted(ms, reverse=True)
    assert ms[-1] == "2026-05"
    print("months", ms)


def test_math(bm):
    run = 0.0
    for m in reversed(bm["months"]):
        assert abs(m["owed"] - (m["rent_collected"] - m["landlord_paid"] - m["deducted"])) < 0.011, m
        run = round(run + m["owed"], 2)
        assert abs(m["running"] - run) < 0.011, m
    assert abs(bm["months"][0]["running"] - bm["total_owed"]) < 0.011


def test_total_matches_screen(bm, screen):
    o = screen["owed"]
    print("owed", o, "total", bm["total_owed"])
    assert abs(bm["total_owed"] - o["owed_received"]) < 0.011


def test_owed_fix(screen):
    o = screen["owed"]
    assert abs(o["owed_received"] - (o["rent_received"] - o["landlord_paid"] - o["deducted"])) < 0.011
    assert abs(o["owed_to_landlord"] - (o["owed_received"] + o["rent_waiting"])) < 0.011


def test_sum_of_months_matches_to_date(bm, screen):
    o = screen["owed"]
    for k_bm, k_o in (("rent_collected", "rent_received"), ("landlord_paid", "landlord_paid"), ("deducted", "deducted"), ("rent_waiting", "rent_waiting")):
        s = round(sum(m[k_bm] for m in bm["months"]), 2)
        print(k_bm, s, o[k_o])
        assert abs(s - o[k_o]) < 0.011, (k_bm, s, o[k_o])


def test_expected_preview_values(bm):
    by = {m["month"]: m for m in bm["months"]}
    print("nov", by.get("2026-11"), "oct", by.get("2026-10"))
    # money-arrived basis (iteration 315)
    assert abs(bm["total_owed"] - (-3195.12)) < 0.011
    assert abs(by["2026-11"]["owed"] - 1654.75) < 0.011
    assert abs(by["2026-11"]["rent_waiting"] - 3244.50) < 0.011


def test_months_match_board_period(sa, bm):
    # each by-month row equals Finance Report board period (owed_to_landlord = home card flow-dues-card-landlord)
    for m in bm["months"]:
        r = sa.get(f"{BASE_URL}/api/fin/flow/dues", params={"month": m["month"]}, timeout=120)
        assert r.status_code == 200, r.text
        p = r.json()["period"]
        print(m["month"], m["rent_collected"], p["rent_escrow_received"], m["owed"], p["owed_to_landlord"])
        assert abs(m["rent_collected"] - p["rent_escrow_received"]) < 0.011
        assert abs(m["owed"] - p["owed_to_landlord"]) < 0.011


def test_staff_forbidden(staff):
    assert staff.get(f"{API}/by-month", timeout=30).status_code == 403
    assert staff.get(API, timeout=30).status_code == 403


def test_unauth(sa):
    assert requests.get(f"{API}/by-month", timeout=30).status_code in (401, 403)
