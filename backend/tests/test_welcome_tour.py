# Resident welcome tour API tests: steps script, TTS audio, seen flag
import asyncio
import os
import sys

import pytest
import requests
from dotenv import load_dotenv

sys.path.insert(0, "/app/backend")
load_dotenv("/app/backend/.env")
load_dotenv("/app/frontend/.env")
BASE_URL = os.environ.get("REACT_APP_BACKEND_URL").rstrip("/")
W = f"{BASE_URL}/api/re/portal/resident/welcome"
RID = "deca1816-c1e9-46b7-8105-fec506831842"  # Z-Andrew


def _run(coro_fn):
    from motor.motor_asyncio import AsyncIOMotorClient
    async def go():
        db = AsyncIOMotorClient(os.environ["MONGO_URL"])[os.environ["DB_NAME"]]
        return await coro_fn(db)
    return asyncio.run(go())


@pytest.fixture(scope="module")
def token():
    from resident_engine.portal import issue_token
    async def f(db):
        await db.re_residents.update_one({"id": RID}, {"$unset": {"welcome_seen_at": 1}})
        return (await issue_token(db, RID, {"name": "qa"}))["token"]
    t = _run(f)
    yield t
    _run(lambda db: db.re_residents.update_one({"id": RID}, {"$unset": {"welcome_seen_at": 1}}))


# Steps script
def test_steps_unseen(token):
    r = requests.get(W, params={"token": token}, timeout=30)
    assert r.status_code == 200
    d = r.json()
    assert d["seen"] is False
    assert isinstance(d["first_name"], str) and d["first_name"]
    assert len(d["steps"]) == 16
    for s in d["steps"]:
        assert set(["scene", "focus", "kicker", "title", "text"]) <= set(s)
        assert s["scene"] in ("cover", "baseline", "portal")
    assert d["steps"][1]["kicker"] == "Commitment to Career"
    blob = " ".join(s["kicker"] + s["title"] + s["text"] for s in d["steps"]).lower()
    assert "cradle" not in blob
    words = sum(len(s["text"].split()) for s in d["steps"])
    print("total words", words, "~min", words / 165)


def test_steps_bad_token():
    assert requests.get(W, params={"token": "rp_bad"}, timeout=30).status_code == 401


# Audio
@pytest.mark.parametrize("i", list(range(16)))
def test_audio(token, i):
    r = requests.get(f"{W}/audio/{i}", params={"token": token}, timeout=90)
    assert r.status_code == 200
    assert r.headers["content-type"].startswith("audio/mpeg")
    assert len(r.content) > 10000


def test_audio_out_of_range(token):
    assert requests.get(f"{W}/audio/16", params={"token": token}, timeout=30).status_code == 404
    assert requests.get(f"{W}/audio/-1", params={"token": token}, timeout=30).status_code == 404


def test_audio_bad_token():
    assert requests.get(f"{W}/audio/0", params={"token": "rp_bad"}, timeout=30).status_code == 401


# Seen flag
def test_seen_idempotent(token):
    r1 = requests.post(f"{W}/seen", params={"token": token}, timeout=30)
    assert r1.status_code == 200 and r1.json()["ok"] is True
    ts = r1.json()["seen_at"]
    r2 = requests.post(f"{W}/seen", params={"token": token}, timeout=30)
    assert r2.json()["seen_at"] == ts
    g = requests.get(W, params={"token": token}, timeout=30).json()
    assert g["seen"] is True and g["seen_at"] == ts


def test_seen_bad_token():
    assert requests.post(f"{W}/seen", params={"token": "rp_bad"}, timeout=30).status_code == 401
