# Prospective-resident welcome (iteration 173): desk tour, audio, texted public link, watched recording on questionnaire
import os
import re

import pytest
import requests
from dotenv import load_dotenv
from pymongo import MongoClient

load_dotenv("/app/frontend/.env")
load_dotenv("/app/backend/.env")
BASE_URL = os.environ.get("REACT_APP_BACKEND_URL").rstrip("/")
API = f"{BASE_URL}/api"
mdb = MongoClient(os.environ["MONGO_URL"])[os.environ["DB_NAME"]]
COL = "par_questionnaires"


def signin(ident, pin):
    r = requests.post(f"{API}/auth/sign-in", json={"identifier": ident, "pin": pin})
    if r.status_code != 200:
        pytest.skip(f"sign-in failed {ident}: {r.status_code}")
    return {"Authorization": f"Bearer {r.json()['token']}"}


@pytest.fixture(scope="module")
def P():
    return signin("qa.partner@theexchangealliance.org", "123456")


@pytest.fixture(scope="module")
def SA():
    return signin("qa.sa@theexchangealliance.org", "246810")


@pytest.fixture(scope="module")
def state(P, SA):
    s = {}
    yield s
    for k in ("qid", "qid_nophone", "qid_staff"):
        if s.get(k):
            mdb[COL].delete_one({"id": s[k]})


# --- Desk tour
class TestDesk:
    def test_unauth_401(self):
        assert requests.get(f"{API}/prospect-welcome").status_code == 401

    @pytest.mark.parametrize("who", ["P", "SA"])
    def test_steps(self, who, request):
        h = request.getfixturevalue(who)
        r = requests.get(f"{API}/prospect-welcome", headers=h)
        assert r.status_code == 200, r.text
        d = r.json()
        assert len(d["steps"]) == 14
        scenes = [s["scene"] for s in d["steps"]]
        assert "expect" in scenes
        blob = " ".join(s["title"] + " " + s["text"] for s in d["steps"])
        assert "Demerit" not in blob and "100-Point" not in blob
        assert "NCN" in blob
        exp = next(s for s in d["steps"] if s["scene"] == "expect")["text"]
        for frag in ("three hundred dollars a week", "one seventy-five", "one twenty-five", "five hundred", "within one hour", "6-to-10", "ten dollar restitution", "unannounced", "records"):
            assert frag in exp, frag

    def test_audio(self, P):
        r = requests.get(f"{API}/prospect-welcome/audio/0", headers=P, timeout=90)
        assert r.status_code == 200
        assert r.headers["content-type"].startswith("audio/mpeg")
        assert len(r.content) > 1000

    def test_audio_out_of_range(self, P):
        assert requests.get(f"{API}/prospect-welcome/audio/14", headers=P).status_code == 404
        assert requests.get(f"{API}/prospect-welcome/audio/-1", headers=P).status_code == 404


# --- Texted link + public page + watched
class TestLinkFlow:
    def test_create_q(self, P, SA, state):
        r = requests.post(f"{API}/par/questionnaires", headers=P, json={})
        assert r.status_code == 201
        state["qid"] = r.json()["id"]
        r = requests.put(f"{API}/par/questionnaires/{state['qid']}", headers=P,
                         json={"answers": {"referral": {"applicant_first_name": "TESTRosa", "applicant_last_name": "Prospect", "applicant_phone": "+15555550123"}}})
        assert r.status_code == 200, r.text
        r = requests.post(f"{API}/par/questionnaires", headers=P, json={})
        state["qid_nophone"] = r.json()["id"]
        r = requests.post(f"{API}/par/questionnaires", headers=SA, json={})
        assert r.status_code == 201
        state["qid_staff"] = r.json()["id"]

    def test_link_no_phone_422(self, P, state):
        r = requests.post(f"{API}/par/questionnaires/{state['qid_nophone']}/welcome-link", headers=P)
        assert r.status_code == 422

    def test_link_other_partner_404(self, P, state):
        assert requests.post(f"{API}/par/questionnaires/{state['qid_staff']}/welcome-link", headers=P).status_code == 404
        assert requests.post(f"{API}/par/questionnaires/{state['qid_staff']}/welcome-watched", headers=P).status_code == 404

    def test_send_link(self, P, state):
        r = requests.post(f"{API}/par/questionnaires/{state['qid']}/welcome-link", headers={**P, "Origin": BASE_URL})
        assert r.status_code == 200, r.text
        d = r.json()
        assert "sms_status" in d
        m = re.match(rf"^{re.escape(BASE_URL)}/welcome/([A-Za-z0-9_\-]+)$", d["link"])
        assert m, d["link"]
        state["token"] = m.group(1)
        state["sms_status"] = d["sms_status"]

    def test_get_q_hides_token(self, P, state):
        d = requests.get(f"{API}/par/questionnaires/{state['qid']}", headers=P).json()
        assert "welcome_link" not in d
        assert d.get("welcome_link_sent_at")
        assert "token_hash" not in str(d)

    def test_public(self, state):
        r = requests.get(f"{API}/prospect-welcome/public/{state['token']}")
        assert r.status_code == 200
        d = r.json()
        assert d["first_name"] == "TESTRosa"
        assert len(d["steps"]) == 14
        assert d["watched"] is False

    def test_public_audio(self, state):
        r = requests.get(f"{API}/prospect-welcome/public/{state['token']}/audio/0", timeout=90)
        assert r.status_code == 200 and r.headers["content-type"].startswith("audio/mpeg")

    def test_bad_token(self):
        assert requests.get(f"{API}/prospect-welcome/public/nope-bad-token").status_code == 404
        assert requests.get(f"{API}/prospect-welcome/public/nope-bad-token/audio/0").status_code == 404
        assert requests.post(f"{API}/prospect-welcome/public/nope-bad-token/watched").status_code == 404

    def test_list_not_watched(self, P, state):
        rows = requests.get(f"{API}/par/questionnaires", headers=P).json()["questionnaires"]
        row = next(x for x in rows if x["id"] == state["qid"])
        assert row["watched"] is False

    def test_public_watched(self, P, state):
        r = requests.post(f"{API}/prospect-welcome/public/{state['token']}/watched")
        assert r.status_code == 200
        assert r.json()["via"] == "own_phone"
        d = requests.get(f"{API}/par/questionnaires/{state['qid']}", headers=P).json()
        assert d["welcome_watched"]["via"] == "own_phone" and d["welcome_watched"]["at"]
        assert requests.get(f"{API}/prospect-welcome/public/{state['token']}").json()["watched"] is True
        rows = requests.get(f"{API}/par/questionnaires", headers=P).json()["questionnaires"]
        assert next(x for x in rows if x["id"] == state["qid"])["watched"] is True

    def test_in_person_watched(self, P, state):
        r = requests.post(f"{API}/par/questionnaires/{state['qid_nophone']}/welcome-watched", headers=P)
        assert r.status_code == 200
        assert r.json()["via"] == "in_person"
        d = requests.get(f"{API}/par/questionnaires/{state['qid_nophone']}", headers=P).json()
        assert d["welcome_watched"]["via"] == "in_person"

    def test_resend_invalidates_old_token(self, P, state):
        old = state["token"]
        r = requests.post(f"{API}/par/questionnaires/{state['qid']}/welcome-link", headers={**P, "Origin": BASE_URL})
        assert r.status_code == 200
        assert requests.get(f"{API}/prospect-welcome/public/{old}").status_code == 404
