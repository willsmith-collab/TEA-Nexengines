"""Weekly check-in profile-area gate (10 areas incl. check-in questions, note >=5 chars) + Resident Dashboard weekly_checkin/money card texts. Uses Z-Andrew only."""
import os
import re

import pytest
import requests
from pymongo import MongoClient

BASE_URL = os.environ.get("REACT_APP_BACKEND_URL").rstrip("/")
API = f"{BASE_URL}/api"
ANDREW = "deca1816-c1e9-46b7-8105-fec506831842"
WILL = "a142a15d-3913-4c9c-820c-ed389613c8d9"
KEYS = ["questions", "pillars", "review", "schedule", "paychecks", "rent", "incidents", "memos", "room", "intake"]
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


def _card(s, key, rid):
    d = s.get(f"{API}/re/resident-dashboard", timeout=60)
    assert d.status_code == 200, d.text
    c = next(c for c in d.json()["cards"] if c["key"] == key)
    return next((p["text"] for p in c["need"] + c["done"] if p["id"] == rid), None)


# --- dashboard card texts ---
def test_dashboard_never_and_counted(s):
    assert _card(s, "weekly_checkin", ANDREW) == "Never checked in"
    assert re.fullmatch(r"Last counted 2026-10-20 \(\d+d ago\)", _card(s, "weekly_checkin", WILL))


def test_money_card_text(s):
    d = s.get(f"{API}/re/resident-dashboard", timeout=60).json()
    c = next(c for c in d["cards"] if c["key"] == "money")
    texts = [p["text"] for p in c["need"] + c["done"]]
    assert texts
    assert all(re.fullmatch(r"\d+ paycheck\(s\) owed from invoices · not logged", t) or t == "Every invoiced week has a paycheck" for t in texts), set(texts)


# --- areas / gate ---
def test_create_draft_and_dashboard_shows_draft(s):
    r = s.post(f"{API}/re/checkins", json={"resident_id": ANDREW, "checkin_date": "2026-10-14", "employment_status": "employed_full_time", "mood_rating": 4}, timeout=30)
    assert r.status_code == 201, r.text
    ST["ck1"] = r.json()["id"]
    assert _card(s, "weekly_checkin", ANDREW) == "Last check-in 2026-10-14 · saved as draft, not submitted · Never counted"


def test_areas_shape(s):
    r = s.get(f"{API}/re/checkins/{ST['ck1']}/areas", timeout=30)
    assert r.status_code == 200, r.text
    d = r.json()
    assert d["locked"] is False and isinstance(d["ready"], bool)
    assert [a["key"] for a in d["areas"]] == KEYS
    for a in d["areas"]:
        assert set(a) == {"key", "label", "ok", "text", "note"} and isinstance(a["ok"], bool) and a["note"] == ""
    q = d["areas"][0]
    assert q["label"] == "Check-in questions" and q["ok"] is False and q["text"] == "0/10 answered"
    ST["bad"] = [a for a in d["areas"] if not a["ok"]]
    assert ST["bad"], "expected at least one incomplete area for Z-Andrew (review never saved)"
    assert d["ready"] is False


# --- iteration_149 retests: null note not stored as 'None'; pillars text labeled per pillar ---
def test_null_note_not_stored(s):
    r = s.patch(f"{API}/re/checkins/{ST['ck1']}/area-notes", json={"notes": {"rent": None, "room": 12}}, timeout=30)
    assert r.status_code == 200, r.text
    rent = next(a for a in r.json()["areas"] if a["key"] == "rent")
    assert rent["note"] == "" and "None" not in rent["note"]
    assert "rent" not in (_db().re_checkins.find_one({"id": ST["ck1"]}).get("area_notes") or {})


def test_pillars_text_labeled(s):
    p = next(a for a in s.get(f"{API}/re/checkins/{ST['ck1']}/areas", timeout=30).json()["areas"] if a["key"] == "pillars")
    if not p["ok"]:
        parts = p["text"].split(" · ")
        labels = ("Verification", "Assignment", "Case Mgmt", "Life Skills")
        assert any(p["text"].startswith(l + ":") for l in labels), p["text"]
        print("pillars text:", p["text"])



def test_submit_blocked_lists_areas(s):
    r = s.patch(f"{API}/re/checkins/{ST['ck1']}/submit", timeout=30)
    assert r.status_code == 422
    det = r.json()["detail"]
    assert "Review every area" in det
    for a in ST["bad"]:
        assert a["label"] in det


def test_submit_lists_questions_when_unanswered(s):
    r = s.patch(f"{API}/re/checkins/{ST['ck1']}/submit", timeout=30)
    assert r.status_code == 422 and "Check-in questions" in r.json()["detail"]


# --- questions area: saving 10 answers turns it ok ---
ANS10 = [{"no": n, "option": "a"} for n in range(1, 11)]


def test_answers_make_questions_ok(s):
    r = s.post(f"{API}/re/checkins", json={"resident_id": ANDREW, "checkin_date": "2026-10-28", "employment_status": "seeking", "mood_rating": 3}, timeout=30)
    assert r.status_code == 201, r.text
    cid = r.json()["id"]
    q = s.get(f"{API}/re/checkins/{cid}/areas", timeout=30).json()["areas"][0]
    assert q["key"] == "questions" and q["ok"] is False
    assert s.patch(f"{API}/re/checkins/{cid}", json={"answers": ANS10[:9]}, timeout=30).status_code == 422
    r = s.patch(f"{API}/re/checkins/{cid}", json={"answers": ANS10}, timeout=30)
    assert r.status_code == 200, r.text
    q = s.get(f"{API}/re/checkins/{cid}/areas", timeout=30).json()["areas"][0]
    assert q["ok"] is True and q["text"] == "10/10 answered"
    sub = s.patch(f"{API}/re/checkins/{cid}/submit", timeout=30)
    assert sub.status_code == 422 and "Check-in questions" not in sub.json()["detail"]
    _db().re_checkins.delete_one({"id": cid})


