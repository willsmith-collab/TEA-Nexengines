"""iteration_150: Weekly check-in 'Fix here' – GET /api/re/checkins/areas-preview + start (POST) / 409 duplicate week. Z- residents only."""
import os
from datetime import datetime
from zoneinfo import ZoneInfo

import pytest
import requests
from pymongo import MongoClient

BASE_URL = os.environ.get("REACT_APP_BACKEND_URL").rstrip("/")
API = f"{BASE_URL}/api"
ANDREW = "deca1816-c1e9-46b7-8105-fec506831842"
TIM = "74490b99-3db6-46ea-b815-2989fe133349"
KEYS = ["questions", "pillars", "review", "schedule", "paychecks", "rent", "incidents", "memos", "room", "intake"]
TODAY = datetime.now(ZoneInfo("America/New_York")).date().isoformat()
ST = {}


def _db():
    env = dict(line.strip().split("=", 1) for line in open("/app/backend/.env") if "=" in line and not line.startswith("#"))
    return MongoClient(env["MONGO_URL"].strip('"'))[env["DB_NAME"].strip('"')]


def _cleanup(db):
    ck = [c["id"] for c in db.re_checkins.find({"resident_id": ANDREW}, {"id": 1})]
    po = [p["id"] for p in db.fin_session_payouts.find({"$or": [{"checkin_id": {"$in": ck}}, {"resident_ids": ANDREW, "source": "weekly_checkin"}]}, {"id": 1})]
    db.fin_transactions.delete_many({"reference_id": {"$in": po}})
    db.fin_session_payouts.delete_many({"id": {"$in": po}})
    db.re_checkin_answers.delete_many({"checkin_id": {"$in": ck}})
    db.re_checkins.delete_many({"resident_id": ANDREW})


@pytest.fixture(scope="module")
def s():
    db = _db()
    _cleanup(db)
    r = requests.post(f"{API}/auth/login", json={"email": "qa.sa@theexchangealliance.org", "password": "QaSuper2026!x"}, timeout=30)
    assert r.status_code == 200, r.text
    ss = requests.Session()
    ss.headers.update({"Authorization": f"Bearer {r.json()['token']}"})
    yield ss
    _cleanup(db)


# --- areas-preview shape ---
def test_preview_no_checkin(s):
    r = s.get(f"{API}/re/checkins/areas-preview", params={"resident_id": ANDREW}, timeout=60)
    assert r.status_code == 200, r.text
    d = r.json()
    assert [a["key"] for a in d["areas"]] == KEYS
    assert all({"key", "label", "ok", "text", "note"} <= set(a) for a in d["areas"])
    q = d["areas"][0]
    assert q["ok"] is False and q["text"] == "0/10 answered"
    assert d["latest"] is None and d["draft_id"] is None


def test_preview_with_latest_submitted(s):
    r = s.get(f"{API}/re/checkins/areas-preview", params={"resident_id": TIM}, timeout=60)
    assert r.status_code == 200, r.text
    d = r.json()
    assert d["draft_id"] is None
    assert d["latest"] and d["latest"]["status"] == "submitted" and "_id" not in d["latest"]


def test_preview_unauth_and_bad_resident(s):
    assert requests.get(f"{API}/re/checkins/areas-preview", params={"resident_id": ANDREW}, timeout=30).status_code in (401, 403)
    assert s.get(f"{API}/re/checkins/areas-preview", params={"resident_id": "nope"}, timeout=30).status_code == 404
    assert s.get(f"{API}/re/checkins/areas-preview", timeout=30).status_code == 422


# --- start draft then preview returns draft_id ---
def test_start_draft_and_preview_draft_id(s):
    r = s.post(f"{API}/re/checkins", json={"resident_id": ANDREW, "checkin_date": TODAY}, timeout=30)
    assert r.status_code == 201, r.text
    ST["cid"] = r.json()["id"]
    assert r.json()["status"] == "draft" and r.json()["checkin_date"] == TODAY
    d = s.get(f"{API}/re/checkins/areas-preview", params={"resident_id": ANDREW}, timeout=60).json()
    assert d["draft_id"] == ST["cid"]
    assert d["latest"]["id"] == ST["cid"] and d["latest"]["status"] == "draft"


def test_duplicate_week_409(s):
    r = s.post(f"{API}/re/checkins", json={"resident_id": ANDREW, "checkin_date": TODAY}, timeout=30)
    assert r.status_code == 409 and "already has a check-in" in r.json()["detail"]
    r = s.post(f"{API}/re/checkins", json={"resident_id": TIM, "checkin_date": TODAY}, timeout=30)
    assert r.status_code == 409, r.text


def test_employment_mood_patch(s):
    r = s.patch(f"{API}/re/checkins/{ST['cid']}", json={"employment_status": "employed_full_time"}, timeout=30)
    assert r.status_code == 200 and r.json()["employment_status"] == "employed_full_time"
    r = s.patch(f"{API}/re/checkins/{ST['cid']}", json={"mood_rating": 4}, timeout=30)
    assert r.status_code == 200 and r.json()["mood_rating"] == 4
    g = s.get(f"{API}/re/checkins/{ST['cid']}", timeout=30).json()
    assert g["employment_status"] == "employed_full_time" and g["mood_rating"] == 4
