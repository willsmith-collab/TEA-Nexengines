"""Homework AI review (hw_ai.py): tones, auto-review on submit, GET pending->ready, redraft, Life Pass re-trigger."""
import os
import time
from datetime import datetime, timedelta, timezone

import pytest
import requests

BASE_URL = os.environ.get("REACT_APP_BACKEND_URL").rstrip("/")
API = f"{BASE_URL}/api"
EMAIL, PW = "qa.sa@theexchangealliance.org", "QaSuper2026!x"
EXISTING_AID = "e36f8886-b7a5-40bd-895f-23203c7be7e4"
TONE_KEYS = ["pastoral", "mentor", "tough_love", "brotherly", "congratulatory"]
DEFAULTS = {"PILLAR_3_SPIRIT": "pastoral", "PILLAR_2_VOCATION": "mentor", "PILLAR_4_DAILY": "tough_love", "PILLAR_1_INNER": "brotherly"}
REASON = ("I picked this because when I get angry I usually shut down and go quiet, and that has cost me jobs and family before. "
          "This week I want to practice naming the feeling out loud to my house brother before it builds up.")
ctx: dict = {}


@pytest.fixture(scope="module")
def admin():
    r = requests.post(f"{API}/auth/login", json={"email": EMAIL, "password": PW}, timeout=30)
    assert r.status_code == 200, r.text
    s = requests.Session()
    s.headers.update({"Authorization": f"Bearer {r.json()['token']}"})
    return s


@pytest.fixture(scope="module")
def resident(admin):
    intake = (datetime.now(timezone.utc).date() - timedelta(days=22)).isoformat()
    r = admin.post(f"{API}/re/residents", json={"first_name": "TEST_HwAi", "last_name": "QA", "intake_date": intake, "current_phase": "I"}, timeout=30)
    assert r.status_code in (200, 201), r.text
    res = r.json().get("resident") or r.json()
    yield res
    # no DELETE /re/residents endpoint (405) -> purge TEST data directly from Mongo
    from pymongo import MongoClient  # noqa: PLC0415
    env = dict(line.strip().split("=", 1) for line in open("/app/backend/.env") if "=" in line)
    db = MongoClient(env["MONGO_URL"].strip('"'))[env["DB_NAME"].strip('"')]
    for c in db.list_collection_names():
        db[c].delete_many({"resident_id": res["id"]})
    db.re_residents.delete_one({"id": res["id"]})


def poll_ready(admin, aid, timeout=90):
    seen = []
    end = time.time() + timeout
    while time.time() < end:
        rv = admin.get(f"{API}/re/pillar-assignments/{aid}/ai-review", timeout=30).json()["ai_review"] or {}
        seen.append(rv.get("status"))
        if rv.get("status") in ("ready", "failed"):
            return rv, seen
        time.sleep(3)
    return rv, seen


# tones endpoint
def test_tones(admin):
    r = admin.get(f"{API}/re/ai-review/tones", timeout=30)
    assert r.status_code == 200
    d = r.json()
    assert [t["key"] for t in d["tones"]] == TONE_KEYS
    assert all(t["label"] and t["description"] for t in d["tones"])
    assert d["default_by_pillar"] == DEFAULTS


def test_tones_requires_auth():
    assert requests.get(f"{API}/re/ai-review/tones", timeout=30).status_code in (401, 403)


def test_get_unknown_404(admin):
    assert admin.get(f"{API}/re/pillar-assignments/nope-xyz/ai-review", timeout=30).status_code == 404


def test_existing_ready_review(admin):
    r = admin.get(f"{API}/re/pillar-assignments/{EXISTING_AID}/ai-review", timeout=30)
    assert r.status_code == 200
    rv = r.json()["ai_review"]
    print("existing status", rv.get("status"), rv.get("tone"))
    assert rv["status"] in ("ready", "pending")


