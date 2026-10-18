"""Run with -n0 (portal tokens are minted per module; parallel workers revoke each other). Check-In Board: resident weekly reflection questions (portal GET/POST) + staff /re/checkin-board tiles/rows/flags."""
import asyncio
import os
import sys
import uuid
from datetime import datetime, timedelta, timezone

import pytest
import requests
from pymongo import MongoClient

sys.path.insert(0, "/app/backend")
BASE_URL = os.environ.get("REACT_APP_BACKEND_URL").rstrip("/")
API = f"{BASE_URL}/api"
TIM = "74490b99-3db6-46ea-b815-2989fe133349"
ANDREW = "deca1816-c1e9-46b7-8105-fec506831842"
HEATHER = "988b98c4-307f-495f-bda3-7bdfd2fc0680"
WILL = "a142a15d-3913-4c9c-820c-ed389613c8d9"
Z = [TIM, ANDREW, HEATHER]
ENV = dict(line.strip().split("=", 1) for line in open("/app/backend/.env") if "=" in line and not line.startswith("#"))


def _db():
    return MongoClient(ENV["MONGO_URL"].strip('"'))[ENV["DB_NAME"].strip('"')]


def _token(rid):
    from motor.motor_asyncio import AsyncIOMotorClient
    from resident_engine.portal import issue_token

    async def go():
        c = AsyncIOMotorClient(ENV["MONGO_URL"].strip('"'))
        t = await issue_token(c[ENV["DB_NAME"].strip('"')], rid, {"name": "qa"})
        c.close()
        return t["token"]
    return asyncio.run(go())


def _cleanup(db):
    db.re_checkin_answers.delete_many({"resident_id": {"$in": Z}})
    db.re_checkins.delete_many({"resident_id": {"$in": Z}})


ALL_A = [{"no": n, "option": "a"} for n in range(1, 11)]
MIX = [{"no": n, "option": "abcd"[n % 4]} for n in range(1, 11)]


@pytest.fixture(scope="module")
def ctx():
    db = _db()
    _cleanup(db)
    r = requests.post(f"{API}/auth/login", json={"email": "qa.sa@theexchangealliance.org", "password": "QaSuper2026!x"}, timeout=30)
    assert r.status_code == 200, r.text
    s = requests.Session()
    s.headers.update({"Authorization": f"Bearer {r.json()['token']}"})
    yield {"db": db, "s": s, "tim": _token(TIM), "andrew": _token(ANDREW)}
    _cleanup(db)


# --- Portal GET
class TestPortalQuestions:
    def test_get_shape_and_due(self, ctx):
        r = requests.get(f"{API}/re/portal/resident/weekly-questions", params={"token": ctx["tim"]}, timeout=30)
        assert r.status_code == 200, r.text
        d = r.json()
        assert len(d["questions"]) == 10
        assert all(len(q["options"]) == 4 and [o["score"] for o in q["options"]] == [4, 3, 2, 1] for q in d["questions"])
        assert set(d["groups"]) == {"inner", "vocation", "spiritual", "touchpoint", "trajectory"}
        from collections import Counter
        assert Counter(q["group"] for q in d["questions"]) == {g: 2 for g in d["groups"]}
        assert d["due"] is True and d["last"] is None and d["next_on"] is None

    def test_bad_token_401(self, ctx):
        r = requests.get(f"{API}/re/portal/resident/weekly-questions", params={"token": "rp_bogus"}, timeout=30)
        assert r.status_code == 401

    def test_missing_token_422(self, ctx):
        assert requests.get(f"{API}/re/portal/resident/weekly-questions", timeout=30).status_code == 422


