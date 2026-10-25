# Desk shared period (Week/Month/All + at=) for Finance pulse KPIs and Money row /desk/pulse/cash; residents_active rule
import os
import pytest
import requests

BASE_URL = os.environ.get("REACT_APP_BACKEND_URL").rstrip("/")
API = f"{BASE_URL}/api"


def _sign(identifier, pin):
    r = requests.post(f"{API}/auth/sign-in", json={"identifier": identifier, "pin": pin}, timeout=30)
    if r.status_code != 200:
        pytest.skip(f"sign-in failed {r.status_code}")
    d = r.json()
    return d.get("token") or d.get("access_token")


@pytest.fixture(scope="module")
def sa():
    return {"Authorization": f"Bearer {_sign('qa.sa@theexchangealliance.org', '246810')}"}


@pytest.fixture(scope="module")
def partner():
    return {"Authorization": f"Bearer {_sign('qa.partner@theexchangealliance.org', '123456')}"}


def kpis(h, **p):
    r = requests.get(f"{API}/nex-os/kpis", params={"vertical": "finance_engine", "mode": "live", **p}, headers=h, timeout=60)
    assert r.status_code == 200, r.text
    return {k["id"]: k for k in r.json()["kpis"]}


def flow(h, **p):
    r = requests.get(f"{API}/fin/flow", params=p, headers=h, timeout=60)
    assert r.status_code == 200, r.text
    return r.json()


def test_week_at_oct17(sa):
    k = kpis(sa, period="week", at="2026-10-17")
    rg = k["money_in"]["range"]
    assert rg["from"] == "2026-10-17" and rg["to"] == "2026-10-23"
    assert rg["label"] == "Oct 17, 2026 to Oct 23, 2026"
    assert rg["prev"] == "2026-10-10" and rg["next"] == "2026-10-24"
    assert rg["current"] is False
    assert rg["switch"]["month"] == "2026-10"
    f = flow(sa, week="2026-10-23")
    s = f["summary"]
    assert round(k["money_in"]["value"], 2) == round(s["in"], 2)
    assert round(k["money_out"]["value"], 2) == round(s["out"], 2)
    assert round(k["internal"]["value"], 2) == round(s["internal"], 2)
    assert k["residents"]["value"] == f["residents_active"]
    assert k["residents"]["sub"] == "Active residents only"


def test_current_week_and_future_junk(sa):
    cur = kpis(sa, period="week")["money_in"]["range"]
    assert cur["from"] == "2026-10-24" and cur["to"] == "2026-10-30" and cur["current"] is True and cur["next"] is None
    for at in ["2027-01-01", "junk", "2026-13-40"]:
        rg = kpis(sa, period="week", at=at)["money_in"]["range"]
        assert rg["from"] == "2026-10-24", (at, rg)


def test_month_nav_and_switch(sa):
    rg = kpis(sa, period="month", at="2026-09")["money_in"]["range"]
    assert rg["label"] == "Sep 1, 2026 to Sep 30, 2026"
    assert rg["switch"]["week"] == "2026-09-05"
    assert rg["prev"] == "2026-08" and rg["next"] == "2026-10"
    feb = kpis(sa, period="month", at="2026-02")["money_in"]["range"]
    assert feb["label"] == "Feb 1, 2026 to Feb 28, 2026"
    cur = kpis(sa, period="month")["money_in"]["range"]
    assert cur["current"] is True and cur["next"] is None and cur["switch"]["week"] == "2026-10-03"
    w = kpis(sa, period="week", at="2026-09-05")["money_in"]["range"]
    assert w["label"] == "Sep 5, 2026 to Sep 11, 2026"


def test_all_time_residents(sa):
    k = kpis(sa, period="all")
    f = flow(sa, month="all")
    assert k["residents"]["value"] == f["residents_active"]
    print("ALL residents_active", f["residents_active"])
    assert k["money_in"]["range"]["prev"] is None


def test_cash_month_sep(sa):
    r = requests.get(f"{API}/desk/pulse/cash", params={"period": "month", "at": "2026-09"}, headers=sa, timeout=60)
    assert r.status_code == 200, r.text
    d = r.json()
    f = flow(sa, month="2026-09")
    assert round(d["tiles"]["total_cash"]["value"], 2) == round(f["summary"]["in"], 2)
    assert d["range"]["label"] == "Sep 1, 2026 to Sep 30, 2026"


def test_cash_week_matches_kpi(sa):
    d = requests.get(f"{API}/desk/pulse/cash", params={"period": "week", "at": "2026-10-17"}, headers=sa, timeout=60).json()
    k = kpis(sa, period="week", at="2026-10-17")
    assert round(d["tiles"]["total_cash"]["value"], 2) == round(k["money_in"]["value"], 2)


def test_30d_and_roles(sa, partner):
    k = kpis(sa, period="30d")
    assert k["money_in"]["range"]["label"] == "Last 30 days"
    kp = kpis(partner, period="30d")
    assert kp
    r = requests.get(f"{API}/nex-os/kpis", params={"vertical": "finance_engine", "mode": "live", "period": "week", "at": "2026-10-17"}, headers=partner, timeout=30)
    assert r.status_code == 403
    r = requests.get(f"{API}/nex-os/kpis", params={"vertical": "finance_engine", "mode": "live", "period": "week"}, timeout=30)
    assert r.status_code == 401


def test_live_feed_at(sa):
    r = requests.get(f"{API}/nex-os/live-feed", params={"vertical": "finance_engine", "mode": "live", "period": "week", "at": "2026-10-17"}, headers=sa, timeout=60)
    assert r.status_code == 200, r.text