# full submit flow on TEST resident (Inner Strength -> brotherly default)
def test_submit_triggers_review(admin, resident):
    rid = resident["id"]
    r = admin.post(f"{API}/re/residents/{rid}/pillar-assignments", json={"pillar_id": "PILLAR_1_INNER"}, timeout=120)
    assert r.status_code == 201, r.text
    a, hw = r.json()["assignment"], r.json()["homework_task"]
    ctx.update(rid=rid, aid=a["id"], hid=hw["id"])
    # before submit: GET returns null review, POST redraft 404
    g = admin.get(f"{API}/re/pillar-assignments/{a['id']}/ai-review", timeout=30)
    assert g.status_code == 200 and g.json()["ai_review"] is None
    assert admin.post(f"{API}/re/pillar-assignments/{a['id']}/ai-review", json={"tone": "mentor"}, timeout=30).status_code == 404
    opt = a["node_snapshot"]["options"][0]["id"]
    s = admin.post(f"{API}/re/residents/{rid}/pillar-assignments/{a['id']}/submit", json={"option_id": opt, "reason": REASON}, timeout=30)
    assert s.status_code == 200, s.text
    assert s.json()["status"] == "resident_submitted"
    first = admin.get(f"{API}/re/pillar-assignments/{a['id']}/ai-review", timeout=30).json()["ai_review"]
    print("immediately after submit:", first)
    assert first and first.get("status") == "pending"
    rv, seen = poll_ready(admin, a["id"])
    print("statuses seen:", seen)
    assert rv["status"] == "ready", rv
    assert rv["tone"] == "brotherly"
    assert rv["relevance"]["verdict"] in ("on_topic", "partly_on_topic", "low_relevance")
    assert isinstance(rv["relevance"]["score"], (int, float))
    assert rv["integrity"]["verdict"] in ("authentic", "needs_verification")
    assert isinstance(rv["integrity"].get("verify_questions", []), list)
    assert rv["summary"]
    d = rv["draft"]
    print("word_count", d["word_count"], "len", len(d["text"]))
    assert d["tone"] == "brotherly" and d["tone_label"] == "Brotherly Advice"
    assert d["word_count"] == len(d["text"].split()) and d["word_count"] >= 150
    assert len(d["text"]) >= 250
    assert len(rv["draft_history"]) == 1
    ctx["first_text"] = d["text"]


def test_redraft_bad_tone(admin):
    r = admin.post(f"{API}/re/pillar-assignments/{ctx['aid']}/ai-review", json={"tone": "sarcastic"}, timeout=30)
    assert r.status_code == 422


def test_redraft_sync(admin):
    r = admin.post(f"{API}/re/pillar-assignments/{ctx['aid']}/ai-review", json={"tone": "congratulatory"}, timeout=120)
    assert r.status_code == 200, r.text
    rv = r.json()["ai_review"]
    assert rv["status"] == "ready" and rv["tone"] == "congratulatory"
    assert rv["draft"]["tone_label"] == "Congratulatory"
    assert rv["draft"]["text"] != ctx["first_text"]
    assert len(rv["draft_history"]) == 2
    assert rv.get("requested_by", {}).get("id")
    g = admin.get(f"{API}/re/pillar-assignments/{ctx['aid']}/ai-review", timeout=30).json()["ai_review"]
    assert g["tone"] == "congratulatory" and len(g["draft_history"]) == 2


def test_lifepass_homework_submit_retriggers(admin):
    t = admin.post(f"{API}/re/residents/{ctx['rid']}/portal-token", timeout=30)
    assert t.status_code == 201, t.text
    token = t.json().get("token")
    if isinstance(token, dict):
        token = token.get("token")
    ctx["token"] = token
    hr = requests.get(f"{API}/lp/portal/resident/homework", params={"token": token}, timeout=30)
    assert hr.status_code == 200 and "tasks" in hr.json(), f"{hr.status_code} {hr.text[:300]}"
    hw = hr.json()
    st = next((h["status"] for h in hw["tasks"] if h["id"] == ctx["hid"]), None)
    print("linked homework status after pillar submit:", st)
    r = requests.post(f"{API}/lp/portal/resident/homework/{ctx['hid']}/submit", params={"token": token},
                      json={"reflection_notes": "I talked to my house brother twice this week when I felt frustrated, it helped."}, timeout=30)
    print("homework submit:", r.status_code, r.text[:200])
    assert r.status_code == 200, f"Life Pass reflection submit blocked after pillar submit (hw status={st}): {r.status_code} {r.text}"
    g = admin.get(f"{API}/re/pillar-assignments/{ctx['aid']}/ai-review", timeout=30).json()["ai_review"]
    assert g["status"] == "pending"
    rv, _ = poll_ready(admin, ctx["aid"])
    assert rv["status"] == "ready"
    assert rv["tone"] == "congratulatory"  # keeps last chosen tone