def test_questions_note_covers(s):
    r = s.post(f"{API}/re/checkins", json={"resident_id": ANDREW, "checkin_date": "2026-11-05", "employment_status": "seeking", "mood_rating": 3}, timeout=30)
    assert r.status_code == 201, r.text
    cid = r.json()["id"]
    bad = [a["key"] for a in s.get(f"{API}/re/checkins/{cid}/areas", timeout=30).json()["areas"] if not a["ok"]]
    assert "questions" in bad
    s.patch(f"{API}/re/checkins/{cid}/area-notes", json={"notes": {k: "TEST_ why not" for k in bad if k != "questions"}}, timeout=30)
    r = s.patch(f"{API}/re/checkins/{cid}/submit", timeout=30)
    assert r.status_code == 422 and r.json()["detail"].endswith("Check-in questions"), r.json()
    d = s.patch(f"{API}/re/checkins/{cid}/area-notes", json={"notes": {"questions": "Resident declined"}}, timeout=30).json()
    assert d["ready"] is True
    _db().re_checkins.delete_one({"id": cid})


def test_short_note_not_enough(s):
    k = ST["bad"][0]["key"]
    r = s.patch(f"{API}/re/checkins/{ST['ck1']}/area-notes", json={"notes": {k: "abcd", "bogus": "ignored text"}}, timeout=30)
    assert r.status_code == 200, r.text
    d = r.json()
    assert d["ready"] is False
    assert next(a for a in d["areas"] if a["key"] == k)["note"] == "abcd"
    rec = _db().re_checkins.find_one({"id": ST["ck1"]})
    assert "bogus" not in rec["area_notes"]
    assert s.patch(f"{API}/re/checkins/{ST['ck1']}/submit", timeout=30).status_code == 422


def test_partial_notes_still_blocked(s):
    if len(ST["bad"]) < 2:
        pytest.skip("only one bad area")
    notes = {a["key"]: "TEST_ reason ok" for a in ST["bad"][:-1]}
    d = s.patch(f"{API}/re/checkins/{ST['ck1']}/area-notes", json={"notes": notes}, timeout=30).json()
    assert d["ready"] is False
    r = s.patch(f"{API}/re/checkins/{ST['ck1']}/submit", timeout=30)
    assert r.status_code == 422 and ST["bad"][-1]["label"] in r.json()["detail"]
    assert ST["bad"][0]["label"] not in r.json()["detail"].split(":", 1)[1]


def test_all_notes_ready_and_submit(s):
    notes = {a["key"]: "TEST_ reason ok" for a in ST["bad"]}
    d = s.patch(f"{API}/re/checkins/{ST['ck1']}/area-notes", json={"notes": notes}, timeout=30).json()
    assert d["ready"] is True
    r = s.patch(f"{API}/re/checkins/{ST['ck1']}/submit", timeout=30)
    assert r.status_code == 200, r.text
    rec = r.json()
    assert rec["status"] == "submitted" and rec["counted"] is True
    assert [a["key"] for a in rec["area_review"]] == KEYS
    assert all(a["note"] == "TEST_ reason ok" for a in rec["area_review"] if not a["ok"])


def test_locked_after_submit(s):
    d = s.get(f"{API}/re/checkins/{ST['ck1']}/areas", timeout=30).json()
    assert d["locked"] is True and [a["key"] for a in d["areas"]] == KEYS
    r = s.patch(f"{API}/re/checkins/{ST['ck1']}/area-notes", json={"notes": {"review": "late note here"}}, timeout=30)
    assert r.status_code == 409
    assert s.patch(f"{API}/re/checkins/{ST['ck1']}/submit", timeout=30).status_code == 409


def test_dashboard_counted_then_not_counted(s):
    assert re.fullmatch(r"Last counted 2026-10-14 \(\d+d ago\)", _card(s, "weekly_checkin", ANDREW))
    r = s.post(f"{API}/re/checkins", json={"resident_id": ANDREW, "checkin_date": "2026-10-18", "employment_status": "seeking", "mood_rating": 3}, timeout=30)
    assert r.status_code == 201, r.text
    cid = r.json()["id"]
    bad = [a["key"] for a in s.get(f"{API}/re/checkins/{cid}/areas", timeout=30).json()["areas"] if not a["ok"]]
    s.patch(f"{API}/re/checkins/{cid}/area-notes", json={"notes": {k: "TEST_ reason two" for k in bad}}, timeout=30)
    r = s.patch(f"{API}/re/checkins/{cid}/submit", timeout=30)
    assert r.status_code == 200, r.text
    assert r.json()["counted"] is False
    t = _card(s, "weekly_checkin", ANDREW)
    assert t.startswith("Last check-in 2026-10-18 · submitted, not counted (Only 4 days from the counted check-in on 2026-10-14"), t
    assert re.search(r"· Last counted 2026-10-14 \(\d+d ago\)$", t), t


def test_areas_404_and_auth(s):
    assert s.get(f"{API}/re/checkins/nope/areas", timeout=30).status_code == 404
    assert requests.get(f"{API}/re/checkins/{ST['ck1']}/areas", timeout=30).status_code in (401, 403)


# --- regression: paychecks owed after owed_rows refactor ---
def test_paychecks_owed_loads(s):
    r = s.get(f"{API}/fin/paychecks-owed", timeout=60)
    assert r.status_code == 200, r.text
    d = r.json()
    assert {"owed", "count", "total"} <= set(d) and d["count"] == len(d["owed"])
