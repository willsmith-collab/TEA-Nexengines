# Iter 352: AI-written weekly check-in questions (GET/POST /api/re/checkins/{cid}/questions[/ai], PATCH answers vs question_set, checkin-board)
# Requires `python3 ui_ckq_fixture.py make` first.
import os
import time
import pytest
import requests

BASE_URL = os.environ.get("REACT_APP_BACKEND_URL", "").rstrip("/") or open("/app/frontend/.env").read().split("REACT_APP_BACKEND_URL=")[1].split()[0].rstrip("/")
CK = {k: "ckq-test-" + k for k in ("q0001", "q0002", "q0003", "q0004")}
GROUPS = ["inner", "inner", "vocation", "vocation", "spiritual", "spiritual", "touchpoint", "touchpoint", "trajectory", "trajectory"]


@pytest.fixture(scope="module")
def s():
    x = requests.Session()
    r = x.post(f"{BASE_URL}/api/auth/sign-in", json={"identifier": "qa.sa@theexchangealliance.org", "pin": "246810"})
    if r.status_code != 200:
        pytest.skip(f"sign-in failed {r.status_code}")
    tok = r.json().get("token") or r.json().get("access_token")
    if tok:
        x.headers["Authorization"] = f"Bearer {tok}"
    return x


def poll(s, cid, limit=150):
    t = time.time()
    while time.time() - t < limit:
        d = s.get(f"{BASE_URL}/api/re/checkins/{cid}/questions").json()
        if d.get("status") == "ready":
            return d, time.time() - t
        time.sleep(4)
    pytest.fail("AI questions never became ready")


def check_set(qs):
    assert len(qs) == 10
    assert [q["no"] for q in qs] == list(range(1, 11))
    assert [q["group"] for q in qs] == GROUPS
    for q in qs:
        assert q["short"] and q["prompt"]
        assert [o["id"] for o in q["options"]] == list("abcd")
        assert [o["score"] for o in q["options"]] == [4, 3, 2, 1]


class TestAIQuestions:
    def test_review_source(self, s):
        r = s.get(f"{BASE_URL}/api/re/checkins/{CK['q0001']}/questions")
        assert r.status_code == 200, r.text
        assert r.json()["status"] in ("generating", "ready")
        d, secs = poll(s, CK["q0001"])
        print("review gen secs", round(secs), d.get("error"))
        assert d["source"] == "last_review", d
        check_set(d["questions"])
        assert d["basis"]["at"].startswith("2026-01-02")
        for q in d["questions"]:
            print(q["no"], q["short"], "|", q["prompt"], "|", [o["text"] for o in q["options"]])
        blob = " ".join(q["prompt"].lower() for q in d["questions"])
        assert any(w in blob for w in ("shift", "supervisor", "rent", "cdl", "bible", "housemate", "tony", "daughter", "car", "chore", "church"))
        again = s.get(f"{BASE_URL}/api/re/checkins/{CK['q0001']}/questions").json()
        assert again["questions"] == d["questions"]

    def test_baseline_source(self, s):
        s.get(f"{BASE_URL}/api/re/checkins/{CK['q0002']}/questions")
        d, _ = poll(s, CK["q0002"])
        assert d["source"] == "baseline", d
        check_set(d["questions"])
        assert d["basis"]["at"].startswith("2025-12-02")

    def test_no_source_standard(self, s):
        s.get(f"{BASE_URL}/api/re/checkins/{CK['q0003']}/questions")
        d, _ = poll(s, CK["q0003"], 30)
        assert d["source"] == "standard"
        assert d.get("error")
        assert d["questions"][0]["prompt"].startswith("This week, how well did you handle stress")

    def test_patch_answers_against_ai_set(self, s):
        d = s.get(f"{BASE_URL}/api/re/checkins/{CK['q0001']}/questions").json()
        bad = s.patch(f"{BASE_URL}/api/re/checkins/{CK['q0001']}", json={"answers": [{"no": n, "option": "z"} for n in range(1, 11)]})
        assert bad.status_code == 422
        r = s.patch(f"{BASE_URL}/api/re/checkins/{CK['q0001']}", json={"answers": [{"no": n, "option": "b"} for n in range(1, 11)]})
        assert r.status_code == 200, r.text
        ans = r.json()["answers"]
        assert len(ans) == 10
        assert ans[0]["prompt"] == d["questions"][0]["prompt"] and ans[0]["short"] == d["questions"][0]["short"]
        assert ans[0]["text"] == d["questions"][0]["options"][1]["text"]
        assert r.json()["answers_score"] == round((30 - 10) / 30 * 100)
        # set still same after answers saved
        assert s.get(f"{BASE_URL}/api/re/checkins/{CK['q0001']}/questions").json()["source"] == "last_review"

    def test_board_shows_ai_short(self, s):
        r = s.get(f"{BASE_URL}/api/re/checkin-board")
        assert r.status_code == 200
        row = next((x for x in r.json()["rows"] if x["resident_id"].endswith("c" + "q0001")), None)
        assert row, "TEST resident missing from board"
        qs = s.get(f"{BASE_URL}/api/re/checkins/{CK['q0001']}/questions").json()["questions"]
        assert [a["short"] for a in row["answers"]] == [q["short"] for q in qs]

    def test_ai_swap_409_when_has_set(self, s):
        r = s.post(f"{BASE_URL}/api/re/checkins/{CK['q0001']}/questions/ai")
        assert r.status_code == 409

    def test_answered_static_then_swap(self, s):
        cid = CK["q0004"]
        r = s.patch(f"{BASE_URL}/api/re/checkins/{cid}", json={"answers": [{"no": n, "option": "a"} for n in range(1, 11)]})
        assert r.status_code == 200, r.text
        d = s.get(f"{BASE_URL}/api/re/checkins/{cid}/questions").json()
        assert d["status"] == "ready" and d["source"] == "standard"
        r = s.post(f"{BASE_URL}/api/re/checkins/{cid}/questions/ai")
        assert r.status_code == 200, r.text
        assert r.json()["status"] == "generating"
        rec = s.get(f"{BASE_URL}/api/re/checkins/{cid}").json()
        assert rec["answers"] == []
        board = s.get(f"{BASE_URL}/api/re/checkin-board").json()["rows"]
        row = next(x for x in board if x["resident_id"].endswith("cq0004"))
        assert row["answers"] == []
        d, _ = poll(s, cid)
        assert d["source"] == "last_review"
        check_set(d["questions"])
