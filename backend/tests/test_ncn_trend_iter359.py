# NCN Compliance Analysis (c2c-trend) API, card access gating and the 6 AM morning() job — iteration 359
import asyncio
import os
import sys
import uuid
from datetime import datetime
from zoneinfo import ZoneInfo

import bcrypt
import pymongo
import pytest
import requests

sys.path.insert(0, "/app/backend")
BASE_URL = os.environ.get("REACT_APP_BACKEND_URL").rstrip("/")
API = f"{BASE_URL}/api"
mdb = pymongo.MongoClient(os.environ["MONGO_URL"])[os.environ["DB_NAME"]]
ET = ZoneInfo("America/New_York")
PIN = "864213"


def _sign(ident, pin):
    r = requests.post(f"{API}/auth/sign-in", json={"identifier": ident, "pin": pin}, timeout=30)
    assert r.status_code == 200, r.text
    return {"Authorization": f"Bearer {r.json()['token']}"}


@pytest.fixture(scope="module")
def sa():
    return _sign("qa.sa@theexchangealliance.org", "246810")


@pytest.fixture(scope="module")
def staff_users():
    """Temp TEST_ staff: one with Edit on cap_fin_ncn_trend, one with View on cap_fin_04, one with nothing."""
    made = {}
    for key, access in (("trend", {"cap_fin_ncn_trend": "edit"}), ("fin04", {"cap_fin_04": "view"}), ("none", {"cap_00": "view"})):
        uid = f"test-ncntrend-{key}-{uuid.uuid4().hex[:6]}"
        email = f"{uid}@example.com"
        mdb.users.insert_one({"id": uid, "email": email, "name": f"TEST_NcnTrend {key}", "role": "staff", "status": "active", "staff_permissions": [],
                              "card_access": access, "pin_hash": bcrypt.hashpw(PIN.encode(), bcrypt.gensalt()).decode(), "created_at": datetime.utcnow().isoformat()})
        made[key] = (uid, email)
    yield {k: _sign(e, PIN) for k, (_, e) in made.items()}
    mdb.users.delete_many({"id": {"$in": [u for u, _ in made.values()]}})


# GET /api/fin/c2c-trend — shape, ranges, sorting
class TestTrendShape:
    @pytest.mark.parametrize("days", [2, 7, 30])
    def test_ranges(self, sa, days):
        r = requests.get(f"{API}/fin/c2c-trend", params={"days": days}, headers=sa, timeout=60)
        assert r.status_code == 200, r.text
        d = r.json()
        for k in ("series", "today", "yesterday", "trend", "flips", "residents", "areas"):
            assert k in d
        assert 1 <= len(d["series"]) <= days
        assert d["trend"] in ("up", "down", "flat")
        s = d["series"][-1]
        for k in ("date", "green", "red", "pct", "residents", "rebuilt", "employed", "schedule", "paycheck", "rent_pact", "checkin", "session", "documents", "baseline", "ncn"):
            assert k in s, k
        assert d["today"] == s
        assert s["pct"] == round(100 * s["green"] / max(s["green"] + s["red"], 1), 1)
        dates = [x["date"] for x in d["series"]]
        assert dates == sorted(dates)
        # residents sorted worst first
        reds = [p["red"] for p in d["residents"]]
        assert reds == sorted(reds, reverse=True)
        assert all(p["trend"] in ("up", "down", "flat") for p in d["residents"])
        assert all(set(f) >= {"resident_id", "name", "turned_red", "turned_green"} for f in d["flips"])

    def test_month_has_rebuilt_days(self, sa):
        d = requests.get(f"{API}/fin/c2c-trend", params={"days": 30}, headers=sa, timeout=60).json()
        rebuilt = [x for x in d["series"] if x["rebuilt"]]
        assert len(rebuilt) >= 28, f"only {len(rebuilt)} rebuilt days"
        # rebuilt days: employed / rent_pact null → count 0
        assert all(x["employed"] == 0 and x["rent_pact"] == 0 for x in rebuilt)
        row = mdb.fin_c2c_daily.find_one({"rebuilt": True}, {"_id": 0})
        assert row["pills"]["employed"] is None and row["pills"]["rent_pact"] is None

    def test_today_is_live_today_et(self, sa):
        d = requests.get(f"{API}/fin/c2c-trend", params={"days": 2}, headers=sa, timeout=60).json()
        assert d["today"]["date"] == datetime.now(ET).date().isoformat()
        assert d["today"]["rebuilt"] is False

    def test_one_resident(self, sa):
        allp = requests.get(f"{API}/fin/c2c-trend", params={"days": 7}, headers=sa, timeout=60).json()
        rid = allp["residents"][0]["resident_id"]
        d = requests.get(f"{API}/fin/c2c-trend", params={"days": 7, "resident_id": rid}, headers=sa, timeout=60).json()
        assert all(x["residents"] == 1 for x in d["series"])
        assert [p["resident_id"] for p in d["residents"]] == [rid]
        assert d["today"]["green"] == allp["residents"][0]["green"]
        assert all(f["resident_id"] == rid for f in d["flips"])

    def test_unknown_resident_empty(self, sa):
        d = requests.get(f"{API}/fin/c2c-trend", params={"resident_id": "nope-xyz"}, headers=sa, timeout=60).json()
        assert d["series"] == [] and d["today"] is None and d["trend"] == "flat"

    def test_days_clamped(self, sa):
        assert requests.get(f"{API}/fin/c2c-trend", params={"days": 0}, headers=sa, timeout=60).status_code == 200
        assert requests.get(f"{API}/fin/c2c-trend", params={"days": "abc"}, headers=sa, timeout=60).status_code == 422

    def test_one_row_per_date_resident(self):
        dups = list(mdb.fin_c2c_daily.aggregate([{"$group": {"_id": {"d": "$date", "r": "$resident_id"}, "n": {"$sum": 1}}}, {"$match": {"n": {"$gt": 1}}}]))
        assert dups == []


