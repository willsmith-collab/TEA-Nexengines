# Finance Report period cards: dues / LOC / recap open items follow the selected month; bad intake fallback; unlocked statement drives cards
import asyncio
import os
import sys
import uuid
from datetime import date, datetime, timezone

import pytest
import requests
from pymongo import MongoClient

sys.path.insert(0, "/app/backend")
BASE_URL = os.environ.get("REACT_APP_BACKEND_URL").rstrip("/")
SID = "a1f2d339-37ea-45b6-b1fa-7223a96fa531"


def _env(k):
    for line in open("/app/backend/.env"):
        if line.startswith(k + "="):
            return line.split("=", 1)[1].strip().strip('"')


@pytest.fixture(scope="module")
def s():
    r = requests.post(f"{BASE_URL}/api/auth/sign-in", json={"identifier": "qa.sa@theexchangealliance.org", "pin": "246810"})
    if r.status_code != 200:
        pytest.skip(f"login failed {r.status_code}")
    tok = r.json().get("token") or r.json().get("access_token")
    ss = requests.Session()
    ss.headers["Authorization"] = f"Bearer {tok}"
    return ss


@pytest.fixture(scope="module")
def db():
    return MongoClient(_env("MONGO_URL"))[_env("DB_NAME")]


@pytest.fixture(scope="module")
def dues(s):
    out = {}
    for m in ("2026-05", "2026-07", "2026-10"):
        r = s.get(f"{BASE_URL}/api/fin/flow/dues", params={"month": m})
        assert r.status_code == 200, r.text
        out[m] = r.json()
    return out


# Dues per month: LOC / active / owed to landlord differ
def test_dues_months_differ(dues):
    for m, d in dues.items():
        print(m, d["line_of_credit"], d["counts"], d["to_date"]["owed_to_landlord"], d["to_date"]["rent_collected"])
    assert dues["2026-05"]["line_of_credit"] == pytest.approx(2573.8, abs=0.01)
    assert dues["2026-05"]["counts"]["active"] == 17
    assert dues["2026-07"]["line_of_credit"] == pytest.approx(31240.57, abs=0.01)
    assert dues["2026-07"]["counts"]["active"] == 41
    assert dues["2026-10"]["line_of_credit"] == pytest.approx(28058.31, abs=0.01)
    assert dues["2026-10"]["counts"]["active"] == 38
    assert len({d["to_date"]["rent_collected"] for d in dues.values()}) >= 2


# Resident week counts cut to period end
def test_dues_weeks_cut(dues):
    may = {x["id"]: x for x in dues["2026-05"]["residents"]}
    octo = {x["id"]: x for x in dues["2026-10"]["residents"]}
    common = set(may) & set(octo)
    assert common
    for rid in common:
        assert may[rid]["weeks"] <= octo[rid]["weeks"]
    assert any(may[r]["weeks"] < octo[r]["weeks"] for r in common)
    for d in dues.values():
        assert max(x["weeks"] for x in d["residents"]) < 200  # no 2508-week resident


# Week param
def test_dues_week_param(s, dues):
    r = s.get(f"{BASE_URL}/api/fin/flow/dues", params={"week": "2026-07-17"})
    assert r.status_code == 200, r.text
    d = r.json()
    print("week", d["week"], d["line_of_credit"], d["counts"])
    assert d["week"] == "2026-07-17"
    assert d["line_of_credit"] != dues["2026-10"]["line_of_credit"]


# Resident detail limited to period end; full stay without params
def test_resident_weeks_upto(s, dues):
    rid = max(dues["2026-07"]["residents"], key=lambda x: x["weeks"])["id"]
    r = s.get(f"{BASE_URL}/api/fin/flow/dues/{rid}", params={"month": "2026-07"})
    assert r.status_code == 200
    jul = r.json()
    assert all(w["week_ending"] <= "2026-07-31" for w in jul["weeks_detail"])
    full = s.get(f"{BASE_URL}/api/fin/flow/dues/{rid}").json()
    assert max(w["week_ending"] for w in full["weeks_detail"]) > "2026-07-31"
    assert full["weeks"] > jul["weeks"]
    jl = {x["id"]: x for x in dues["2026-07"]["residents"]}[rid]
    assert jl["weeks"] == jul["weeks"] and jl["line_of_credit"] == pytest.approx(jul["line_of_credit"], abs=0.01)


