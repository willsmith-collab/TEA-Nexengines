# GED Pathway (Life Pass + staff) regression tests
import os
import pytest
import requests

BASE = os.environ.get("REACT_APP_BACKEND_URL").rstrip("/")
AMY = "fe967af7-786c-4841-a74e-0e26fe042fcf"
TR = "ab858666-bdfe-4aba-bad9-601994d201ba"  # James Shaw; GED progress wiped + disabled at teardown


@pytest.fixture(scope="module")
def staff():
    s = requests.Session()
    r = s.post(f"{BASE}/api/auth/sign-in", json={"identifier": "qa.sa@theexchangealliance.org", "pin": "246810"})
    assert r.status_code == 200, r.text
    tok = r.json().get("token") or r.json().get("access_token")
    if tok:
        s.headers["Authorization"] = f"Bearer {tok}"
    return s


def ptoken(staff, rid):
    r = staff.post(f"{BASE}/api/re/residents/{rid}/portal-session")
    assert r.status_code in (200, 201), r.text
    return r.json()["token"]


@pytest.fixture(scope="module")
def tr(staff):
    staff.put(f"{BASE}/api/re/residents/{TR}/ged/enabled", json={"done": False})
    t = ptoken(staff, TR)
    yield t
    staff.put(f"{BASE}/api/re/residents/{TR}/ged/enabled", json={"done": False})
    from pymongo import MongoClient
    from dotenv import dotenv_values
    env = dotenv_values("/app/backend/.env")
    db = MongoClient(env["MONGO_URL"])[env["DB_NAME"]]
    db.ged_progress.delete_one({"resident_id": TR})
    db.re_residents.update_one({"id": TR}, {"$unset": {"ged_enabled": "", "ged_enabled_at": "", "ged_enabled_by": ""}})


# Toggle
def test_disabled_returns_enabled_false(tr):
    r = requests.get(f"{BASE}/api/lp/portal/resident/ged", params={"token": tr})
    assert r.status_code == 200 and r.json() == {"enabled": False}
    r = requests.post(f"{BASE}/api/lp/portal/resident/ged/launchpad/how_test", params={"token": tr})
    assert r.status_code == 404


def test_cards_off(staff, tr):
    r = staff.get(f"{BASE}/api/re/residents/{TR}/cards")
    assert r.status_code == 200 and r.json()["ged"]["stat"] == "Off"


def test_enable(staff, tr):
    r = staff.put(f"{BASE}/api/re/residents/{TR}/ged/enabled", json={"done": True})
    assert r.status_code == 200 and r.json()["enabled"] is True
    r = requests.get(f"{BASE}/api/lp/portal/resident/ged", params={"token": tr})
    d = r.json()
    assert d["enabled"] is True and len(d["steps"]) == 5 and set(d["lessons"]) == {"math", "rla", "science", "social"}
    assert all(len(v) == 3 for v in d["lessons"].values())


def test_no_token():
    assert requests.get(f"{BASE}/api/lp/portal/resident/ged").status_code == 401


# Launchpad
def test_launchpad(staff, tr):
    for p in ("how_test", "calculator", "charts"):
        r = requests.post(f"{BASE}/api/lp/portal/resident/ged/launchpad/{p}", params={"token": tr})
        assert r.status_code == 200 and r.json()["launchpad"][p]
    assert r.json()["launchpad_done"] is True and r.json()["steps"][0]["done"] is True
    assert requests.post(f"{BASE}/api/lp/portal/resident/ged/launchpad/bogus", params={"token": tr}).status_code == 404


# Scores
def test_scores_validation(tr):
    for sc in (99, 201):
        r = requests.post(f"{BASE}/api/lp/portal/resident/ged/scores", params={"token": tr}, json={"subject": "math", "score": sc})
        assert r.status_code == 422
    r = requests.post(f"{BASE}/api/lp/portal/resident/ged/scores", params={"token": tr}, json={"subject": "art", "score": 150})
    assert r.status_code == 422


def test_scores_order_band_focus(tr):
    u = f"{BASE}/api/lp/portal/resident/ged/scores"
    for subj, sc in (("math", 130), ("rla", 150), ("science", 140)):
        r = requests.post(u, params={"token": tr}, json={"subject": subj, "score": sc, "taken_on": "2026-01-05"})
        assert r.status_code == 200, r.text
    d = r.json()
    keys = [s["key"] for s in d["subjects"]]
    assert keys[:3] == ["rla", "science", "math"] and keys[3] == "social"
    bands = {s["key"]: s["band"] for s in d["subjects"]}
    assert bands == {"rla": "green", "science": "yellow", "math": "red", "social": None}
    assert d["focus"] == "science"  # highest under 145
    assert d["ready_eligible"] is True


def test_band_edges():
    import sys
    sys.path.insert(0, "/app/backend")
    from resident_engine.ged import band
    assert [band(x) for x in (100, 133, 134, 144, 145, 200)] == ["red", "red", "yellow", "yellow", "green", "green"]


