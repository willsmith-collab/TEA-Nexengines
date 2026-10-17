# Homework lessons: lock gate, lesson fetch (no answers leaked), audio, answer/score, pass/fail, staff results + redo
import os
import pytest
import requests
from pymongo import MongoClient

BASE_URL = os.environ.get("REACT_APP_BACKEND_URL").rstrip("/")
RID = "11c36e04-c603-4f0b-81af-df5f81f1f002"
AID = "1dbe0c92-bf62-4b21-b06b-447ff0784093"
NODE = "NODE_9e2e772243684b34a5eee621a80ea8c0"


def _db():
    return MongoClient("mongodb://localhost:27017")["test_database"]


@pytest.fixture(scope="module")
def answers():
    return [p["check"]["answer"] for p in _db()["pillar_lessons"].find_one({"node_id": NODE})["parts"]]


@pytest.fixture(scope="module")
def tok():
    r = requests.post(f"{BASE_URL}/api/lp/auth/login-pin", json={"identifier": "8435550199", "pin": "482913"})
    assert r.status_code == 200, r.text
    return r.json()["token"]


@pytest.fixture(scope="module")
def staff():
    r = requests.post(f"{BASE_URL}/api/auth/login", json={"email": "qa.sa@theexchangealliance.org", "password": "QaSuper2026!x"})
    if r.status_code != 200:
        pytest.skip("staff login failed")
    return {"Authorization": f"Bearer {r.json()['token']}"}


def redo(staff):
    r = requests.post(f"{BASE_URL}/api/re/residents/{RID}/pillar-assignments/{AID}/lesson-redo", headers=staff)
    assert r.status_code == 200, r.text
    return r


def portal_a(tok):
    r = requests.get(f"{BASE_URL}/api/re/portal", params={"token": tok})
    assert r.status_code == 200, r.text
    return next(a for a in r.json()["assignments"] if a["id"] == AID)


def ans(tok, part, val):
    return requests.post(f"{BASE_URL}/api/re/portal/lessons/{AID}/answer", params={"token": tok}, json={"part": part, "answer": val})


def submit(tok):
    return requests.post(f"{BASE_URL}/api/re/residents/{RID}/pillar-assignments/{AID}/submit", params={"token": tok},
                         json={"option_id": "nonexistent_opt", "reason": "TEST_ reason long enough to pass the minimum length check here"})


