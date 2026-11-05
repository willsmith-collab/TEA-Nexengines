# Stabilization roadmap (30-Day) — Life Pass homework tasks, AI-checked answers, staff resend (iteration 255)
import os
import pytest
import requests

BASE_URL = os.environ.get("REACT_APP_BACKEND_URL").rstrip("/")
RID = "fe967af7-786c-4841-a74e-0e26fe042fcf"
GENUINE = ("This week my roommate came home upset after a hard phone call with her mom. Instead of turning up my music I sat with her "
           "in the kitchen, listened for twenty minutes and made her tea. I tried to imagine how scared she felt and it made me patient.")


@pytest.fixture(scope="module")
def staff():
    s = requests.Session()
    r = s.post(f"{BASE_URL}/api/auth/sign-in", json={"identifier": "qa.sa@theexchangealliance.org", "pin": "246810"})
    if r.status_code != 200:
        pytest.skip(f"sign-in failed {r.status_code}")
    tok = r.json().get("token") or r.json().get("access_token")
    if tok:
        s.headers["Authorization"] = f"Bearer {tok}"
    return s


@pytest.fixture(scope="module")
def ptoken(staff):
    r = staff.post(f"{BASE_URL}/api/re/residents/{RID}/portal-session")
    assert r.status_code in (200, 201), r.text
    return r.json()["token"]


def _q(staff, i):
    res = staff.get(f"{BASE_URL}/api/re/residents/{RID}").json()
    res = res.get("resident", res)
    return res["roadmap"]["stabilization"][0]


class TestTasks:
    def test_missing_token_401(self):
        assert requests.get(f"{BASE_URL}/api/lp/portal/resident/roadmap-tasks").status_code == 401

    def test_bad_token(self):
        assert requests.get(f"{BASE_URL}/api/lp/portal/resident/roadmap-tasks?token=rp_bogus").status_code in (401, 403, 404)

    def test_tasks_open(self, ptoken):
        r = requests.get(f"{BASE_URL}/api/lp/portal/resident/roadmap-tasks", params={"token": ptoken})
        assert r.status_code == 200
        t = r.json()["tasks"]
        d = next(x for x in t if x["stage"] == "day30")
        assert d["of"] == 7 and len(d["questions"]) == 7
        q0 = d["questions"][0]
        assert isinstance(q0["answer"], str) and len(q0["answer"]) > 20 and "[object" not in q0["answer"]
        assert d["questions"][1]["accepted"] is True
        assert all("min_chars" in q and "prompt" in q for q in d["questions"])


class TestAnswer:
    def test_short_422(self, ptoken):
        r = requests.post(f"{BASE_URL}/api/lp/portal/resident/roadmap-tasks/day30/answer", params={"token": ptoken}, json={"index": 2, "text": "  ok  "})
        assert r.status_code == 422 and "3 more characters" in r.json()["detail"]

    def test_bad_index_404(self, ptoken):
        r = requests.post(f"{BASE_URL}/api/lp/portal/resident/roadmap-tasks/day30/answer", params={"token": ptoken}, json={"index": 99, "text": "x" * 80})
        assert r.status_code == 404

    def test_bad_stage_404(self, ptoken):
        r = requests.post(f"{BASE_URL}/api/lp/portal/resident/roadmap-tasks/day99/answer", params={"token": ptoken}, json={"index": 2, "text": "x" * 80})
        assert r.status_code == 404

    def test_filler_goes_to_review(self, ptoken, staff):  # the AI only advises staff now
        filler = "I think empathy is good and important and stuff and I try to be nice to people sometimes I guess yes ok."
        r = requests.post(f"{BASE_URL}/api/lp/portal/resident/roadmap-tasks/day30/answer", params={"token": ptoken}, json={"index": 2, "text": filler}, timeout=90)
        assert r.status_code == 200, r.text
        d = r.json()
        print("filler:", d["accepted"], d["feedback"])
        assert d["accepted"] is True and d["feedback"] == ""
        s = _q(staff, 2)
        assert s["questions"][2]["answer"]["accepted"] is True and s["questions"][2]["answer"]["status"] == "submitted"
        assert s["questions"][2]["answer"]["ai"]["advisory"] is True

    def test_genuine_accepted(self, ptoken, staff):
        r = requests.post(f"{BASE_URL}/api/lp/portal/resident/roadmap-tasks/day30/answer", params={"token": ptoken}, json={"index": 2, "text": GENUINE}, timeout=90)
        assert r.status_code == 200, r.text
        d = r.json()
        print("genuine:", d["accepted"], d["feedback"])
        assert d["accepted"] is True and d["completed"] is False
        s = _q(staff, 2)
        a = s["questions"][2]["answer"]
        assert a["value"] == GENUINE and a["accepted"] is True and a["ai"]["source"] == "ai"
        assert s["status"] != "completed"


class TestResend:
    def test_resend(self, staff):
        before = _q(staff, 0)
        rc, rs = before.get("reminder_count") or 0, len(before.get("resends") or [])
        r = staff.post(f"{BASE_URL}/api/re/residents/{RID}/roadmap/day30/resend")
        assert r.status_code == 200, r.text
        d = r.json()
        assert d["ok"] is True and "token=rp_" in d["path"]
        after = _q(staff, 0)
        assert after["reminder_count"] == rc + 1 and len(after["resends"]) == rs + 1
        assert after["resends"][-1]["channel"] == "life_pass_task"
        res = staff.get(f"{BASE_URL}/api/re/residents/{RID}").json()
        res = res.get("resident", res)
        assert any(h.get("type") == "roadmap_resent" or h.get("action") == "roadmap_resent" or "roadmap_resent" in str(h) for h in res.get("history") or [])
        # fresh token works on tasks
        tok = d["path"].split("token=")[1]
        assert requests.get(f"{BASE_URL}/api/lp/portal/resident/roadmap-tasks", params={"token": tok}).status_code == 200

    def test_resend_requires_auth(self):
        assert requests.post(f"{BASE_URL}/api/re/residents/{RID}/roadmap/day30/resend").status_code in (401, 403)

    def test_resend_unknown_stage(self, staff):
        assert staff.post(f"{BASE_URL}/api/re/residents/{RID}/roadmap/day99/resend").status_code == 404
