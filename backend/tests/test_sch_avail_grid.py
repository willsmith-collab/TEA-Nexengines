"""Scheduler Availability card grid (/api/sch/availability-grid) + quick-book via POST /api/sch/events.
Seeds temporary test-avail-* residents/events in Mongo; self-cleaning."""
import asyncio
import os
import calendar
from datetime import datetime, timezone
from zoneinfo import ZoneInfo

import pytest
import requests
from dotenv import load_dotenv
from motor.motor_asyncio import AsyncIOMotorClient

HERE = os.path.dirname(__file__)
load_dotenv(os.path.join(HERE, "..", ".env"))
load_dotenv(os.path.join(HERE, "..", "..", "frontend", ".env"))
API = f"{os.environ['REACT_APP_BACKEND_URL'].rstrip('/')}/api"
NY = ZoneInfo("America/New_York")
P = "test-avail-"
HOUSED, UNHOUSED = f"{P}housed", f"{P}unhoused"
DAY = "2026-11-18"  # a Wednesday
WORK_EV = f"{P}work"
CREATED = []


def _db(fn):
    async def run():
        return await fn(AsyncIOMotorClient(os.environ["MONGO_URL"])[os.environ["DB_NAME"]])
    return asyncio.run(run())


def utc(h, m=0, day=DAY):
    y, mo, d = map(int, day.split("-"))
    return datetime(y, mo, d, h, m, tzinfo=NY).astimezone(timezone.utc).isoformat()


async def _seed(db):
    prop = (await db.re_properties.find_one({}, {"_id": 0, "id": 1}))["id"]
    now = datetime.now(timezone.utc).isoformat()
    await db.re_residents.insert_many([
        {"id": HOUSED, "first_name": "TEST_Avail", "last_name": "Housed", "status": "active", "housing": {"property_id": prop}, "created_at": now},
        {"id": UNHOUSED, "first_name": "TEST_Avail", "last_name": "Unhoused", "status": "active", "housing": {}, "created_at": now}])
    await db.sch_events.insert_one({"id": WORK_EV, "title": "TEST_work shift", "event_type": "work_shift", "category": "work", "status": "active",
                                    "assigned_resident_ids": [HOUSED], "assigned_staff_ids": [], "start_time": utc(9), "end_time": utc(11)})


async def _clean(db):
    await db.re_residents.delete_many({"id": {"$regex": f"^{P}"}})
    await db.sch_events.delete_many({"id": {"$regex": f"^{P}"}})
    await db.sch_events.delete_many({"assigned_resident_ids": {"$in": [HOUSED, UNHOUSED]}})


@pytest.fixture(scope="module")
def h():
    r = requests.post(f"{API}/auth/sign-in", json={"identifier": "qa.sa@theexchangealliance.org", "pin": "246810"}, timeout=30)
    assert r.status_code == 200, r.text
    _db(_clean)
    _db(_seed)
    yield {"Authorization": f"Bearer {r.json()['token']}"}
    for eid in CREATED:
        requests.post(f"{API}/sch/events/{eid}/cancel", json={"reason": "test cleanup"}, headers={"Authorization": f"Bearer {r.json()['token']}"}, timeout=30)
    _db(_clean)


def grid(h, view, date=DAY):
    r = requests.get(f"{API}/sch/availability-grid", params={"view": view, "date": date}, headers=h, timeout=60)
    assert r.status_code == 200, r.text
    return r.json()


def person(g, pid):
    return next(p for p in g["people"] if p["id"] == pid)


# Column shapes
def test_day_columns(h):
    g = grid(h, "day")
    assert g["view"] == "day" and g["date"] == DAY and g["slot_minutes"] == 30 and g["timezone"] == "America/New_York"
    assert len(g["columns"]) == 32
    assert g["columns"][0]["label"] == "6:00" and g["columns"][-1]["label"] == "9:30"
    assert all(len(p["cells"]) == 32 for p in g["people"])


def test_week_columns(h):
    g = grid(h, "week")
    assert len(g["columns"]) == 7 and g["columns"][0]["start"].startswith("2026-11-16")


def test_month_columns(h):
    g = grid(h, "month")
    assert len(g["columns"]) == calendar.monthrange(2026, 11)[1] == 30
    g2 = grid(h, "month", "2026-02-10")
    assert len(g2["columns"]) == 28


def test_invalid_inputs(h):
    assert requests.get(f"{API}/sch/availability-grid", params={"view": "year", "date": DAY}, headers=h, timeout=30).status_code == 422
    assert requests.get(f"{API}/sch/availability-grid", params={"view": "day", "date": "2026-13-45"}, headers=h, timeout=30).status_code == 422
    assert requests.get(f"{API}/sch/availability-grid", params={"view": "day", "date": DAY}, timeout=30).status_code in (401, 403)


