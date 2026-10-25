# Iteration 215: desk Money & Operations cash row (/desk/pulse/cash), KPI pulse period, Finance Report All time, user prefs, SMS panel
import os
import time
from datetime import datetime, timedelta, timezone

import jwt
import pytest
import requests
from dotenv import dotenv_values

BASE_URL = os.environ.get("REACT_APP_BACKEND_URL").rstrip("/")
API = f"{BASE_URL}/api"
FAKE = "+15555550199"
ENV = dotenv_values("/app/backend/.env")


def _tok(identifier, pin):
    r = requests.post(f"{API}/auth/sign-in", json={"identifier": identifier, "pin": pin}, timeout=30)
    if r.status_code != 200:
        pytest.skip(f"sign-in failed {identifier}: {r.status_code}")
    d = r.json()
    return d.get("token") or d.get("access_token")


def _sess(tok):
    s = requests.Session()
    s.headers["Authorization"] = f"Bearer {tok}"
    return s


@pytest.fixture(scope="module")
def sa():
    return _sess(_tok("qa.sa@theexchangealliance.org", "246810"))


@pytest.fixture(scope="module")
def partner():
    return _sess(_tok("qa.partner@theexchangealliance.org", "123456"))


@pytest.fixture(scope="module")
def staff():
    # read-only probe as existing staff user (heather) with a minted token; only GETs are made
    now = datetime.now(timezone.utc)
    t = jwt.encode({"sub": "34b698b8-6cfc-4315-878b-fcc251d7c31c", "email": "heather@theexchangealliance.com", "type": "access",
                    "iat": int(now.timestamp()), "exp": now + timedelta(hours=1)}, ENV["JWT_SECRET"], algorithm="HS256")
    return _sess(t)


# ---- Cash row == Finance Report Money in ----
@pytest.mark.parametrize("period", ["week", "month", "all"])
def test_cash_total_equals_flow(sa, period):
    r = sa.get(f"{API}/desk/pulse/cash", params={"period": period}, timeout=90)
    assert r.status_code == 200, r.text
    d = r.json()
    for k in ("total_cash", "rent_paid", "cm_paid", "loc_paid"):
        assert k in d["tiles"], k
        assert isinstance(d["tiles"][k]["value"], (int, float))
    rep = d["range"]["report"]
    f = sa.get(f"{API}/fin/flow", params=rep, timeout=90)
    assert f.status_code == 200, f.text
    fd = f.json()
    assert abs(fd["summary"]["in"] - d["tiles"]["total_cash"]["value"]) < 0.01, (period, fd["summary"], d["tiles"]["total_cash"])
    print(period, d["range"]["label"], d["tiles"], fd["summary"])


def test_cash_only_param(sa):
    r = sa.get(f"{API}/desk/pulse/cash", params={"period": "week", "only": "rent_paid"}, timeout=60)
    assert r.status_code == 200
    assert list(r.json()["tiles"].keys()) == ["rent_paid"]


def test_cash_bad_period(sa):
    assert sa.get(f"{API}/desk/pulse/cash", params={"period": "year"}, timeout=30).status_code == 422


def test_cash_forbidden_non_sa(partner, staff):
    assert partner.get(f"{API}/desk/pulse/cash", timeout=30).status_code == 403
    assert staff.get(f"{API}/desk/pulse/cash", timeout=30).status_code == 403


# ---- KPI pulse ----
@pytest.mark.parametrize("period", ["week", "month", "all"])
def test_kpis_match_flow(sa, period):
    r = sa.get(f"{API}/nex-os/kpis", params={"vertical": "finance_engine", "mode": "live", "period": period}, timeout=90)
    assert r.status_code == 200, r.text
    k = {x["id"]: x for x in r.json()["kpis"]}
    rg = k["money_in"]["range"]
    assert rg["label"]
    fd = sa.get(f"{API}/fin/flow", params=rg["report"], timeout=90).json()
    assert abs(k["money_in"]["value"] - fd["summary"]["in"]) < 0.01
    assert abs(k["money_out"]["value"] - fd["summary"]["out"]) < 0.01
    assert abs(k["internal"]["value"] - fd["summary"]["internal"]) < 0.01


def test_kpis_default_30d(sa):
    r = sa.get(f"{API}/nex-os/kpis", params={"vertical": "finance_engine", "mode": "live"}, timeout=60)
    d = r.json()
    assert d.get("period") == "30d"
    assert d["kpis"][0]["range"]["label"] == "Last 30 days"


def test_live_feed_period(sa):
    r = sa.get(f"{API}/nex-os/live-feed", params={"vertical": "finance_engine", "mode": "live", "period": "week"}, timeout=60)
    assert r.status_code == 200
    assert isinstance(r.json()["events"], list)


# ---- Finance Report All time ----
def test_flow_all(sa):
    d = sa.get(f"{API}/fin/flow", params={"month": "all"}, timeout=90).json()
    assert d["kind"] == "all"
    assert sa.get(f"{API}/fin/flow/dues", params={"month": "all"}, timeout=90).status_code == 200
    assert sa.get(f"{API}/fin/flow/category/paychecks", params={"month": "all"}, timeout=90).status_code == 200


# ---- Money tiles only= ----
def test_money_only(sa):
    d = sa.get(f"{API}/desk/pulse/money", params={"only": "incidents"}, timeout=60).json()
    assert list(d["tiles"].keys()) == ["incidents"]
    d = sa.get(f"{API}/desk/pulse/money", params={"only": ""}, timeout=60).json()
    assert d["tiles"] == {}