# --- Portal POST validation / persistence / 409
class TestPortalAnswer:
    def _post(self, ctx, answers, who="tim"):
        return requests.post(f"{API}/re/portal/resident/weekly-questions", params={"token": ctx[who]}, json={"answers": answers}, timeout=30)

    def test_422_nine_answers(self, ctx):
        assert self._post(ctx, ALL_A[:9]).status_code == 422

    def test_422_invalid_option(self, ctx):
        bad = ALL_A[:9] + [{"no": 10, "option": "z"}]
        r = self._post(ctx, bad)
        assert r.status_code == 422 and "every question" in r.text

    def test_422_invalid_no(self, ctx):
        assert self._post(ctx, ALL_A[:9] + [{"no": 11, "option": "a"}]).status_code == 422

    def test_422_duplicate_no(self, ctx):
        r = self._post(ctx, ALL_A[:9] + [{"no": 1, "option": "b"}])
        assert r.status_code == 422 and "all 10" in r.text

    def test_nothing_stored_after_invalid(self, ctx):
        assert ctx["db"].re_checkin_answers.count_documents({"resident_id": TIM}) == 0

    def test_post_with_prior_week(self, ctx):
        db = ctx["db"]
        old = (datetime.now(timezone.utc) - timedelta(days=8)).isoformat()
        rows = [{"no": n, "group": "x", "option": "d", "text": "t", "score": 1} for n in range(1, 11)]
        for n in (1, 2):
            rows[n - 1]["group"] = "inner"
        db.re_checkin_answers.insert_one({"id": str(uuid.uuid4()), "resident_id": TIM, "answers": rows, "score": 0, "submitted_at": old})
        g = requests.get(f"{API}/re/portal/resident/weekly-questions", params={"token": ctx["tim"]}, timeout=30).json()
        assert g["due"] is True and g["last"]["score"] == 0
        r = self._post(ctx, MIX)
        assert r.status_code == 200, r.text
        d = r.json()
        # MIX options: n%4 -> 1:b(3) 2:c(2) 3:d(1) 4:a(4) ... sum
        exp_sum = sum(4 - "abcd".index("abcd"[n % 4]) for n in range(1, 11))
        assert d["score"] == round((exp_sum - 10) / 30 * 100)
        assert [a["no"] for a in d["answers"]] == list(range(1, 11))
        assert "_id" not in d
        assert db.re_checkin_answers.count_documents({"resident_id": TIM}) == 2

    def test_409_within_week(self, ctx):
        r = self._post(ctx, ALL_A)
        assert r.status_code == 409

    def test_get_not_due_after(self, ctx):
        g = requests.get(f"{API}/re/portal/resident/weekly-questions", params={"token": ctx["tim"]}, timeout=30).json()
        assert g["due"] is False and g["next_on"] == (datetime.now(timezone.utc).date() + timedelta(days=7)).isoformat()

    def test_all_a_score_100(self, ctx):
        r = self._post(ctx, ALL_A, who="andrew")
        assert r.status_code == 200 and r.json()["score"] == 100


# --- Staff board
class TestBoard:
    def test_requires_auth(self, ctx):
        assert requests.get(f"{API}/re/checkin-board", timeout=30).status_code in (401, 403)

    def test_board_rows_and_flags(self, ctx):
        s, db = ctx["s"], ctx["db"]
        ck = s.post(f"{API}/re/checkins", json={"resident_id": HEATHER, "checkin_date": datetime.now(timezone.utc).date().isoformat(),
                                                 "employment_status": "employed_full_time", "mood_rating": 4}, timeout=30)
        assert ck.status_code == 201, ck.text
        r = s.get(f"{API}/re/checkin-board", timeout=30)
        assert r.status_code == 200, r.text
        d = r.json()
        assert set(d["tiles"]) == {"never", "due", "draft", "awaiting_review", "too_soon", "answers_due", "payouts"}
        active = set(db.re_residents.distinct("id", {"status": "active"}))
        archived = set(db.re_residents.distinct("id", {"status": "archived"}))
        ids = {x["resident_id"] for x in d["rows"]}
        assert ids == active and not (ids & archived)
        rows = {x["resident_id"]: x for x in d["rows"]}
        t = rows[TIM]
        assert t["score"] is not None and t["prev_score"] == 0 and t["answers_due"] is False
        assert len(t["answers"]) == 10 and all(a["prev"] == 1 for a in t["answers"])
        assert t["never"] is True and t["due"] is True
        a = rows[ANDREW]
        assert a["score"] == 100 and a["prev_score"] is None and all(x["prev"] is None for x in a["answers"])
        h = rows[HEATHER]
        assert h["draft"] == ck.json()["id"] and h["never"] is False and h["answers_due"] is True and h["answers"] == []
        assert d["tiles"]["never"] == sum(x["never"] for x in d["rows"])
        assert d["tiles"]["draft"] == sum(bool(x["draft"]) for x in d["rows"])
        assert len(d["questions"]) == 10 and "options" not in d["questions"][0]