# POST /api/fin/c2c-trend/snapshot
class TestSnapshot:
    def test_sa_snapshot(self, sa):
        before = mdb.fin_c2c_daily.count_documents({})
        r = requests.post(f"{API}/fin/c2c-trend/snapshot", headers=sa, timeout=60)
        assert r.status_code == 200, r.text
        n = r.json()["residents"]
        assert isinstance(n, int) and n > 0
        today = datetime.now(ET).date().isoformat()
        assert mdb.fin_c2c_daily.count_documents({"date": today, "rebuilt": False}) >= n
        assert mdb.fin_c2c_daily.count_documents({}) - before <= n

    def test_unauth(self):
        assert requests.get(f"{API}/fin/c2c-trend", timeout=30).status_code in (401, 403)
        assert requests.post(f"{API}/fin/c2c-trend/snapshot", timeout=30).status_code in (401, 403)


# card_access gating
class TestAccess:
    def test_trend_card_reads(self, staff_users):
        assert requests.get(f"{API}/fin/c2c-trend", headers=staff_users["trend"], timeout=60).status_code == 200

    def test_fin04_view_reads(self, staff_users):
        assert requests.get(f"{API}/fin/c2c-trend", headers=staff_users["fin04"], timeout=60).status_code == 200

    def test_no_card_denied(self, staff_users):
        assert requests.get(f"{API}/fin/c2c-trend", headers=staff_users["none"], timeout=60).status_code == 403

    def test_non_sa_snapshot_403(self, staff_users):
        for k in ("trend", "fin04", "none"):
            r = requests.post(f"{API}/fin/c2c-trend/snapshot", headers=staff_users[k], timeout=60)
            assert r.status_code == 403, (k, r.status_code, r.text)


# finance_engine.c2c_trend.morning(db, now)
class TestMorning:
    def _run(self, now):
        from motor.motor_asyncio import AsyncIOMotorClient
        from finance_engine.c2c_trend import morning

        async def go():
            db = AsyncIOMotorClient(os.environ["MONGO_URL"])[os.environ["DB_NAME"]]
            return await morning(db, now)
        return asyncio.run(go())

    def test_before_6_none(self):
        t = datetime.now(ET).replace(hour=5, minute=59)
        assert self._run(t) is None

    def test_after_6_already_taken_none(self):
        t = datetime.now(ET).replace(hour=6, minute=5)
        assert mdb.fin_c2c_daily.find_one({"date": t.date().isoformat(), "rebuilt": False})
        assert self._run(t) is None

    def test_after_6_new_day_takes(self):
        # far-future fake date so it can't collide with real data; rows are removed right after
        t = datetime(2099, 1, 5, 6, 1, tzinfo=ET)
        try:
            n = self._run(t)
            assert isinstance(n, int) and n > 0
            assert mdb.fin_c2c_daily.count_documents({"date": "2099-01-05", "rebuilt": False}) == n
            assert self._run(t) is None  # once only
            assert self._run(datetime(2099, 1, 6, 10, 59, tzinfo=ZoneInfo("UTC"))) is None  # 5:59 ET
        finally:
            mdb.fin_c2c_daily.delete_many({"date": {"$in": ["2099-01-05", "2099-01-06"]}})