# Defer toggle on/off restores
def test_defer_toggle(s, dues):
    x = dues["2026-10"]["residents"][0]
    rid = x["id"]
    before = s.get(f"{BASE_URL}/api/fin/flow/dues/{rid}").json()
    wk = next(w for w in before["weeks_detail"] if w["due"] and not w["rent_deferred"])
    try:
        r = s.post(f"{BASE_URL}/api/fin/flow/dues/{rid}/defer", json={"week": wk["week_ending"], "kind": "rent", "deferred": True})
        assert r.status_code == 200, r.text
        assert r.json()["rent_deferred"] == before["rent_deferred"] + 175
    finally:
        r = s.post(f"{BASE_URL}/api/fin/flow/dues/{rid}/defer", json={"week": wk["week_ending"], "kind": "rent", "deferred": False})
        assert r.status_code == 200
    assert r.json()["line_of_credit"] == before["line_of_credit"]


# Recap open items by period
def test_recap_open_items(s):
    a = s.get(f"{BASE_URL}/api/fin/recap", params={"month": "2026-05"})
    b = s.get(f"{BASE_URL}/api/fin/recap", params={"month": "2026-10"})
    assert a.status_code == 200 and b.status_code == 200
    oa, ob = a.json()["open_items"], b.json()["open_items"]
    print("open may", oa)
    print("open oct", ob)
    assert oa != ob


# bad_intake / move_in unit
def test_move_in_unit():
    from finance_engine.dues import bad_intake, move_in
    t = date(2026, 10, 23)
    assert move_in({"intake_date": "1978-10-02", "created_at": "2026-10-21T10:00:00+00:00"}, t) == date(2026, 10, 21)
    assert move_in({"intake_date": "2027-01-01", "created_at": "2026-10-21T10:00:00+00:00"}, t) == date(2026, 10, 21)
    assert move_in({"intake_date": "2026-01-05", "created_at": "2026-10-21T10:00:00+00:00"}, t) == date(2026, 1, 5)
    assert move_in({"intake_date": None, "created_at": "2026-10-21"}, t) == date(2026, 10, 21)
    assert not bad_intake(date(2025, 10, 22), date(2026, 10, 21), t)


# fix_bad_intake migration
def test_fix_bad_intake(db):
    from motor.motor_asyncio import AsyncIOMotorClient
    from finance_engine import dues as D
    rid = f"TEST_{uuid.uuid4()}"
    today = datetime.now(timezone.utc).isoformat()
    db[D.RESIDENTS].insert_one({"id": rid, "first_name": "TEST_Bad", "last_name": "Intake", "status": "archived", "archived_at": today,
                                "intake_date": "1978-10-02", "created_at": today})
    try:
        async def go():
            c = AsyncIOMotorClient(_env("MONGO_URL"))
            await D.fix_bad_intake(c[_env("DB_NAME")])
        asyncio.run(go())
        r = db[D.RESIDENTS].find_one({"id": rid})
        assert r["intake_date"] == today[:10]
        assert r["intake_date_was"] == "1978-10-02"
        assert r.get("intake_date_fixed_reason")
    finally:
        db[D.RESIDENTS].delete_one({"id": rid})
    bad = db[D.RESIDENTS].count_documents({"intake_date": {"$lt": "1990"}})
    assert bad == 0


# Unlocked statement still drives cards; re-lock at end
def test_unlocked_statement_drives(s, db):
    try:
        r = s.post(f"{BASE_URL}/api/fin/statements/{SID}/unlock")
        assert r.status_code == 200, r.text
        f = s.get(f"{BASE_URL}/api/fin/flow", params={"month": "2026-05"}).json()["summary"]
        print(f)
        assert round(f["in"], 2) == 5168.45 and round(f["out"], 2) == 16027.61
        assert round(f.get("internal", 0), 2) == 6374.32
        d = s.get(f"{BASE_URL}/api/fin/flow/dues", params={"month": "2026-05"}).json()
        assert d["month_totals"]["rent_collected"] == 1925
    finally:
        r = s.post(f"{BASE_URL}/api/fin/statements/{SID}/lock")
        assert r.status_code == 200, r.text
    doc = db["fin_statements"].find_one({"id": SID}) or {}
    print("locked:", doc.get("locked"))


# Regression locked May
def test_regression_may(s):
    f = s.get(f"{BASE_URL}/api/fin/flow", params={"month": "2026-05"}).json()["summary"]
    assert round(f["in"], 2) == 5168.45 and round(f["out"], 2) == 16027.61
    r = s.get(f"{BASE_URL}/api/fin/statements/{SID}/dues-check")
    if r.status_code == 404:
        r = s.get(f"{BASE_URL}/api/fin/flow/dues-check", params={"month": "2026-05"})
    assert r.status_code == 200, r.text
    t = r.json()["totals"]
    print(t)
    assert [round(v) for v in t.values()][:4] == [1925, 1286, 2275, 1536] or sorted(round(v) for v in t.values()) == sorted([1925, 1286, 2275, 1536])
