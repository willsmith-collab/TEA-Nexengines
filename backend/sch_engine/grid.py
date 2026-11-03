"""Resident schedule grid (/api/sch/residents-picker, /api/sch/resident-grid): one server-side, permission-filtered, read-only merge of work
shifts (resident_employment_schedules), calendar items (resident_calendar_events) and sch_events for many residents. Eastern time everywhere."""
from datetime import date, datetime, timedelta, timezone
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Depends, HTTPException, Query

ET = ZoneInfo("America/New_York")
DAYS = ("mon", "tue", "wed", "thu", "fri", "sat", "sun")
MAX_RESIDENTS = 60


def _name(r: dict) -> str:
    return f"{r.get('preferred_name') or r.get('first_name', '')} {r.get('last_name', '')}".strip()


def _et(v) -> datetime:
    d = datetime.fromisoformat(str(v).replace("Z", "+00:00"))
    return (d.replace(tzinfo=ET) if d.tzinfo is None else d).astimezone(ET)


def _scope(user: dict) -> dict:
    ids = user.get("allowed_resident_ids")
    return {} if ids is None else {"id": {"$in": ids}}


def build(db, get_user) -> APIRouter:
    r = APIRouter(prefix="/sch", tags=["scheduler-grid"])

    async def _active(user: dict, ids=None) -> list:
        q = {"status": "active", **_scope(user)}
        if ids is not None:
            q = {"$and": [q, {"id": {"$in": ids}}]}
        return await db.re_residents.find(q, {"_id": 0, "id": 1, "first_name": 1, "last_name": 1, "preferred_name": 1, "housing": 1,
                                              "case_manager": 1, "case_manager_id": 1, "current_phase": 1}).to_list(3000)

    @r.get("/residents-picker")
    async def picker(user=Depends(get_user)):
        if user.get("role") == "resident":
            raise HTTPException(status_code=403, detail="Staff only")
        res = await _active(user)
        props = {p["id"]: p.get("name") or p["id"] async for p in db.re_properties.find({}, {"_id": 0, "id": 1, "name": 1})}
        cm_ids = list({x["case_manager_id"] for x in res if x.get("case_manager_id")})
        cm_names = {u["id"]: u.get("name") or u.get("email") async for u in db.users.find({"id": {"$in": cm_ids}}, {"_id": 0, "id": 1, "name": 1, "email": 1})}
        rows, houses, cms, phases = [], {}, {}, {}
        for x in sorted(res, key=lambda y: _name(y).lower()):
            pid = (x.get("housing") or {}).get("property_id")
            cm = x.get("case_manager") or {}
            row = {"id": x["id"], "name": _name(x), "house": props.get(pid, "No house") if pid else "No house", "phase": x.get("current_phase") or "I",
                   "case_manager": cm_names.get(x.get("case_manager_id")) or cm.get("name") or cm.get("email") or "No case manager"}
            rows.append(row)
            houses.setdefault(row["house"], []).append(x["id"])
            cms.setdefault(row["case_manager"], []).append(x["id"])
            phases.setdefault(f"Phase {row['phase']}", []).append(x["id"])
        grp = lambda d, kind: [{"key": f"{kind}:{k}", "kind": kind, "label": k, "ids": v} for k, v in sorted(d.items())]  # noqa: E731
        return {"residents": rows, "groups": grp(houses, "house") + grp(cms, "case_manager") + grp(phases, "phase")}

    @r.get("/resident-grid")
    async def grid(resident_ids: str = Query(...), start: str = Query(...), end: str = Query(...), user=Depends(get_user)):
        if user.get("role") == "resident":
            raise HTTPException(status_code=403, detail="Staff only")
        ids = list(dict.fromkeys(x for x in resident_ids.split(",") if x))
        if len(ids) > MAX_RESIDENTS:
            raise HTTPException(status_code=422, detail=f"Pick up to {MAX_RESIDENTS} residents at a time")
        allowed = user.get("allowed_resident_ids")
        if allowed is not None and any(i not in allowed for i in ids):
            raise HTTPException(status_code=403, detail="You can only view residents assigned to you")
        try:
            d0, d1 = date.fromisoformat(start), date.fromisoformat(end)
        except ValueError:
            raise HTTPException(status_code=422, detail="start and end must be YYYY-MM-DD") from None
        if (d1 - d0).days > 31 or d1 < d0:
            raise HTTPException(status_code=422, detail="Date range must be 0–31 days")
        lo = datetime(d0.year, d0.month, d0.day, tzinfo=ET)
        hi = datetime(d1.year, d1.month, d1.day, tzinfo=ET) + timedelta(days=1)
        res = {x["id"]: x for x in await _active(user, ids)}
        keep = [i for i in ids if i in res]
        items = {i: [] for i in keep}

        weeks = [(d0 - timedelta(days=d0.weekday()) + timedelta(weeks=k)).isoformat() for k in range(((d1 - d0).days // 7) + 2)]
        conf = {}
        async for c in db.resident_schedule_confirmations.find({"resident_id": {"$in": keep}, "entity_kind": "esb_shift_day",
                                                                 "shift_start_at": {"$gte": (lo - timedelta(days=1)).replace(tzinfo=None).isoformat(), "$lt": hi.replace(tzinfo=None).isoformat()}},
                                                                {"_id": 0, "resident_id": 1, "shift_start_at": 1, "status": 1}):
            conf[(c["resident_id"], str(c["shift_start_at"])[:16])] = c["status"]
        async for s in db.resident_employment_schedules.find({"resident_id": {"$in": keep}, "week_identifier": {"$in": weeks}}, {"_id": 0}):
            mon = date.fromisoformat(s["week_identifier"])
            for k, dk in enumerate(DAYS):
                t = (s.get("weekly_template") or {}).get(dk) or {}
                if not t.get("scheduled") or not t.get("start_time") or not t.get("end_time"):
                    continue
                day = mon + timedelta(days=k)
                a = datetime.fromisoformat(f"{day.isoformat()}T{t['start_time']}").replace(tzinfo=ET)
                b = datetime.fromisoformat(f"{day.isoformat()}T{t['end_time']}").replace(tzinfo=ET)
                if b <= a:
                    b += timedelta(days=1)
                if b <= lo or a >= hi:
                    continue
                st = conf.get((s["resident_id"], a.replace(tzinfo=None).isoformat()[:16]))
                items[s["resident_id"]].append({"source": "work", "id": f"{s['id']}::{dk}", "title": "Work shift", "start": a.isoformat(), "end": b.isoformat(),
                                                "unconfirmed": st is not None and st != "confirmed", "confirmation": st})
        imported = set(await db.sch_events.distinct("legacy.source_id", {"legacy_import": True, "legacy.collection": "resident_calendar_events"}))
        async for c in db.resident_calendar_events.find({"resident_id": {"$in": keep}, "deleted_at": None,
                                                          "start_at": {"$lt": hi.replace(tzinfo=None).isoformat()}, "end_at": {"$gt": lo.replace(tzinfo=None).isoformat()}},
                                                         {"_id": 0, "id": 1, "resident_id": 1, "title": 1, "start_at": 1, "end_at": 1, "category": 1}):
            if c["id"] in imported:
                continue  # already copied into sch_events — show it once, as the event
            items[c["resident_id"]].append({"source": "calendar", "id": c["id"], "title": c.get("title") or "Calendar item",
                                            "start": _et(c["start_at"]).isoformat(), "end": _et(c["end_at"]).isoformat(), "category": c.get("category")})
        async for e in db.sch_events.find({"assigned_resident_ids": {"$in": keep}, "status": {"$in": ["active", "completed"]},
                                           "start_time": {"$lt": hi.astimezone(timezone.utc).isoformat()}, "end_time": {"$gt": lo.astimezone(timezone.utc).isoformat()}},
                                          {"_id": 0, "id": 1, "title": 1, "start_time": 1, "end_time": 1, "event_type": 1, "category": 1, "assigned_resident_ids": 1, "status": 1}):
            for rid in e["assigned_resident_ids"]:
                if rid in items:
                    items[rid].append({"source": "event", "id": e["id"], "title": e.get("title") or e.get("event_type"), "start": _et(e["start_time"]).isoformat(),
                                       "end": _et(e["end_time"]).isoformat(), "event_type": e.get("event_type"), "category": e.get("category"), "status": e["status"]})
        async for t in db.cv_timesheets.find({"resident_id": {"$in": keep}, "status": {"$ne": "returned"}, "week_start": {"$in": weeks}}, {"_id": 0}):
            for d in t["days"]:
                a = datetime.fromisoformat(f"{d['date']}T09:00").replace(tzinfo=ET)  # vendors log hours, not clock times: shown from 9 AM
                if lo <= a < hi:
                    items[t["resident_id"]].append({"source": "vendor", "id": f"{t['id']}::{d['date']}", "title": f"{d['hours']:g} h · {t.get('company') or t.get('vendor_name')}",
                                                    "start": a.isoformat(), "end": (a + timedelta(hours=d["hours"])).isoformat(), "hours": d["hours"], "status": t["status"]})
        out = []
        for rid in keep:
            row = sorted(items[rid], key=lambda x: x["start"])
            for a in row:
                a["conflict"] = a["source"] != "vendor" and any(b is not a and b["source"] != "vendor" and _et(b["start"]) < _et(a["end"]) and _et(a["start"]) < _et(b["end"]) for b in row)
            out.append({"resident_id": rid, "name": _name(res[rid]), "items": row})
        return {"start": start, "end": end, "tz": "America/New_York", "residents": out, "dropped": [i for i in ids if i not in res]}

    return r
