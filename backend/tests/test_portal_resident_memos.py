# Resident -> staff memos from the portal (memo-staff list, new memo, reply, staff-side visibility)
# PRE: users.mobile_phone_number must be renamed to _bak_mobile (SMS is live). Cleans up ZTEST memos.
import asyncio
import os

import pytest
import requests
from dotenv import load_dotenv
from motor.motor_asyncio import AsyncIOMotorClient

load_dotenv("/app/frontend/.env")
load_dotenv("/app/backend/.env")
BASE = os.environ["REACT_APP_BACKEND_URL"].rstrip("/") + "/api"
RID = "a142a15d-3913-4c9c-820c-ed389613c8d9"  # Z-WILL SMITH
QA = {"email": "qa.sa@theexchangealliance.org", "password": "QaSuper2026!x"}
REAL_STAFF = {"William O. Smith", "Heather Alexander", "Andrew T. McDonald, J.D."}


def _db():
    return AsyncIOMotorClient(os.environ["MONGO_URL"])[os.environ["DB_NAME"]]


@pytest.fixture(scope="module", autouse=True)
def guard_and_cleanup():
    async def phones():
        return await _db().users.count_documents({"mobile_phone_number": {"$nin": [None, ""]}})
    if asyncio.run(phones()):
        pytest.exit("Staff phones not backed up - refusing to send SMS")
    yield
    async def clean():
        await _db().re_memos.delete_many({"subject": {"$regex": "^ZTEST"}})
    asyncio.run(clean())


@pytest.fixture(scope="module")
def auth():
    r = requests.post(f"{BASE}/auth/login", json=QA)
    assert r.status_code == 200, r.text
    t = r.json().get("token") or r.json().get("access_token")
    return {"Authorization": f"Bearer {t}"}


@pytest.fixture(scope="module")
def res_token():
    async def mint():
        from resident_engine.portal import issue_token
        return await issue_token(_db(), RID, {"name": "qa"})
    return asyncio.run(mint())["token"]


@pytest.fixture(scope="module")
def staff_token(auth):
    r = requests.post(f"{BASE}/re/residents/{RID}/portal-session", headers=auth)
    assert r.status_code in (200, 201), r.text
    return r.json()["token"]


@pytest.fixture(scope="module")
def staff_list(res_token):
    r = requests.get(f"{BASE}/re/portal/memo-staff", params={"token": res_token})
    assert r.status_code == 200
    return r.json()["staff"]


class TestMemoStaff:
    def test_lists_real_staff_not_qa(self, staff_list):
        names = {s["name"] for s in staff_list}
        assert REAL_STAFF <= names, names
        assert "QA Super Admin" not in names
        assert all("_id" not in s and "email" not in s for s in staff_list)

    def test_bad_token_401(self):
        assert requests.get(f"{BASE}/re/portal/memo-staff", params={"token": "rp_bad"}).status_code == 401


class TestNewMemo:
    def test_resident_memo_and_reply_flow(self, res_token, staff_list, auth):
        heather = next(s for s in staff_list if s["name"] == "Heather Alexander")
        r = requests.post(f"{BASE}/re/portal/memos", params={"token": res_token},
                          json={"staff_id": heather["id"], "subject": "ZTEST resident memo", "body": "hello staff"})
        assert r.status_code == 201, r.text
        m = r.json()
        assert m["from_kind"] == "resident" and m["to_staff"]["name"] == "Heather Alexander"
        assert "sms" not in m and "_id" not in m
        # portal list
        lst = requests.get(f"{BASE}/re/portal/memos", params={"token": res_token}).json()["memos"]
        assert any(x["id"] == m["id"] for x in lst)
        # reply as resident
        rr = requests.post(f"{BASE}/re/portal/memos/{m['id']}/replies", params={"token": res_token}, json={"body": "ZTEST reply"})
        assert rr.status_code == 201 and rr.json()["reply"]["by_kind"] == "resident"
        # staff side
        sl = requests.get(f"{BASE}/re/memos", params={"resident_id": RID}, headers=auth).json()["memos"]
        got = next(x for x in sl if x["id"] == m["id"])
        assert got["last_reply_by_kind"] == "resident" and len(got["replies"]) == 1
        # sms status recorded as no_phone (phones backed up)
        async def sms():
            return (await _db().re_memos.find_one({"id": m["id"]}))["sms"]
        assert asyncio.run(sms())["status"] == "no_phone"

    def test_staff_viewing_as_memo(self, staff_token, staff_list):
        andrew = next(s for s in staff_list if s["name"].startswith("Andrew"))
        r = requests.post(f"{BASE}/re/portal/memos", params={"token": staff_token},
                          json={"staff_id": andrew["id"], "subject": "ZTEST staff-on-behalf", "body": "x"})
        assert r.status_code == 201, r.text
        m = r.json()
        assert m["from_kind"] == "staff" and "(staff, for" in m["author"]["name"]

    def test_unknown_staff_404(self, res_token):
        r = requests.post(f"{BASE}/re/portal/memos", params={"token": res_token}, json={"staff_id": "nope", "subject": "ZTEST", "body": "x"})
        assert r.status_code == 404

    def test_qa_staff_404(self, res_token):
        r = requests.post(f"{BASE}/re/portal/memos", params={"token": res_token},
                          json={"staff_id": "293dc85d-6327-46de-923c-db55950ff745", "subject": "ZTEST", "body": "x"})
        assert r.status_code == 404

    def test_empty_subject_422(self, res_token, staff_list):
        r = requests.post(f"{BASE}/re/portal/memos", params={"token": res_token}, json={"staff_id": staff_list[0]["id"], "subject": "", "body": "x"})
        assert r.status_code == 422

    def test_bad_token_401(self, staff_list):
        r = requests.post(f"{BASE}/re/portal/memos", params={"token": "rp_bad"}, json={"staff_id": staff_list[0]["id"], "subject": "ZTEST", "body": "x"})
        assert r.status_code == 401


class TestDashboard:
    def test_memos_card_present(self, auth):
        d = requests.get(f"{BASE}/re/resident-dashboard", headers=auth).json()
        keys = [c["key"] for c in d["cards"]]
        print(keys)
        assert "memos" in keys
