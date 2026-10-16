"""Resident Reviews (weekly touchpoint): generate (LLM), save, history, Pillar Board touchpoint_due integration."""
import os

import pytest
import requests
from pymongo import MongoClient

BASE_URL = os.environ.get("REACT_APP_BACKEND_URL").rstrip("/")
API = f"{BASE_URL}/api"
QUASH = "83712329-d7ad-4e64-be95-c88ffc8380ee"
SECTIONS = ["Overall read:", "Conduct:", "Notes highlights:", "Watch items:"]


def _db():
    env = dict(line.strip().split("=", 1) for line in open("/app/backend/.env") if "=" in line and not line.startswith("#"))
    return MongoClient(env["MONGO_URL"].strip('"'))[env["DB_NAME"].strip('"')]


@pytest.fixture(scope="module")
def s():
    r = requests.post(f"{API}/auth/login", json={"email": "qa.sa@theexchangealliance.org", "password": "QaSuper2026!x"}, timeout=30)
    assert r.status_code == 200, r.text
    ss = requests.Session()
    ss.headers.update({"Authorization": f"Bearer {r.json()['token']}"})
    yield ss
    _db()["re_resident_reviews"].delete_many({"resident_id": QUASH, "note": {"$regex": "^TEST"}})


# --- generate ---
def test_generate_bad_days(s):
    assert s.post(f"{API}/re/residents/{QUASH}/reviews/generate", json={"days": 5}, timeout=30).status_code == 422


def test_generate_unknown(s):
    assert s.post(f"{API}/re/residents/nope-xyz/reviews/generate", json={"days": 7}, timeout=30).status_code == 404


def test_generate_no_auth():
    assert requests.post(f"{API}/re/residents/{QUASH}/reviews/generate", json={"days": 7}, timeout=30).status_code in (401, 403)


def test_generate_ok_no_save(s):
    db = _db()
    before = db["re_resident_reviews"].count_documents({})
    r = s.post(f"{API}/re/residents/{QUASH}/reviews/generate", json={"days": 30}, timeout=30)
    assert r.status_code == 200, r.text
    job = r.json()["job_id"]
    import time
    for _ in range(80):
        time.sleep(3)
        j = s.get(f"{API}/re/review-jobs/{job}", timeout=30).json()
        if j["status"] != "running":
            break
    assert j["status"] == "done", j
    d = j["result"]
    assert d["days"] == 30 and isinstance(d["counts"], dict)
    assert isinstance(d["answer_scores"], list) and all(0 <= x["relevance"] <= 100 for x in d["answer_scores"])
    for k in ["notes", "demerits", "incidents", "pillar_answers", "memos"]:
        assert k in d["counts"]
    for sec in SECTIONS:
        assert sec in d["summary"], f"missing {sec}: {d['summary'][:500]}"
    print("COUNTS", d["counts"]); print(d["summary"][:1500])
    assert db["re_resident_reviews"].count_documents({}) == before


# --- save / history ---
def test_save_validation(s):
    assert s.post(f"{API}/re/residents/{QUASH}/reviews", json={"days": 7, "summary": "   "}, timeout=30).status_code == 422
    assert s.post(f"{API}/re/residents/{QUASH}/reviews", json={"days": 9, "summary": "x"}, timeout=30).status_code == 422
    assert s.post(f"{API}/re/residents/nope-xyz/reviews", json={"days": 7, "summary": "x"}, timeout=30).status_code == 404


def test_legacy_imported(s):
    db = _db()
    legacy = list(db["re_resident_reviews"].find({"note": {"$not": {"$regex": "^TEST"}}}, {"_id": 0}))
    names = sorted((x["resident_name"], x["days"]) for x in legacy)
    print("LEGACY", names, [x.get("reviewed_by") for x in legacy])
    assert len(legacy) >= 3
    r = s.get(f"{API}/re/residents/{QUASH}/reviews", timeout=30)
    assert r.status_code == 200
    rv = r.json()["reviews"]
    assert any(x["days"] == 7 and "Will" in (x.get("reviewed_by") or {}).get("name", "") for x in rv)


def test_save_and_board(s):
    b0 = s.get(f"{API}/re/pillar-board", timeout=60).json()
    row0 = next(x for x in b0["rows"] if x["resident_id"] == QUASH)
    assert {"last_touchpoint", "touchpoint_days", "last_review_by"} <= set(row0)
    r = s.post(f"{API}/re/residents/{QUASH}/reviews",
               json={"days": 7, "summary": "Overall read: test\nConduct: none\nNotes highlights: none\nWatch items: none",
                     "counts": {"notes": 1}, "note": "TEST note pytest"}, timeout=30)
    assert r.status_code == 200, r.text
    d = r.json()
    assert d["reviewed_by"]["email"] == "qa.sa@theexchangealliance.org" if "email" in d["reviewed_by"] else d["reviewed_by"].get("name")
    assert "_id" not in d
    h = s.get(f"{API}/re/residents/{QUASH}/reviews", timeout=30).json()["reviews"]
    assert h[0]["id"] == d["id"] and h[0]["note"] == "TEST note pytest"
    assert all(h[i]["reviewed_at"] >= h[i + 1]["reviewed_at"] for i in range(len(h) - 1))
    b1 = s.get(f"{API}/re/pillar-board", timeout=60).json()
    row1 = next(x for x in b1["rows"] if x["resident_id"] == QUASH)
    assert row1["touchpoint_due"] is False and row1["touchpoint_days"] == 0
    if row0["touchpoint_due"]:
        assert b1["counts"]["touchpoint_due"] == b0["counts"]["touchpoint_due"] - 1
    assert b1["counts"]["touchpoint_due"] == sum(1 for x in b1["rows"] if x["touchpoint_due"])