# People + availability rules
def test_people_rules(h):
    g = grid(h, "day")
    kinds = {p["kind"] for p in g["people"]}
    assert kinds == {"resident", "staff"}
    un = person(g, UNHOUSED)
    assert un["on_property"] is False and not any(c["free"] for c in un["cells"])
    ho = person(g, HOUSED)
    assert ho["on_property"] is True
    # 9:00-11:00 is work → slots 6..9 booked + not free with W
    for i in range(6, 10):
        assert ho["cells"][i]["free"] is False and ho["cells"][i]["booked"][0]["work"] is True
    assert ho["cells"][5]["free"] is True and ho["cells"][10]["free"] is True
    assert all(p["on_property"] for p in g["people"] if p["kind"] == "staff")


def test_week_cell_partially_booked_still_free(h):
    g = grid(h, "week")
    ho = person(g, HOUSED)
    wed = ho["cells"][2]
    assert wed["free"] is True and len(wed["booked"]) == 1 and wed["booked"][0]["work"] is True


# Quick-book flow → grid updates; clash rejected
def test_quickbook_and_clash(h):
    sa = requests.get(f"{API}/auth/me", headers=h, timeout=30).json()
    sa_id = (sa.get("user") or sa)["id"]
    body = {"title": "TEST_Case management · Avail", "event_type": "case_management", "start_time": utc(14), "end_time": utc(14, 30),
            "assigned_resident_ids": [HOUSED], "assigned_staff_ids": [sa_id]}
    r = requests.post(f"{API}/sch/events", json=body, headers=h, timeout=30)
    assert r.status_code in (200, 201), r.text
    ev = r.json().get("event") or r.json()
    eid = ev.get("id") or (r.json().get("events") or [{}])[0].get("id")
    assert eid
    CREATED.append(eid)
    g = grid(h, "day")
    c = person(g, HOUSED)["cells"][16]  # 14:00
    assert c["free"] is False and len(c["booked"]) == 1 and c["booked"][0]["work"] is False
    s = person(g, sa_id)["cells"][16]
    assert s["free"] is False and len(s["booked"]) >= 1
    clash = requests.post(f"{API}/sch/events", json=body, headers=h, timeout=30)
    assert clash.status_code >= 400, clash.text
    # cancel → free again
    cr = requests.post(f"{API}/sch/events/{eid}/cancel", json={"reason": "test"}, headers=h, timeout=30)
    assert cr.status_code == 200, cr.text
    assert person(grid(h, "day"), HOUSED)["cells"][16]["free"] is True



# Badge count: cell.blocks = booked 30-min blocks (day 1 per slot; week/month = blocks that day)
def test_blocks_count(h):
    g = grid(h, "day")
    ho = person(g, HOUSED)
    assert all(ho["cells"][i]["blocks"] == 1 for i in range(6, 10))
    assert ho["cells"][5]["blocks"] == 0
    wk = person(grid(h, "week"), HOUSED)["cells"][2]
    assert wk["blocks"] == 4  # 9:00-11:00 work = 4 blocks
    mo = person(grid(h, "month"), HOUSED)["cells"][17]  # Nov 18
    assert mo["blocks"] == 4
    # add 2 more sessions (60 + 30 min) → week cell = 4+3
    sa = requests.get(f"{API}/auth/me", headers=h, timeout=30).json()
    sa_id = (sa.get("user") or sa)["id"]
    ids = []
    for s, e in ((utc(15), utc(16)), (utc(17), utc(17, 30))):
        r = requests.post(f"{API}/sch/events", json={"title": "TEST_blocks", "event_type": "case_management", "start_time": s, "end_time": e,
                                                     "assigned_resident_ids": [HOUSED], "assigned_staff_ids": [sa_id], "confirm_warnings": True}, headers=h, timeout=30)
        assert r.status_code in (200, 201), r.text
        ev = r.json().get("event") or r.json()
        ids.append(ev.get("id") or (r.json().get("events") or [{}])[0].get("id"))
    CREATED.extend(ids)
    assert person(grid(h, "week"), HOUSED)["cells"][2]["blocks"] == 7
    d = person(grid(h, "day"), HOUSED)
    assert d["cells"][18]["blocks"] == 1 and d["cells"][19]["blocks"] == 1 and d["cells"][22]["blocks"] == 1
    for eid in ids:
        requests.post(f"{API}/sch/events/{eid}/cancel", json={"reason": "test"}, headers=h, timeout=30)