# Lessons
def test_lesson_get_and_segments(tr):
    r = requests.get(f"{BASE}/api/lp/portal/resident/ged/lessons/math-1", params={"token": tr}, timeout=150)
    assert r.status_code == 200, r.text
    d = r.json()
    assert d["learn"]["headline"] and len(d["try"]) >= 2 and len(d["prove"]) >= 3
    assert all("answer" not in q for q in d["prove"])
    u = f"{BASE}/api/lp/portal/resident/ged/lessons/math-1/segment"
    assert requests.post(u, params={"token": tr}, json={"segment": "bogus"}).status_code == 422
    assert requests.post(u, params={"token": tr}, json={"segment": "learn"}).status_code == 200
    assert requests.post(u, params={"token": tr}, json={"segment": "try", "answers": [True, False, True]}).status_code == 200
    r = requests.post(u, params={"token": tr}, json={"segment": "prove", "answers": [0] * len(d["prove"])})
    o = r.json()
    assert r.status_code == 200 and o["of"] == len(d["prove"]) and isinstance(o["score"], int)
    m1 = [x for x in o["summary"]["lessons"]["math"] if x["id"] == "math-1"][0]
    assert m1["done"] is True and m1["prove_score"] == f"{o['score']}/{o['of']}"
    g = requests.get(f"{BASE}/api/lp/portal/resident/ged/lessons/math-1", params={"token": tr}).json()
    assert g["progress"] == {"learn": True, "try": True, "prove": True}


def test_lesson_bad_ids(tr):
    for lid in ("math-9", "art-1"):
        assert requests.get(f"{BASE}/api/lp/portal/resident/ged/lessons/{lid}", params={"token": tr}).status_code == 404


def test_lesson_bad_id_no_dash(tr):
    r = requests.get(f"{BASE}/api/lp/portal/resident/ged/lessons/math", params={"token": tr})
    assert r.status_code == 404, f"got {r.status_code}"


def test_audio(tr):
    r = requests.get(f"{BASE}/api/lp/portal/resident/ged/audio/welcome", params={"token": tr}, timeout=90)
    assert r.status_code == 200 and r.headers["content-type"].startswith("audio/mpeg") and len(r.content) > 1000
    assert requests.get(f"{BASE}/api/lp/portal/resident/ged/audio/nope", params={"token": tr}).status_code == 404


# Staff
def test_staff_overview_scores_milestones_ready(staff, tr):
    r = staff.get(f"{BASE}/api/re/residents/{TR}/ged")
    assert r.status_code == 200 and r.json()["enabled"] is True
    r = staff.post(f"{BASE}/api/re/residents/{TR}/ged/scores", json={"subject": "social", "score": 160, "taken_on": "2026-01-06"})
    assert r.status_code == 200 and r.json()["subjects"][0]["key"] == "social"
    assert any(s["entered_by"]["kind"] == "staff" for s in r.json()["scores"])
    r = staff.put(f"{BASE}/api/re/residents/{TR}/ged/milestones/3", json={"done": True})
    assert r.status_code == 200 and r.json()["steps"][2]["done"] is True and r.json()["steps"][2]["marked"]
    r = staff.put(f"{BASE}/api/re/residents/{TR}/ged/milestones/3", json={"done": False})
    assert r.json()["steps"][2]["marked"] is None
    assert staff.put(f"{BASE}/api/re/residents/{TR}/ged/milestones/9", json={"done": True}).status_code == 404
    r = staff.put(f"{BASE}/api/re/residents/{TR}/ged/ready", json={"done": True})
    assert r.status_code == 200 and r.json()["ready"] and r.json()["steps"][4]["done"]
    c = staff.get(f"{BASE}/api/re/residents/{TR}/cards").json()["ged"]
    assert c["stat"] == "Exam ready"
    staff.put(f"{BASE}/api/re/residents/{TR}/ged/ready", json={"done": False})


def test_ready_requires_145_server_side(staff, tr):
    """Spec: ready flag requires 145+. Uses a fresh-progress check by disabling scores is not possible; check Amy-free resident w/o scores."""
    from pymongo import MongoClient
    from dotenv import dotenv_values
    env = dotenv_values("/app/backend/.env")
    db = MongoClient(env["MONGO_URL"])[env["DB_NAME"]]
    db.ged_progress.update_one({"resident_id": TR}, {"$set": {"scores": []}})
    r = staff.put(f"{BASE}/api/re/residents/{TR}/ged/ready", json={"done": True})
    staff.put(f"{BASE}/api/re/residents/{TR}/ged/ready", json={"done": False})
    assert r.status_code in (400, 409, 422), f"ready accepted without 145+ score: {r.status_code}"


def test_cards_has_ged_amy(staff):
    r = staff.get(f"{BASE}/api/re/residents/{AMY}/cards")
    assert r.status_code == 200 and "ged" in r.json() and r.json()["ged"]["stat"] != "Off"
