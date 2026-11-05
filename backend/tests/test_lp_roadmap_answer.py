"""Life Pass Homework 'Send answer' (30-Day Stabilization Roadmap): shared 5-character rule, AI advisory only."""
import os

import pytest
import requests
from pymongo import MongoClient

from resident_engine.answer_rule import MIN_ANSWER_CHARS, answer_len

BASE = os.environ["REACT_APP_BACKEND_URL"].rstrip("/") + "/api"


@pytest.mark.parametrize("text,ok", [("ok", False), ("    ", False), ("\n\n\t ", False), ("  a   b  ", False), ("3 jobs", True), ("12345", True),
                                     ("I did it, 2 pages", True), ("🙏🙏🙏🙏🙏", True), ("añoñé", True), ("x" * 5000, True)])
def test_rule(text, ok):
    assert (answer_len(text) >= MIN_ANSWER_CHARS) is ok


def test_collapse_and_trim():
    assert answer_len("  3   jobs \n applied  ") == len("3 jobs applied")


@pytest.fixture(scope="module")
def ctx():
    db = MongoClient(os.environ["MONGO_URL"])[os.environ["DB_NAME"]]
    res = db.re_residents.find_one({"roadmap.stabilization.status": {"$nin": ["completed", "complete"]}, "status": "active",
                                    "roadmap.stabilization.questions.1": {"$exists": True}}, {"_id": 0, "id": 1, "roadmap": 1})
    if not res:
        pytest.skip("no resident with an open roadmap")
    st = next(s for s in res["roadmap"]["stabilization"] if s.get("status") not in ("completed", "complete"))
    si = res["roadmap"]["stabilization"].index(st)
    qi = next((i for i, q in enumerate(st["questions"]) if not (isinstance(q.get("answer"), dict) and q["answer"].get("accepted"))), None)
    if qi is None:
        pytest.skip("no unanswered question")
    yield db, res, st, si, qi, None


def test_api_short_and_ok(ctx):
    db, res, st, si, qi, _ = ctx
    import asyncio
    from motor.motor_asyncio import AsyncIOMotorClient
    from resident_engine.portal import issue_token
    adb = AsyncIOMotorClient(os.environ["MONGO_URL"])[os.environ["DB_NAME"]]
    link = asyncio.get_event_loop().run_until_complete(issue_token(adb, res["id"], {"id": None, "name": "pytest"}))
    tok = link["path"].split("token=")[-1]
    before = st["questions"][qi].get("answer")
    url = f"{BASE}/lp/portal/resident/roadmap-tasks/{st['stage']}/answer"
    try:
        r = requests.post(url, params={"token": tok}, json={"index": qi, "text": "   ok   "})
        assert r.status_code == 422 and "3 more characters" in r.json()["detail"]
        r = requests.post(url, params={"token": tok}, json={"index": qi, "text": "  3 jobs  "})
        assert r.status_code == 200 and r.json()["accepted"] and r.json()["feedback"] == ""
        r2 = requests.post(url, params={"token": tok}, json={"index": qi, "text": "  3 jobs  "})  # double tap
        assert r2.status_code == 200
        a = db.re_residents.find_one({"id": res["id"]}, {"_id": 0, "roadmap": 1})["roadmap"]["stabilization"][si]["questions"][qi]["answer"]
        assert a["value"] == "3 jobs" and a["status"] == "submitted" and a["needs_review"] and a["attempts"] == ((before or {}).get("attempts") or 0) + 1
    finally:
        db.re_residents.update_one({"id": res["id"]}, {"$set": {f"roadmap.stabilization.{si}.questions.{qi}.answer": before,
                                                                f"roadmap.stabilization.{si}.status": st.get("status")}})
