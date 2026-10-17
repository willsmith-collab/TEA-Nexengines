# Lesson Voice (super-admin narrator switch, samples, credits) + lesson re-record in new voice
import os
import pytest
import requests

BASE_URL = os.environ.get("REACT_APP_BACKEND_URL").rstrip("/")
AID = "1dbe0c92-bf62-4b21-b06b-447ff0784093"
SARAH = "eleven:EXAVITQu4vr4xnSDxMaL"
KEYS = [SARAH, "eleven_flash:EXAVITQu4vr4xnSDxMaL", "openai_hd:coral"]


@pytest.fixture(scope="module")
def sa():
    r = requests.post(f"{BASE_URL}/api/auth/login", json={"email": "qa.sa@theexchangealliance.org", "password": "QaSuper2026!x"})
    if r.status_code != 200:
        pytest.skip(f"SA login failed {r.status_code}")
    tok = r.json().get("token") or r.json().get("access_token")
    s = requests.Session()
    s.headers["Authorization"] = f"Bearer {tok}"
    return s


@pytest.fixture(scope="module")
def rtoken():
    r = requests.post(f"{BASE_URL}/api/lp/auth/login-pin", json={"identifier": "8435550199", "pin": "482913"})
    assert r.status_code == 200, r.text
    return r.json()["token"]


# Status endpoint
def test_status(sa):
    r = sa.get(f"{BASE_URL}/api/re/lesson-voice")
    assert r.status_code == 200
    d = r.json()
    assert d["current"] in KEYS
    assert [v["key"] for v in d["voices"]] == KEYS
    c = d["credits"]
    assert c["ok"] is True and c["low_pct"] == 20 and isinstance(c["pct_left"], (int, float)) and c["low"] is False
    print("credits", c)


def test_auth_required(rtoken):
    assert requests.get(f"{BASE_URL}/api/re/lesson-voice").status_code in (401, 403)
    assert requests.get(f"{BASE_URL}/api/re/lesson-voice", headers={"Authorization": f"Bearer {rtoken}"}).status_code in (401, 403)
    assert requests.get(f"{BASE_URL}/api/re/lesson-voice/credits").status_code in (401, 403)
    assert requests.put(f"{BASE_URL}/api/re/lesson-voice", json={"voice": "openai_hd:coral"}).status_code in (401, 403)
    assert requests.get(f"{BASE_URL}/api/re/lesson-voice/sample/{SARAH}").status_code in (401, 403)


def test_credits(sa):
    r = sa.get(f"{BASE_URL}/api/re/lesson-voice/credits")
    assert r.status_code == 200 and r.json()["ok"] is True and "low" in r.json()


@pytest.mark.parametrize("key", KEYS)
def test_sample(sa, key):
    r = sa.get(f"{BASE_URL}/api/re/lesson-voice/sample/{key}", timeout=120)
    assert r.status_code == 200, r.text[:200]
    assert r.headers["content-type"].startswith("audio/mpeg")
    assert len(r.content) > 5000


def test_sample_unknown(sa):
    assert sa.get(f"{BASE_URL}/api/re/lesson-voice/sample/foo:bar").status_code == 404


def test_put_unknown(sa):
    assert sa.put(f"{BASE_URL}/api/re/lesson-voice", json={"voice": "openai:nope"}).status_code == 422
    assert sa.put(f"{BASE_URL}/api/re/lesson-voice", json={}).status_code == 422


# Switch -> lesson voice -> part 0 re-recorded -> switch back
def test_switch_and_rerecord(sa, rtoken):
    from pymongo import MongoClient
    from dotenv import dotenv_values
    env = dotenv_values("/app/backend/.env")
    db = MongoClient(env["MONGO_URL"])[env["DB_NAME"]]
    try:
        r = sa.put(f"{BASE_URL}/api/re/lesson-voice", json={"voice": "openai_hd:coral"})
        assert r.status_code == 200 and r.json()["current"] == "openai_hd:coral"
        assert sa.get(f"{BASE_URL}/api/re/lesson-voice").json()["current"] == "openai_hd:coral"
        l = requests.get(f"{BASE_URL}/api/re/portal/lessons/{AID}", params={"token": rtoken})
        assert l.status_code == 200, l.text
        assert l.json()["voice"] == "openai_hd:coral"
        a = requests.get(f"{BASE_URL}/api/re/portal/lessons/{AID}/audio/0", params={"token": rtoken}, timeout=120)
        assert a.status_code == 200 and a.headers["content-type"].startswith("audio/mpeg") and len(a.content) > 5000
        asg = db.re_pillar_assignments.find_one({"id": AID}) or db.pillar_assignments.find_one({"id": AID})
        docs = list(db.pillar_lessons.find({}, {"_id": 0, "node_id": 1, "audio_voice": 1, "audio": 1}))
        hit = [d for d in docs if (d.get("audio_voice") or [None])[0] == "openai_hd:coral"]
        print("lessons w/ part0 openai_hd:", hit)
        assert hit, "no pillar_lessons doc has audio_voice[0] == openai_hd:coral"
        # Range request works too
        rr = requests.get(f"{BASE_URL}/api/re/portal/lessons/{AID}/audio/0", params={"token": rtoken}, headers={"Range": "bytes=0-99"})
        assert rr.status_code == 206 and len(rr.content) == 100
    finally:
        b = sa.put(f"{BASE_URL}/api/re/lesson-voice", json={"voice": SARAH})
        assert b.status_code == 200
        assert sa.get(f"{BASE_URL}/api/re/lesson-voice").json()["current"] == SARAH
        l2 = requests.get(f"{BASE_URL}/api/re/portal/lessons/{AID}", params={"token": rtoken})
        assert l2.json()["voice"] == SARAH
