# Desk pulse Tier 1 tiles: /api/desk/pulse/program + /api/desk/pulse/money (iteration 211)
import os
import pytest
import requests

BASE_URL = os.environ.get("REACT_APP_BACKEND_URL").rstrip("/")


def _tok(identifier, pin):
    r = requests.post(f"{BASE_URL}/api/auth/sign-in", json={"identifier": identifier, "pin": pin}, timeout=30)
    if r.status_code != 200:
        pytest.skip(f"sign-in failed {identifier}: {r.status_code} {r.text[:200]}")
    d = r.json()
    return d.get("token") or d.get("access_token")


@pytest.fixture(scope="module")
def sa():
    s = requests.Session()
    s.headers["Authorization"] = f"Bearer {_tok('qa.sa@theexchangealliance.org', '246810')}"
    return s


@pytest.fixture(scope="module")
def partner():
    s = requests.Session()
    s.headers["Authorization"] = f"Bearer {_tok('qa.partner@theexchangealliance.org', '123456')}"
    return s


@pytest.fixture(scope="module")
def program(sa):
    r = sa.get(f"{BASE_URL}/api/desk/pulse/program", timeout=60)
    assert r.status_code == 200, r.text
    return r.json()


@pytest.fixture(scope="module")
def money(sa):
    r = sa.get(f"{BASE_URL}/api/desk/pulse/money", timeout=60)
    assert r.status_code == 200, r.text
    return r.json()


def test_program_tiles(program):
    t = program["tiles"]
    for k in ("checkins", "pillars_week", "phase_advances", "on_track"):
        assert k in t and "error" not in t[k], (k, t.get(k))
        assert isinstance(t[k]["value"], int)
        assert isinstance(t[k]["sub"], str) and t[k]["sub"]
    assert "possible" in t["pillars_week"]["sub"]
    assert "vs prior 30 days" in t["phase_advances"]["sub"]
    assert t["on_track"]["hint"] == program["on_track_rule"]
    print({k: (v["value"], v["sub"]) for k, v in t.items()})


def test_money_tiles(money):
    t = money["tiles"]
    for k in ("dues_week", "loc_owed", "incidents", "problems"):
        assert k in t and "error" not in t[k], (k, t.get(k))
        assert isinstance(t[k]["value"], (int, float))
    assert "week" in t["dues_week"] and "charged" in t["dues_week"]
    assert "escalated" in t["incidents"]["sub"]
    assert "older than 7 days" in t["problems"]["sub"]
    print({k: (v["value"], v["sub"]) for k, v in t.items()})


@pytest.mark.parametrize("kind", ["program", "money"])
def test_partner_forbidden(partner, kind):
    r = partner.get(f"{BASE_URL}/api/desk/pulse/{kind}", timeout=30)
    assert r.status_code == 403, r.text


@pytest.mark.parametrize("kind", ["program", "money"])
def test_unauth(kind):
    r = requests.get(f"{BASE_URL}/api/desk/pulse/{kind}", timeout=30)
    assert r.status_code in (401, 403)


def _metric(sa, key):
    r = sa.get(f"{BASE_URL}/api/nex-os/capability-metrics", timeout=60)
    assert r.status_code == 200, r.text
    return r.json()


def test_capability_metrics_match(sa, program, money):
    cm = _metric(sa, None)
    print("capability-metrics keys sample:", str(cm)[:1500])
    flat = cm.get("metrics", cm) if isinstance(cm, dict) else cm
    ck = flat.get("cap_re_checkin") if isinstance(flat, dict) else None
    inc = flat.get("cap_re_incidents") if isinstance(flat, dict) else None
    print("cap_re_checkin:", ck, "cap_re_incidents:", inc)
    assert ck is not None and inc is not None
    import re
    num = lambda x: int(re.search(r"\d[\d,]*", str(x.get("value", x) if isinstance(x, dict) else x)).group().replace(",", ""))
    assert num(ck) == program["tiles"]["checkins"]["value"]
    assert num(inc) == money["tiles"]["incidents"]["value"]


def test_dues_matches_board(sa, money):
    d = money["tiles"]["dues_week"]
    r = sa.get(f"{BASE_URL}/api/fin/flow/dues", params={"week": d["week"]}, timeout=60)
    assert r.status_code == 200, r.text
    m = r.json()["month_totals"]
    assert abs(round(m["rent_collected"] + m["cm_collected"], 2) - d["value"]) < 0.01
    assert abs(round(m["rent_expected"] + m["cm_expected"], 2) - d["charged"]) < 0.01
    assert r.json()["week"] == d["week"]
