# Weekly check-in questions: resident portal is read-only (POST blocked for residents); staff board still loads.
import asyncio, os, sys
import pytest, requests
from dotenv import load_dotenv

load_dotenv("/app/frontend/.env")
load_dotenv("/app/backend/.env")
BASE = os.environ["REACT_APP_BACKEND_URL"].rstrip("/")
RID = "a142a15d-3913-4c9c-820c-ed389613c8d9"
BAD = [{"no": n, "option": "zz"} for n in range(1, 11)]  # invalid options -> never persists


@pytest.fixture(scope="module")
def staff():
    r = requests.post(f"{BASE}/api/auth/login", json={"email": "qa.sa@theexchangealliance.org", "password": "QaSuper2026!x"})
    if r.status_code != 200:
        pytest.skip(f"login failed {r.status_code}")
    return {"Authorization": f"Bearer {r.json().get('token') or r.json().get('access_token')}"}


@pytest.fixture(scope="module")
def resident_token():
    sys.path.insert(0, "/app/backend")
    from motor.motor_asyncio import AsyncIOMotorClient
    from resident_engine.portal import issue_token

    async def go():
        db = AsyncIOMotorClient(os.environ["MONGO_URL"])[os.environ["DB_NAME"]]
        return await issue_token(db, RID, {"name": "qa"})
    t = asyncio.run(go())
    return t.get("token") if isinstance(t, dict) else t


@pytest.fixture(scope="module")
def staff_session(staff):
    r = requests.post(f"{BASE}/api/re/residents/{RID}/portal-session", headers=staff)
    assert r.status_code == 201, r.text
    tok = r.json().get("token")
    yield tok
    requests.delete(f"{BASE}/api/re/portal-session", params={"token": tok}, headers=staff)


def test_resident_get_questions(resident_token):
    r = requests.get(f"{BASE}/api/re/portal/resident/weekly-questions", params={"token": resident_token})
    assert r.status_code == 200
    d = r.json()
    assert len(d["questions"]) == 10 and "due" in d


def test_resident_post_forbidden_valid_payload(resident_token):
    good = [{"no": n, "option": "a"} for n in range(1, 11)]
    r = requests.post(f"{BASE}/api/re/portal/resident/weekly-questions", params={"token": resident_token}, json={"answers": good})
    assert r.status_code == 403, r.text
    assert "staff" in r.json()["detail"].lower()


def test_staff_session_post_passes_gate(staff_session):
    # staff 'viewing as' passes the 403 gate; invalid payload -> 422 (or 409 if answered this week); nothing written
    r = requests.post(f"{BASE}/api/re/portal/resident/weekly-questions", params={"token": staff_session}, json={"answers": BAD})
    print("staff-session POST:", r.status_code, r.text[:200])
    assert r.status_code in (409, 422)


def test_checkin_board_loads(staff):
    r = requests.get(f"{BASE}/api/re/checkin-board", headers=staff)
    assert r.status_code == 200
    d = r.json()
    assert "tiles" in d and isinstance(d["rows"], list) and len(d["questions"]) == 10
