# Roadmap Homework "Send answer" (5-char rule, AI advisory only) — David Esse day30
import os, sys, time, asyncio, threading
import pytest, requests
from dotenv import load_dotenv

load_dotenv("/app/frontend/.env"); load_dotenv("/app/backend/.env")
BASE_URL = os.environ.get("REACT_APP_BACKEND_URL").rstrip("/")
RID = "3233e3d5-be3c-45b8-80a0-9d55d7295dc0"
Q = 0  # question index used for tests


def _db_answer(idx):
    from pymongo import MongoClient
    sys.path.insert(0, "/app/backend")
    from resident_engine.common import C
    d = MongoClient(os.environ["MONGO_URL"])[os.environ["DB_NAME"]][C["residents"]].find_one({"id": RID}, {"_id": 0, "roadmap": 1})
    s = [x for x in d["roadmap"]["stabilization"] if x["stage"] == "day30"][0]
    return s["questions"][idx].get("answer")


@pytest.fixture(scope="module")
def token():
    r = requests.post(f"{BASE_URL}/api/auth/sign-in", json={"identifier": "qa.sa@theexchangealliance.org", "pin": "246810"})
    if r.status_code != 200:
        pytest.skip("SA sign-in failed")
    t = r.json().get("token") or r.json().get("access_token")
    p = requests.post(f"{BASE_URL}/api/re/residents/{RID}/portal-token", headers={"Authorization": f"Bearer {t}"})
    assert p.status_code in (200, 201), p.text
    return p.json()["token"]


def post(token, idx, text):
    return requests.post(f"{BASE_URL}/api/lp/portal/resident/roadmap-tasks/day30/answer", params={"token": token}, json={"index": idx, "text": text})


def test_tasks_min_chars(token):
    r = requests.get(f"{BASE_URL}/api/lp/portal/resident/roadmap-tasks", params={"token": token})
    assert r.status_code == 200
    t = [x for x in r.json()["tasks"] if x["stage"] == "day30"][0]
    assert all(q["min_chars"] == 5 for q in t["questions"]) and t["of"] == 7


@pytest.mark.parametrize("text,missing", [("ok", 3), ("abcd", 1), ("   ", 5), ("\n\n  \t", 5), (" a  b ", 2)])
def test_short_rejected(token, text, missing):
    r = post(token, Q, text)
    assert r.status_code == 422
    exp = f"Add {missing} more character{'s' if missing != 1 else ''} to send this answer"
    assert r.json()["detail"] == exp
    assert "little more" not in r.text


def test_no_token():
    r = requests.post(f"{BASE_URL}/api/lp/portal/resident/roadmap-tasks/day30/answer", json={"index": 0, "text": "hello"})
    assert r.status_code == 401


def test_bad_index(token):
    assert post(token, 99, "hello world").status_code == 404
    assert post(token, -1, "hello world").status_code == 404


def test_bad_stage(token):
    r = requests.post(f"{BASE_URL}/api/lp/portal/resident/roadmap-tasks/day99/answer", params={"token": token}, json={"index": 0, "text": "hello"})
    assert r.status_code == 404


@pytest.mark.parametrize("text,stored", [("3 jobs", "3 jobs"), ("12345", "12345"), ("  3   jobs  ", "3   jobs"), ("🙂🙂🙂🙂🙂", "🙂🙂🙂🙂🙂"),
                                         ("I went to " + "work and church every day. " * 80, None)], ids=["3jobs", "digits", "spaces", "emoji", "long"])
def test_accept_and_persist(token, text, stored):
    r = post(token, Q, text)
    assert r.status_code == 200, r.text
    d = r.json()
    assert d["accepted"] is True and d["feedback"] == "" and d["completed"] is False
    a = _db_answer(Q)
    assert a["value"] == (stored if stored is not None else text.strip())
    assert a["status"] == "submitted" and a["needs_review"] is True and a["accepted"] is True
    assert a["ai"]["advisory"] is True
    q = [x for x in d["tasks"] if x["stage"] == "day30"][0]["questions"][Q]
    assert q["accepted"] is True and q["feedback"] == ""


def test_ai_note_filled_later(token):
    r = post(token, Q, "it was fine")
    assert r.status_code == 200
    for _ in range(30):
        a = _db_answer(Q)
        if a["ai"].get("verdict") != "pending":
            break
        time.sleep(2)
    print("AI:", a["ai"])
    assert a["ai"]["verdict"] in ("accepted", "needs_more") and a["ai"]["advisory"] is True
    # resident-facing task never exposes feedback
    t = requests.get(f"{BASE_URL}/api/lp/portal/resident/roadmap-tasks", params={"token": token}).json()["tasks"]
    q = [x for x in t if x["stage"] == "day30"][0]["questions"][Q]
    assert q["feedback"] == "" and "ai" not in q


def test_double_submit_one_attempt(token):
    base = _db_answer(Q)["attempts"]
    txt = f"double tap {time.time()}"
    out = []
    ths = [threading.Thread(target=lambda: out.append(post(token, Q, txt).status_code)) for _ in range(2)]
    [t.start() for t in ths]; [t.join() for t in ths]
    assert out == [200, 200]
    a1 = _db_answer(Q)["attempts"]
    print("concurrent attempts delta", a1 - base)
    # sequential double tap
    r = post(token, Q, txt)
    assert r.status_code == 200
    assert _db_answer(Q)["attempts"] == a1
    assert a1 - base == 1