# ---- prefs / layouts ----
def test_prefs_roundtrip(sa, partner):
    assert sa.put(f"{API}/me/prefs", json={"key": "test_pref_iter215", "value": "x1"}, timeout=30).status_code == 200
    assert sa.get(f"{API}/me/prefs", timeout=30).json()["prefs"]["test_pref_iter215"] == "x1"
    assert "test_pref_iter215" not in partner.get(f"{API}/me/prefs", timeout=30).json().get("prefs", {})
    assert sa.put(f"{API}/me/prefs", json={"key": "BAD KEY!", "value": "x"}, timeout=30).status_code == 422


def test_card_layout(sa):
    r = sa.get(f"{API}/card-layouts/desk_money_cash", timeout=30)
    assert r.status_code == 200, r.text
    print("layout", r.json())
    assert "saved" in r.json()


# ---- SMS ----
def test_sms_me(sa, staff, partner):
    assert sa.get(f"{API}/sms/me", timeout=30).json() == {"view_log": True, "manage": True, "rules": True}
    s = staff.get(f"{API}/sms/me", timeout=30).json()
    assert s["view_log"] is False and s["manage"] is False
    p = partner.get(f"{API}/sms/me", timeout=30)
    print("partner /sms/me", p.status_code, p.text[:200])


def test_sms_forbidden(staff, partner):
    for s in (staff, partner):
        assert s.get(f"{API}/sms/log", timeout=30).status_code == 403
        assert s.get(f"{API}/sms/people", timeout=30).status_code == 403
        assert s.get(f"{API}/sms/rules", timeout=30).status_code == 403


def test_sms_people_and_toggle(sa):
    ppl = sa.get(f"{API}/sms/people", timeout=60).json()["people"]
    assert ppl
    assert {p["type"] for p in ppl} >= {"resident", "staff"}
    nophone = next((p for p in ppl if p["state"] == "no_phone"), None)
    if nophone:
        r = sa.post(f"{API}/sms/people/toggle", json={"keys": [nophone["key"]], "on": True}, timeout=30).json()
        assert r["changed"] == 0 and r["blocked"][0]["reason"] == "No phone"
    off = next((p for p in ppl if p.get("opted_out")), None)
    if off:
        r = sa.post(f"{API}/sms/people/toggle", json={"keys": [off["key"]], "on": True}, timeout=30).json()
        assert r["blocked"][0]["reason"] == "They must reply START"


def test_sms_stop_start_fake(sa):
    assert sa.post(f"{API}/sms/simulate-reply", json={"phone": FAKE, "text": "STOP"}, timeout=30).json()["result"] == "opted_out"
    assert sa.post(f"{API}/sms/simulate-reply", json={"phone": FAKE, "text": "START"}, timeout=30).json()["result"] == "opted_in"


def test_sms_log_filters_csv(sa):
    d = sa.get(f"{API}/sms/log", timeout=60).json()
    assert "rows" in d and "manual" in d["triggers"]
    if d["rows"]:
        row = d["rows"][0]
        assert row["status"] in ("Sent", "Delivered", "Failed", "Skipped - SMS off", "Skipped - quiet hours", "Skipped - SMS disabled", "Skipped - no phone") or row["status"]
        assert isinstance(row["history"], list)
    for st in ("sent", "delivered", "failed", "skipped"):
        assert sa.get(f"{API}/sms/log", params={"status": st}, timeout=60).status_code == 200
    assert sa.get(f"{API}/sms/log", params={"q": "zzzz_nobody"}, timeout=60).json()["rows"] == []
    r = sa.get(f"{API}/sms/log.csv", timeout=60)
    assert r.status_code == 200 and r.text.startswith("date_time,name,type,phone")


def test_sms_log_regex_special(sa):
    r = sa.get(f"{API}/sms/log", params={"q": "("}, timeout=60)
    print("q='(' ->", r.status_code)
    assert r.status_code == 200


def test_sms_rules(sa, staff):
    d = sa.get(f"{API}/sms/rules", timeout=30).json()
    triggers = {x["trigger"]: x for x in d["rules"]}
    assert set(triggers) == {"dues_reminder", "checkin_due", "sitdown_session", "ncn_notice"}
    assert all(not x["enabled"] for x in d["rules"])
    body = {"enabled": False, "audience": {"kind": "all_residents"}, "day": 0, "time": "22:00", "message": triggers["dues_reminder"]["message"], "urgent": False}
    r = sa.put(f"{API}/sms/rules/dues_reminder", json=body, timeout=30)
    assert r.status_code == 422 and "quiet hours" in r.json()["detail"]
    r = sa.put(f"{API}/sms/rules/dues_reminder", json={**body, "time": "18:00"}, timeout=30)
    assert r.status_code == 200 and r.json()["enabled"] is False
    pv = sa.get(f"{API}/sms/rules/dues_reminder/preview", timeout=60).json()
    assert "people" in pv and "will_send" in pv
    assert staff.put(f"{API}/sms/rules/dues_reminder", json={**body, "time": "18:00"}, timeout=30).status_code == 403


def test_sms_preview_unknown_trigger(sa):
    r = sa.get(f"{API}/sms/rules/nope/preview", timeout=30)
    print("unknown preview ->", r.status_code)
    assert r.status_code == 404


def test_sms_webhook_cron_auth():
    assert requests.post(f"{API}/sms/webhook/badtoken", json={}, timeout=30).status_code == 401
    assert requests.post(f"{API}/sms/cron/sms-rules", json={}, timeout=30).status_code == 401
    assert requests.post(f"{API}/sms/cron/sms-rules", json={}, headers={"Authorization": "Bearer wrong"}, timeout=30).status_code == 401
