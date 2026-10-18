# Tier 3 Resident Dashboard: GET /api/re/resident-dashboard — shape, invariants, and rule spot-checks against Mongo (read-only)
import os
import asyncio
from datetime import date, datetime, timedelta, timezone

import pytest
import requests
from dotenv import load_dotenv
from motor.motor_asyncio import AsyncIOMotorClient

load_dotenv("/app/frontend/.env")
load_dotenv("/app/backend/.env")
BASE_URL = os.environ.get("REACT_APP_BACKEND_URL").rstrip("/")
URL = f"{BASE_URL}/api/re/resident-dashboard"
KEYS = ["pillar_verification", "pillar_assignment", "case_mgmt", "life_skills", "spiritual", "checkin_pillar", "review", "rent", "money",
        "schedule", "weekly_checkin", "room", "property", "room_ready", "intake", "incidents", "memos", "portal"]
PILLARS = {"case_mgmt": "PILLAR_1_INNER", "life_skills": "PILLAR_2_VOCATION", "spiritual": "PILLAR_3_SPIRIT", "checkin_pillar": "PILLAR_4_DAILY"}


def run(coro):
    return asyncio.get_event_loop().run_until_complete(coro) if False else asyncio.run(coro)


@pytest.fixture(scope="module")
def token():
    r = requests.post(f"{BASE_URL}/api/auth/login", json={"email": "qa.sa@theexchangealliance.org", "password": "QaSuper2026!x"})
    if r.status_code != 200:
        pytest.skip(f"login failed {r.status_code}")
    return r.json().get("token") or r.json().get("access_token")


@pytest.fixture(scope="module")
def data(token):
    r = requests.get(URL, headers={"Authorization": f"Bearer {token}"}, timeout=60)
    assert r.status_code == 200, r.text
    return r.json()


def _db():
    return AsyncIOMotorClient(os.environ["MONGO_URL"])[os.environ["DB_NAME"]]


def membership(d, key):
    c = next(c for c in d["cards"] if c["key"] == key)
    return {p["id"] for p in c["need"]}, {p["id"] for p in c["done"]}, c


class TestShape:
    def test_unauth_401(self):
        assert requests.get(URL, timeout=30).status_code == 401

    def test_bad_token_401(self):
        assert requests.get(URL, headers={"Authorization": "Bearer junk"}, timeout=30).status_code == 401

    def test_top_level(self, data):
        for k in ("active", "all_clear", "need_some", "need_many", "engines", "cards"):
            assert k in data
        assert data["engines"] == ["Pillars", "Finance", "Schedule", "Campus"]
        assert data["all_clear"] + data["need_some"] + data["need_many"] == data["active"]

    def test_18_cards(self, data):
        assert [c["key"] for c in data["cards"]] == KEYS
        for c in data["cards"]:
            for f in ("key", "engine", "label", "window", "need_count", "done_count", "need", "done"):
                assert f in c, (c["key"], f)
            assert c["engine"] in data["engines"]
            assert c["need_count"] == len(c["need"]) and c["done_count"] == len(c["done"])
            assert c["need_count"] + c["done_count"] == data["active"], c["key"]
            for p in c["need"] + c["done"]:
                assert {"id", "name", "text", "score"} <= set(p)

    def test_active_only(self, data):
        async def q():
            db = _db()
            return set(await db.re_residents.distinct("id", {"status": "active"})), set(await db.re_residents.distinct("id", {"status": {"$ne": "active"}}))
        active, other = run(q())
        assert data["active"] == len(active)
        for c in data["cards"]:
            ids = {p["id"] for p in c["need"] + c["done"]}
            assert ids == active, c["key"]
            assert not ids & other

    def test_rent_owed(self, data):
        need, _, c = membership(data, "rent")
        async def q():
            rows = await _db().fin_rent_roll.find({"resident_id": {"$in": list(need)}, "status": {"$in": ["overdue", "unpaid", "partial", "open"]}}, {"_id": 0}).to_list(None)
            return sum(r.get("amount_due") or 0 for r in rows)
        assert "owed" in c
        assert abs(c["owed"] - run(q())) < 0.01


class TestRulesVsMongo:
    def test_pillars(self, data):
        today = date.today()
        async def q():
            db = _db()
            ids = await db.re_residents.distinct("id", {"status": "active"})
            latest = {}
            async for a in db.re_pillar_assignments.find({"resident_id": {"$in": ids}, "archived": {"$ne": True}}, {"_id": 0}).sort("assigned_at", 1):
                latest[(a["resident_id"], a["pillar_id"])] = a
            return ids, latest
        ids, latest = run(q())
        for key, pid in PILLARS.items():
            need, done, _ = membership(data, key)
            for rid in ids:
                a = latest.get((rid, pid))
                good = bool(a and a["status"] == "staff_assessed" and a.get("staff_response_at")
                            and (today - date.fromisoformat(a["staff_response_at"][:10])).days <= 14)
                assert (rid in done) == good, (key, rid, a and a.get("status"), a and a.get("staff_response_at"))

    def test_review_room_property_incidents_memos_schedule(self, data):
        today = date.today()
        next_mon = (today + timedelta(days=7 - today.weekday())).isoformat()
        async def q():
            db = _db()
            ids = await db.re_residents.distinct("id", {"status": "active"})
            f = {"resident_id": {"$in": ids}}
            rv = {}
            for coll in ("re_resident_reviews", "resident_reviews"):
                async for v in db[coll].find(f, {"_id": 0}):
                    rv[v["resident_id"]] = max(rv.get(v["resident_id"], ""), v.get("reviewed_at") or "")
            rooms = set(await db.re_room_assignments.distinct("resident_id", {**f, "status": "active"}))
            off = set(await db.re_campus_checkouts.distinct("resident_id", {**f, "returned_at": None}))
            inc = set()
            async for i in db.re_incidents.find({"resident_ids": {"$in": ids}, "status": {"$in": ["open", "in_progress"]}}):
                inc |= set(i["resident_ids"]) & set(ids)
            memos = set(await db.resident_memos.distinct("resident_id", {**f, "status": {"$in": ["awaiting_reply", "response_received"]}, "deleted_at": None, "archived_at": None}))
            sch = set(await db.resident_employment_schedules.distinct("resident_id", {**f, "week_identifier": next_mon}))
            return ids, rv, rooms, off, inc, memos, sch
        ids, rv, rooms, off, inc, memos, sch = run(q())
        exp_need = {
            "review": {r for r in ids if not rv.get(r) or (today - date.fromisoformat(rv[r][:10])).days >= 8},
            "room": set(ids) - rooms, "property": off, "incidents": inc, "memos": memos, "schedule": set(ids) - sch,
        }
        for k, exp in exp_need.items():
            need, _, _ = membership(data, k)
            assert need == exp, (k, need ^ exp)
