"""Scheduler 'whose schedule' filter: comma-separated staff_id / resident_id on GET /api/sch/events and staff_id on /api/sch/tasks. Self-cleaning."""
import asyncio
import os
import uuid

import pytest
import requests
from dotenv import load_dotenv
from motor.motor_asyncio import AsyncIOMotorClient

HERE = os.path.dirname(__file__)
load_dotenv(os.path.join(HERE, "..", ".env"))
load_dotenv(os.path.join(HERE, "..", "..", "frontend", ".env"))
API = f"{os.environ['REACT_APP_BACKEND_URL'].rstrip('/')}/api"
TAG = f"TEST_PF{uuid.uuid4().hex[:6]}"
ZWILL = "a142a15d-3913-4c9c-820c-ed389613c8d9"
WIN = {"start": "2027-05-01T00:00:00Z", "end": "2027-05-31T23:59:59Z"}


def _db(fn):
    async def run():
        return await fn(AsyncIOMotorClient(os.environ["MONGO_URL"])[os.environ["DB_NAME"]])
    return asyncio.run(run())


@pytest.fixture(scope="module")
def c():
    r = requests.post(f"{API}/auth/login", json={"email": "qa.sa@theexchangealliance.org", "password": "QaSuper2026!x"}, timeout=30)
    assert r.status_code == 200, r.text
    h = {"Authorization": f"Bearer {r.json()['token']}"}
    me = r.json()["user"]["id"]
    staff = requests.get(f"{API}/sch/meta", headers=h, timeout=30).json()["staff"]
    other = next(s["id"] for s in staff if s["id"] != me)
    ctx = {"h": h, "me": me, "other": other, "ev": {}, "tasks": []}

    def mk(key, day, staff_ids, res_ids):
        body = {"title": f"{TAG} {key}", "event_type": "case_management", "start_time": f"2027-05-{day}T15:00:00Z",
                "end_time": f"2027-05-{day}T16:00:00Z", "assigned_staff_ids": staff_ids, "assigned_resident_ids": res_ids,
                "override": True, "confirm_warnings": True}
        rr = requests.post(f"{API}/sch/events", json=body, headers=h, timeout=30)
        assert rr.status_code == 201, rr.text
        d = rr.json()
        ctx["ev"][key] = (d.get("events") or [d])[0]["id"] if isinstance(d, dict) else d[0]["id"]

    mk("mine", "10", [me], [])
    mk("other", "11", [other], [])
    mk("res", "12", [], [ZWILL])
    mk("none", "13", [], [])
    for sid in (me, other):
        t = requests.post(f"{API}/sch/tasks", json={"title": f"{TAG} task", "date": "2027-05-10", "staff_ids": [sid]}, headers=h, timeout=30)
        assert t.status_code == 201, t.text
        ctx["tasks"].append((t.json().get("task") or t.json())["id"])
    yield ctx
    _db(lambda db: db.sch_events.delete_many({"title": {"$regex": f"^{TAG}"}}))
    _db(lambda db: db.sch_tasks.delete_many({"title": {"$regex": f"^{TAG}"}}))


def titles(c, **params):
    r = requests.get(f"{API}/sch/events", params={**WIN, **params}, headers=c["h"], timeout=30)
    assert r.status_code == 200, r.text
    return {e["title"].split(" ", 1)[1] for e in r.json()["events"] if e["title"].startswith(TAG)}


# events: single staff
def test_single_staff(c):
    assert titles(c, staff_id=c["me"]) == {"mine"}


# events: comma list of staff -> union
def test_multi_staff(c):
    assert titles(c, staff_id=f"{c['me']},{c['other']}") == {"mine", "other"}


# events: staff + resident -> OR
def test_staff_and_resident(c):
    assert titles(c, staff_id=c["me"], resident_id=ZWILL) == {"mine", "res"}


# events: resident list only
def test_resident_only(c):
    assert titles(c, resident_id=f"{ZWILL},nope") == {"res"}


# events: unknown ids -> empty
def test_unknown_ids(c):
    assert titles(c, staff_id="nope1,nope2") == set()
    assert titles(c, resident_id="nope") == set()


# events: no params -> all incl unassigned
def test_no_params(c):
    assert titles(c) == {"mine", "other", "res", "none"}


# events: empty string / trailing commas tolerated
def test_trailing_comma(c):
    assert titles(c, staff_id=f"{c['me']},") == {"mine"}


# tasks: comma list
def test_tasks_filter(c):
    def tt(**p):
        r = requests.get(f"{API}/sch/tasks", params={"start": "2027-05-01", "end": "2027-05-31", **p}, headers=c["h"], timeout=30)
        assert r.status_code == 200, r.text
        d = r.json()
        items = d.get("tasks", d) if isinstance(d, dict) else d
        return {t["id"] for t in items if t.get("title", "").startswith(TAG)}
    mine, oth = c["tasks"]
    assert tt(staff_id=c["me"]) == {mine}
    assert tt(staff_id=f"{c['me']},{c['other']}") == {mine, oth}
    assert tt(staff_id="nope") == set()
