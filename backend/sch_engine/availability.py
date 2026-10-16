"""Group availability (/api/sch/availability): who is busy when, for a set of residents/staff on one day, in 30-minute slots (America/New_York)."""
from datetime import date, datetime, timedelta, timezone
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException

from .common import C, TZ
from .logic import LOCAL, overlaps

DAY_START, DAY_END, SLOT_MIN = 6, 22, 30


def _ids(raw: Optional[str]) -> list:
    return list(dict.fromkeys(x.strip() for x in (raw or "").split(",") if x.strip()))[:200]


async def availability(db, day: str, resident_ids: list, staff_ids: list, exclude_event_id: Optional[str] = None) -> dict:
    try:
        d = date.fromisoformat(day[:10])
    except ValueError as e:
        raise HTTPException(status_code=422, detail="date must be YYYY-MM-DD") from e
    lo = datetime(d.year, d.month, d.day, tzinfo=LOCAL).astimezone(timezone.utc).isoformat()
    hi = (datetime(d.year, d.month, d.day, tzinfo=LOCAL) + timedelta(days=1)).astimezone(timezone.utc).isoformat()
    flt = {"status": "active", "start_time": {"$lt": hi}, "end_time": {"$gt": lo},
           "$or": ([{"assigned_resident_ids": {"$in": resident_ids}}] if resident_ids else []) + ([{"assigned_staff_ids": {"$in": staff_ids}}] if staff_ids else [])}
    if exclude_event_id:
        flt["id"] = {"$ne": exclude_event_id}
    events = await db[C["events"]].find(flt, {"_id": 0, "id": 1, "title": 1, "start_time": 1, "end_time": 1, "location": 1,
                                             "assigned_resident_ids": 1, "assigned_staff_ids": 1}).sort("start_time", 1).to_list(2000) if resident_ids or staff_ids else []
    res = {x["id"]: f"{x.get('preferred_name') or x.get('first_name', '')} {x.get('last_name', '')}".strip()
           async for x in db.re_residents.find({"id": {"$in": resident_ids}}, {"_id": 0, "id": 1, "first_name": 1, "last_name": 1, "preferred_name": 1})}
    staff = {x["id"]: x.get("name") or x.get("email") async for x in db.users.find({"id": {"$in": staff_ids}}, {"_id": 0, "id": 1, "name": 1, "email": 1})}
    people = [{"id": i, "name": res.get(i, "Unknown resident"), "kind": "resident"} for i in resident_ids] + \
             [{"id": i, "name": staff.get(i, "Unknown staff"), "kind": "staff"} for i in staff_ids]
    for p in people:
        key = "assigned_resident_ids" if p["kind"] == "resident" else "assigned_staff_ids"
        p["busy"] = [{"event_id": e["id"], "title": e["title"], "start_time": e["start_time"], "end_time": e["end_time"], "location": e.get("location")}
                     for e in events if p["id"] in (e.get(key) or [])]
    slots, t = [], datetime(d.year, d.month, d.day, DAY_START, tzinfo=LOCAL)
    while t.hour < DAY_END:
        s, e = t.astimezone(timezone.utc).isoformat(), (t + timedelta(minutes=SLOT_MIN)).astimezone(timezone.utc).isoformat()
        busy = [p["id"] for p in people if any(overlaps(s, e, b["start_time"], b["end_time"]) for b in p["busy"])]
        slots.append({"start_time": s, "end_time": e, "busy_ids": busy, "free": not busy})
        t += timedelta(minutes=SLOT_MIN)
    return {"date": d.isoformat(), "timezone": TZ, "slot_minutes": SLOT_MIN, "people": people, "slots": slots}


def build(db, get_user) -> APIRouter:
    r = APIRouter()

    @r.get("/availability")
    async def group_availability(date: str, resident_ids: str = "", staff_ids: str = "", exclude_event_id: Optional[str] = None, _=Depends(get_user)):
        return await availability(db, date, _ids(resident_ids), _ids(staff_ids), exclude_event_id)

    return r
