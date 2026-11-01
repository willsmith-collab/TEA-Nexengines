"""Availability card grid (/api/sch/availability-grid): everyone down the side, 30-minute slots (day) or days (week / month) across.
Free = on property (resident housed per their PACT Life Pass file; staff always) and no work shift or other active booking in that time."""
from datetime import date, datetime, timedelta, timezone

from fastapi import APIRouter, Depends, HTTPException, Query

from .common import C, TZ
from .logic import LOCAL, overlaps

DAY_START, DAY_END, SLOT = 6, 22, 30


def _cols(view: str, d: date) -> list:
    if view == "day":
        t, out = datetime(d.year, d.month, d.day, DAY_START, tzinfo=LOCAL), []
        while t.hour < DAY_END:
            out.append((t.strftime("%-I:%M"), t, t + timedelta(minutes=SLOT)))
            t += timedelta(minutes=SLOT)
        return out
    if view == "week":
        first = d - timedelta(days=d.weekday())
        days = [first + timedelta(days=i) for i in range(7)]
    else:
        first = d.replace(day=1)
        nxt = (first + timedelta(days=32)).replace(day=1)
        days = [first + timedelta(days=i) for i in range((nxt - first).days)]
    return [(x.strftime("%a %-d"), datetime(x.year, x.month, x.day, DAY_START, tzinfo=LOCAL), datetime(x.year, x.month, x.day, DAY_END, tzinfo=LOCAL)) for x in days]


def _free_in(s: datetime, e: datetime, busy: list) -> bool:
    """True if at least one 30-minute slot between s and e is clear."""
    t = s
    while t < e:
        a, b = t.astimezone(timezone.utc).isoformat(), (t + timedelta(minutes=SLOT)).astimezone(timezone.utc).isoformat()
        if not any(overlaps(a, b, x["start_time"], x["end_time"]) for x in busy):
            return True
        t += timedelta(minutes=SLOT)
    return False


def _blocks(s: datetime, e: datetime, busy: list) -> int:
    """How many 30-minute blocks between s and e are booked."""
    n, t = 0, s
    while t < e:
        a, b = t.astimezone(timezone.utc).isoformat(), (t + timedelta(minutes=SLOT)).astimezone(timezone.utc).isoformat()
        n += any(overlaps(a, b, x["start_time"], x["end_time"]) for x in busy)
        t += timedelta(minutes=SLOT)
    return n



def build(db, get_user) -> APIRouter:
    r = APIRouter()

    @r.get("/availability-grid")
    async def grid(view: str = "day", date_: str = Query("", alias="date"), user=Depends(get_user)):
        from resident_engine.access import resident_scope  # noqa: PLC0415
        if view not in ("day", "week", "month"):
            raise HTTPException(status_code=422, detail="view must be day, week or month")
        try:
            d = date.fromisoformat(date_[:10]) if date_ else datetime.now(LOCAL).date()
        except ValueError as e:
            raise HTTPException(status_code=422, detail="date must be YYYY-MM-DD") from e
        cols = _cols(view, d)
        lo, hi = cols[0][1].astimezone(timezone.utc).isoformat(), cols[-1][2].astimezone(timezone.utc).isoformat()
        res = await db.re_residents.find({"status": {"$in": ["active", "on_leave"]}, **resident_scope(user)},
                                         {"_id": 0, "id": 1, "first_name": 1, "last_name": 1, "preferred_name": 1, "housing": 1, "status": 1}).to_list(2000)
        staff = await db.users.find({"role": {"$ne": "partner_user"}, "is_active": {"$ne": False}, "status": {"$nin": ["inactive", "disabled"]}}, {"_id": 0, "id": 1, "name": 1, "email": 1}).to_list(2000)
        evs = await db[C["events"]].find({"status": "active", "start_time": {"$lt": hi}, "end_time": {"$gt": lo}},
                                         {"_id": 0, "id": 1, "title": 1, "event_type": 1, "category": 1, "start_time": 1, "end_time": 1,
                                          "assigned_resident_ids": 1, "assigned_staff_ids": 1}).to_list(10000)
        people = [{"id": x["id"], "kind": "resident", "name": f"{x.get('preferred_name') or x.get('first_name', '')} {x.get('last_name', '')}".strip(),
                   "on_property": bool((x.get("housing") or {}).get("property_id")) and x.get("status") == "active"} for x in res]
        people.sort(key=lambda p: p["name"].lower())
        people += sorted([{"id": x["id"], "kind": "staff", "name": x.get("name") or x["email"], "on_property": True} for x in staff], key=lambda p: p["name"].lower())
        now = datetime.now(timezone.utc)
        for p in people:
            key = "assigned_resident_ids" if p["kind"] == "resident" else "assigned_staff_ids"
            mine = [e for e in evs if p["id"] in (e.get(key) or [])]
            p["cells"] = []
            for _, s, e in cols:
                a, b = s.astimezone(timezone.utc).isoformat(), e.astimezone(timezone.utc).isoformat()
                booked = [{"title": x["title"], "work": x.get("category") == "work", "start_time": x["start_time"]} for x in mine if overlaps(a, b, x["start_time"], x["end_time"])]
                p["cells"].append({"free": p["on_property"] and e > now and _free_in(max(s, now.astimezone(LOCAL).replace(second=0, microsecond=0)) if s < now else s, e, mine), "booked": booked,
                                   "blocks": _blocks(s, e, mine) if booked else 0})
        return {"view": view, "date": d.isoformat(), "timezone": TZ, "slot_minutes": SLOT if view == "day" else None,
                "columns": [{"label": lbl, "start": s.isoformat(), "end": e.isoformat()} for lbl, s, e in cols], "people": people}

    return r