class TestLessons:
    def test_reset_start(self, staff):
        redo(staff)

    def test_portal_locked_hides_question(self, tok):
        a = portal_a(tok)
        assert a["locked"] is True
        assert set(a["node_snapshot"].keys()) == {"id", "pillar_id", "program_week"}
        assert "question_text" not in a["node_snapshot"] and "options" not in a["node_snapshot"]
        assert a["lesson"]["answers"] == [None] * 5 and a["lesson"]["done"] is False

    def test_sts_assignments_hidden(self, tok):
        r = requests.get(f"{BASE_URL}/api/lp/portal/resident/sts-assignments", params={"token": tok})
        assert r.status_code == 200
        a = next(x for x in r.json()["rows"] if x["id"] == AID)
        assert a["locked"] is True and "question_text" not in a["node_snapshot"]
        assert "educational_prompt" not in a["node_snapshot"]

    def test_submit_locked_403(self, tok):
        r = submit(tok)
        assert r.status_code == 403, r.text

    def test_get_lesson_no_answers(self, tok):
        r = requests.get(f"{BASE_URL}/api/re/portal/lessons/{AID}", params={"token": tok})
        assert r.status_code == 200
        d = r.json()
        assert d["title"] and len(d["parts"]) == 5 and d["pass_mark"] == 4
        for p in d["parts"]:
            assert p["heading"] and p["narration"] and isinstance(p["beats"], list) and p["beats"]
            assert set(p["check"].keys()) == {"statement"}
        assert '"answer":' not in r.text and '"explain"' not in r.text
        assert "progress" in d

    def test_lesson_bad_token_and_wrong_aid(self, tok):
        assert requests.get(f"{BASE_URL}/api/re/portal/lessons/{AID}", params={"token": "bad"}).status_code == 401
        assert requests.get(f"{BASE_URL}/api/re/portal/lessons/nope", params={"token": tok}).status_code == 404

    def test_audio(self, tok):
        r = requests.get(f"{BASE_URL}/api/re/portal/lessons/{AID}/audio/0", params={"token": tok}, timeout=120)
        assert r.status_code == 200 and r.headers["content-type"].startswith("audio/mpeg") and len(r.content) > 10000
        assert requests.get(f"{BASE_URL}/api/re/portal/lessons/{AID}/audio/5", params={"token": tok}).status_code == 404

    def test_answer_invalid_part(self, tok):
        assert ans(tok, 7, True).status_code == 422

    def test_fail_scenario(self, tok, answers, staff):
        # 3 right, 2 wrong -> done, not passed
        plan = [answers[0], not answers[1], answers[2], not answers[3], answers[4]]
        r = ans(tok, 0, plan[0])
        assert r.status_code == 200 and r.json()["correct"] is True and r.json()["answer"] == answers[0] and "explain" in r.json()
        assert ans(tok, 0, plan[0]).status_code == 409
        for i in range(1, 5):
            r = ans(tok, i, plan[i])
            assert r.status_code == 200, r.text
        p = r.json()["progress"]
        assert p["done"] is True and p["passed"] is False and p["score"] == 3
        a = portal_a(tok)
        assert a["locked"] is True and "question_text" not in a["node_snapshot"]
        assert submit(tok).status_code == 403
        res = requests.get(f"{BASE_URL}/api/re/residents/{RID}/lesson-results", headers=staff).json()
        row = next(x for x in res["results"] if x["id"] == AID)
        assert row["score"] == 3 and row["done"] and not row["passed"] and row["answers"] == [True, False, True, False, True]
        assert res["pass_mark"] == 4

    def test_redo_then_pass(self, tok, answers, staff):
        redo(staff)
        a = portal_a(tok)
        assert a["lesson"]["answers"] == [None] * 5 and a["locked"] is True
        plan = [answers[0], answers[1], answers[2], answers[3], not answers[4]]
        for i in range(5):
            r = ans(tok, i, plan[i])
            assert r.status_code == 200, r.text
        p = r.json()["progress"]
        assert p["done"] and p["passed"] and p["score"] == 4
        assert ans(tok, 4, True).status_code == 409
        a = portal_a(tok)
        assert a["locked"] is False and a["node_snapshot"].get("question_text") and a["node_snapshot"].get("options")
        # gate passed -> submit reaches validation (422 unknown option) instead of 403
        r = submit(tok)
        assert r.status_code == 422, r.text
        r = requests.get(f"{BASE_URL}/api/lp/portal/resident/sts-assignments", params={"token": tok})
        row = next(x for x in r.json()["rows"] if x["id"] == AID)
        assert row["locked"] is False and row["node_snapshot"].get("question_text")

    def test_redo_requires_staff(self):
        r = requests.post(f"{BASE_URL}/api/re/residents/{RID}/pillar-assignments/{AID}/lesson-redo")
        assert r.status_code in (401, 403)
        r = requests.get(f"{BASE_URL}/api/re/residents/{RID}/lesson-results")
        assert r.status_code in (401, 403)

    def test_redo_404(self, staff):
        r = requests.post(f"{BASE_URL}/api/re/residents/{RID}/pillar-assignments/nope/lesson-redo", headers=staff)
        assert r.status_code == 404

    def test_redo_409_when_answered(self, staff):
        # find any non-pending assignment of any resident to check 409
        x = _db()["re_pillar_assignments"].find_one({"status": {"$ne": "pending"}}, {"_id": 0, "id": 1, "resident_id": 1})
        if not x:
            pytest.skip("no answered assignment")
        r = requests.post(f"{BASE_URL}/api/re/residents/{x['resident_id']}/pillar-assignments/{x['id']}/lesson-redo", headers=staff)
        assert r.status_code == 409, r.text

    def test_reset_end(self, staff, tok):
        redo(staff)
        assert portal_a(tok)["locked"] is True
