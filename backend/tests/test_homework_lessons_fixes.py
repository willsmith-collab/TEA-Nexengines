# Homework lessons retest (iteration_94 fixes): audio Range/206, answer init when lesson.answers missing, atomic answers, attempts, redo score reset
import os
import concurrent.futures as cf
import pytest
import requests
from pymongo import MongoClient

BASE_URL = os.environ.get("REACT_APP_BACKEND_URL").rstrip("/")
RID = "11c36e04-c603-4f0b-81af-df5f81f1f002"
AID = "1dbe0c92-bf62-4b21-b06b-447ff0784093"
NODE = "NODE_9e2e772243684b34a5eee621a80ea8c0"
AUDIO = f"{BASE_URL}/api/re/portal/lessons/{AID}/audio/0"


def _db():
    return MongoClient(os.environ.get("MONGO_URL", "mongodb://localhost:27017"))[os.environ.get("DB_NAME", "test_database")]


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


def ans(tok, part, val):
    return requests.post(f"{BASE_URL}/api/re/portal/lessons/{AID}/answer", params={"token": tok}, json={"part": part, "answer": val})


def lesson_doc():
    return _db()["re_pillar_assignments"].find_one({"id": AID}, {"_id": 0, "lesson": 1, "status": 1}).get("lesson") or {}


class TestAudioRange:
    def test_full_has_accept_ranges(self, tok):
        r = requests.get(AUDIO, params={"token": tok}, timeout=120)
        assert r.status_code == 200 and r.headers.get("accept-ranges") == "bytes"
        assert r.headers["content-type"].startswith("audio/mpeg")
        pytest.size = len(r.content)
        pytest.full = r.content

    def test_range_206(self, tok):
        r = requests.get(AUDIO, params={"token": tok}, headers={"Range": "bytes=0-1023"}, timeout=120)
        assert r.status_code == 206, r.status_code
        assert r.headers["content-range"] == f"bytes 0-1023/{pytest.size}"
        assert len(r.content) == 1024 and r.content == pytest.full[:1024]

    def test_open_ended_and_suffix(self, tok):
        r = requests.get(AUDIO, params={"token": tok}, headers={"Range": "bytes=1000-"}, timeout=120)
        assert r.status_code == 206 and r.content == pytest.full[1000:]
        assert r.headers["content-range"] == f"bytes 1000-{pytest.size - 1}/{pytest.size}"
        r = requests.get(AUDIO, params={"token": tok}, headers={"Range": "bytes=-500"}, timeout=120)
        assert r.status_code == 206 and r.content == pytest.full[-500:]

    def test_416(self, tok):
        r = requests.get(AUDIO, params={"token": tok}, headers={"Range": f"bytes={pytest.size + 10}-"}, timeout=120)
        assert r.status_code == 416 and r.headers.get("content-range") == f"bytes */{pytest.size}"

    def test_bad_token(self):
        assert requests.get(AUDIO, params={"token": "bad"}, headers={"Range": "bytes=0-10"}).status_code == 401


class TestAnswerFixes:
    def test_answer_when_answers_missing(self, tok, staff, answers):
        redo(staff)
        db = _db()
        saved = lesson_doc()
        db["re_pillar_assignments"].update_one({"id": AID}, {"$unset": {"lesson": ""}})
        try:
            r = ans(tok, 2, answers[2])
            assert r.status_code == 200, r.text
            p = r.json()["progress"]
            assert p["answers"] == [None, None, True, None, None] and p["done"] is False and p["score"] == 1
            assert isinstance(lesson_doc()["answers"], list) and lesson_doc().get("started_at")
        finally:
            db["re_pillar_assignments"].update_one({"id": AID}, {"$set": {"lesson": saved}})
        redo(staff)

    def test_parallel_same_part_only_one(self, tok, staff, answers):
        redo(staff)
        with cf.ThreadPoolExecutor(8) as ex:
            codes = [f.result().status_code for f in [ex.submit(ans, tok, 0, answers[0]) for _ in range(8)]]
        assert codes.count(200) == 1 and codes.count(409) == 7, codes
        assert lesson_doc()["answers"][0] is True

    def test_attempts_increment_once_and_redo_resets_score(self, tok, staff, answers):
        before = lesson_doc().get("attempts", 0)
        for i in range(1, 4):
            assert ans(tok, i, answers[i]).status_code == 200
        with cf.ThreadPoolExecutor(6) as ex:
            codes = [f.result().status_code for f in [ex.submit(ans, tok, 4, answers[4]) for _ in range(6)]]
        assert codes.count(200) == 1, codes
        l = lesson_doc()
        assert l["attempts"] == before + 1 and l["passed"] is True and l["score"] == 5
        redo(staff)
        l = lesson_doc()
        assert l["score"] is None and l["passed"] is False and l["answers"] == [None] * 5 and l["completed_at"] is None
        assert l["attempts"] == before + 1
        r = requests.get(f"{BASE_URL}/api/re/residents/{RID}/lesson-results", headers=staff).json()
        row = next(x for x in r["results"] if x["id"] == AID)
        assert row["score"] == 0 and row["done"] is False

    def test_status_still_pending(self):
        assert _db()["re_pillar_assignments"].find_one({"id": AID})["status"] == "pending"
