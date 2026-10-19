# Resident file card summaries (phone/tablet card layout): GET /api/re/residents/{rid}/cards
import os
import asyncio
import pytest
import requests
from dotenv import load_dotenv

load_dotenv("/app/frontend/.env")
load_dotenv("/app/backend/.env")
BASE_URL = os.environ.get("REACT_APP_BACKEND_URL").rstrip("/")
AMY = "fe967af7-786c-4841-a74e-0e26fe042fcf"
ZWILL = "a142a15d-3913-4c9c-820c-ed389613c8d9"
IDS = ["profile", "vocation", "roadmap", "calendar", "lifeskills", "financial", "notes", "memos",
       "checkins", "phase", "documents", "reviews", "archive"]


@pytest.fixture(scope="module")
def tok():
    r = requests.post(f"{BASE_URL}/api/auth/login", json={"email": "qa.sa@theexchangealliance.org", "password": "QaSuper2026!x"})
    if r.status_code != 200:
        pytest.skip(f"login failed {r.status_code}")
    return r.json().get("token") or r.json().get("access_token")


def _get(tok, rid):
    return requests.get(f"{BASE_URL}/api/re/residents/{rid}/cards", headers={"Authorization": f"Bearer {tok}"})


def _db_counts(rid):
    from motor.motor_asyncio import AsyncIOMotorClient

    async def go():
        db = AsyncIOMotorClient(os.environ["MONGO_URL"])[os.environ["DB_NAME"]]
        q = {"resident_id": rid}
        res = await db.re_residents.find_one({"id": rid}, {"_id": 0})
        return {
            "res": res,
            "notes": await db.re_case_notes.count_documents({**q, "archived": {"$ne": True}}),
            "memos": await db.re_memos.count_documents({**q, "status": "open"}),
            "documents": await db.re_documents.count_documents({**q, "status": "active"}),
            "reviews": await db.re_resident_reviews.count_documents(q),
            "lifeskills": await db.re_life_skills_progress.count_documents({**q, "status": "complete"}),
        }
    return asyncio.get_event_loop().run_until_complete(go()) if False else asyncio.run(go())


@pytest.mark.parametrize("rid", [AMY, ZWILL])
def test_cards_shape(tok, rid):
    r = _get(tok, rid)
    assert r.status_code == 200, r.text
    d = r.json()
    assert sorted(d.keys()) == sorted(IDS)
    for k in IDS:
        assert isinstance(d[k]["stat"], str) and d[k]["stat"], k
        assert isinstance(d[k]["note"], str), k
        if "alert" in d[k]:
            assert isinstance(d[k]["alert"], bool)
    print(rid, d)


@pytest.mark.parametrize("rid", [AMY, ZWILL])
def test_cards_values_match_db(tok, rid):
    d = _get(tok, rid).json()
    db = _db_counts(rid)
    assert d["notes"]["stat"] == str(db["notes"])
    assert d["memos"]["stat"] == str(db["memos"])
    assert d["memos"]["alert"] == (db["memos"] > 0)
    assert d["documents"]["stat"] == str(db["documents"])
    assert d["reviews"]["stat"] == str(db["reviews"])
    assert d["lifeskills"]["stat"] == str(db["lifeskills"])
    assert d["profile"]["stat"] == (db["res"].get("status") or "—").title()
    assert d["phase"]["stat"] == f"Phase {db['res'].get('current_phase') or 'I'}"


def test_documents_match_documents_api(tok):
    for rid in (AMY, ZWILL):
        a = requests.get(f"{BASE_URL}/api/re/documents", params={"resident_id": rid}, headers={"Authorization": f"Bearer {tok}"})
        if a.status_code == 200 and "active_count" in a.json():
            assert _get(tok, rid).json()["documents"]["stat"] == str(a.json()["active_count"])


def test_cards_404(tok):
    r = _get(tok, "does-not-exist-xyz")
    assert r.status_code == 404
    assert "not found" in r.json()["detail"].lower()


def test_cards_401():
    r = requests.get(f"{BASE_URL}/api/re/residents/{AMY}/cards")
    assert r.status_code in (401, 403)
