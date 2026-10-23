# Finance dues: period-only figures (week/month) — period block, paid_by sources, per-resident period, landlord checks in period
import os
import pytest
import requests

BASE_URL = os.environ.get("REACT_APP_BACKEND_URL").rstrip("/")
PERIODS = [{"week": "2026-10-23"}, {"week": "2026-09-25"}, {"week": "2026-10-16"}, {"month": "2026-10"}, {"month": "2026-09"}, {"month": "2026-06"}]
PKEYS = {"date_from", "date_to", "rent_collected", "landlord_paid", "deducted", "owed_to_landlord", "cm_collected", "line_of_credit_added",
         "late", "rent_late", "cm_late", "due", "checks", "paid_by"}
RKEYS = {"weeks", "rent_due", "rent_paid", "rent_short", "cm_due", "cm_paid", "cm_short", "other", "added", "late"}


@pytest.fixture(scope="module")
def s():
    r = requests.post(f"{BASE_URL}/api/auth/sign-in", json={"identifier": "qa.sa@theexchangealliance.org", "pin": "246810"})
    if r.status_code != 200:
        pytest.skip(f"sign-in failed {r.status_code}")
    tok = r.json().get("token") or r.json().get("access_token")
    ss = requests.Session()
    ss.headers.update({"Authorization": f"Bearer {tok}"})
    return ss


_cache = {}


def get(s, **p):
    k = tuple(sorted(p.items()))
    if k not in _cache:
        r = s.get(f"{BASE_URL}/api/fin/flow/dues", params=p, timeout=120)
        assert r.status_code == 200, r.text
        _cache[k] = r.json()
    return _cache[k]


@pytest.mark.parametrize("p", PERIODS, ids=lambda p: str(p))
def test_period_shape_and_math(s, p):
    d = get(s, **p)
    P = d["period"]
    assert PKEYS <= set(P)
    m = d["month_totals"]
    assert P["rent_collected"] == m["rent_collected"]
    assert P["cm_collected"] == m["cm_collected"]
    assert round(sum(x["rent"] for x in P["paid_by"]), 2) == P["rent_collected"]
    assert round(sum(x["cm"] for x in P["paid_by"]), 2) == P["cm_collected"]
    assert round(sum(x["rent_pending"] for x in P["paid_by"]), 2) == m["rent_pending"]
    for x in P["paid_by"]:
        assert x["key"] in {"invoice", "outside", "statement", "override"}, x
        assert {"label", "rent", "cm", "rent_pending", "cm_pending"} <= set(x)
    # landlord checks inside the period only
    inp = [c for c in d["to_date"]["landlord_checks"] if P["date_from"] <= c["date"] <= P["date_to"]]
    assert P["checks"] == len(inp)
    assert P["landlord_paid"] == round(sum(c["amount"] for c in inp if not c["deduction"]), 2)
    assert P["deducted"] == round(sum(c["amount"] for c in inp if c["deduction"]), 2)
    assert P["owed_to_landlord"] == round(P["rent_collected"] - P["landlord_paid"] - P["deducted"], 2)
    if "week" in p:
        assert P["date_to"] == p["week"] and d["week"] == p["week"]


@pytest.mark.parametrize("p", PERIODS, ids=lambda p: str(p))
def test_resident_period(s, p):
    d = get(s, **p)
    P, rs = d["period"], d["residents"]
    for x in rs:
        q = x["period"]
        assert RKEYS <= set(q)
        assert q["rent_short"] == round(max(q["rent_due"] - q["rent_paid"], 0), 2)
        assert q["cm_short"] == round(max(q["cm_due"] - q["cm_paid"], 0), 2)
        assert q["added"] == round(q["rent_short"] + q["cm_short"] + q["other"], 2)
        assert q["late"] == (q["rent_short"] > 0 or q["cm_short"] > 0)
        assert q["rent_due"] <= q["weeks"] * 175 and q["cm_due"] <= q["weeks"] * 125
        if "week" in p:
            assert q["weeks"] in (0, 1)
    assert P["late"] == sum(1 for x in rs if x["period"]["late"])
    assert P["rent_late"] == sum(1 for x in rs if x["period"]["rent_short"] > 0)
    assert P["cm_late"] == sum(1 for x in rs if x["period"]["cm_short"] > 0)
    assert P["due"] == sum(1 for x in rs if x["period"]["weeks"])
    assert P["line_of_credit_added"] == round(sum(x["period"]["added"] for x in rs), 2)


def test_week_1023_paid_by_invoice_pending_and_outside(s):
    pb = {x["key"]: x for x in get(s, week="2026-10-23")["period"]["paid_by"]}
    assert "invoice" in pb and "outside" in pb, pb
    assert pb["invoice"]["rent_pending"] + pb["invoice"]["cm_pending"] > 0
    assert pb["outside"]["rent"] + pb["outside"]["cm"] > 0
    assert pb["outside"]["label"].startswith("Residents' outside work")


def test_week_0925_one_landlord_check(s):
    P = get(s, week="2026-09-25")["period"]
    assert P["checks"] == 1 and P["landlord_paid"] == 4775.0, P


def test_month_sum_of_weeks_rent_collected(s):
    # Fridays of Oct 2026: 2, 9, 16, 23, 30 — month rent collected == sum of weeks
    m = get(s, month="2026-10")["period"]["rent_collected"]
    wk = sum(get(s, week=w)["period"]["rent_collected"] for w in ("2026-10-02", "2026-10-09", "2026-10-16", "2026-10-23", "2026-10-30"))
    assert round(wk, 2) == m


def test_to_date_running_total_unchanged(s):
    d = get(s, month="2026-10")["to_date"]
    assert d["owed_to_landlord"] == round(d["rent_collected"] - d["landlord_paid"] - d["deducted"], 2)


def test_bad_week_422(s):
    r = s.get(f"{BASE_URL}/api/fin/flow/dues", params={"week": "nope"})
    assert r.status_code == 422


def test_unauth_401():
    r = requests.get(f"{BASE_URL}/api/fin/flow/dues", params={"week": "2026-10-23"})
    assert r.status_code in (401, 403)
