"""Life Pass app — staff tools (Bearer): resident list/profile, case notes, demerits, incidents, work schedule. Each write runs the web Admin OS's
own route (same permissions, validation and conduct record); work schedule = the resident's work-category events in the Central Scheduler."""
from datetime import date, datetime, timedelta
from typing import List, Optional
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field

from sch_engine.common import CATEGORIES, EVENT_TYPES

from . import case_notes, conduct, residents, sanctuary
from .common import C
from .lp_common import ep, token_resident

TZ = ZoneInfo("America/New_York")
WORK_TYPES = [k for k, (_, cat) in EVENT_TYPES.items() if cat == "work"]


class NoteAppIn(BaseModel):
    body: str
    category: str = "general"


class DemeritAppIn(BaseModel):
    infraction_label: str
    points: int = Field(..., ge=1, le=25)
    tier_label: str = ""
    notes: str = ""
    incident_at: Optional[str] = None
    signature_status: str = "pending"


class IncidentAppIn(BaseModel):
    property_id: Optional[str] = None
    resident_ids: List[str] = []
    incident_date: Optional[str] = None
    incident_type: str
    description: str
    action_taken: str = ""


class ResolveIn(BaseModel):
    note: str = ""
    resolution_notes: str = ""


def _week(week_start: Optional[str]) -> date:
    try:
        d = date.fromisoformat(week_start[:10]) if week_start else datetime.now(TZ).date()
    except ValueError as e:
        raise HTTPException(status_code=422, detail="week_start must be YYYY-MM-DD") from e
    return d - timedelta(days=d.weekday())


def build(db, get_user, send_sms=None) -> APIRouter:
    r = APIRouter(prefix="/lp", tags=["life-pass-staff"])
    res_r, notes_r, cond_r = residents.build(db, get_user), case_notes.build(db, get_user), conduct.build(db, get_user)
    san_r = sanctuary.build(db, get_user, send_sms)
    list_residents, get_resident = ep(res_r, "list_residents"), ep(res_r, "get_resident")
    list_notes, create_note, update_note, archive_note = (ep(notes_r, n) for n in ("list_notes", "create_note", "update_note", "archive_note"))
    conduct_for, record = ep(cond_r, "resident_conduct"), ep(cond_r, "record")
    list_inc, file_incident, resolve = ep(san_r, "list_inc"), ep(san_r, "file_incident"), ep(san_r, "resolve")

    async def _note_of(rid: str, nid: str):
        if not await db[C["case_notes"]].find_one({"id": nid, "resident_id": rid}, {"_id": 1}):
            raise HTTPException(status_code=404, detail="Note not found for this resident")

    @r.get("/residents")
    async def staff_residents(status: str = Query("active"), q: str = "", user=Depends(get_user)):
        return await list_residents(status=status, q=q, user=user)

    @r.get("/residents/{rid}")
    async def staff_resident(rid: str, user=Depends(get_user)):
        return await get_resident(resident_id=rid, user=user)

    @r.get("/residents/{rid}/notes")
    async def notes(rid: str, category: Optional[str] = None, user=Depends(get_user)):
        return await list_notes(resident_id=rid, category=category, include_archived=False, user=user)

    @r.post("/residents/{rid}/notes", status_code=201)
    async def add_note(rid: str, body: NoteAppIn, user=Depends(get_user)):
        return await create_note(body=case_notes.NoteIn(resident_id=rid, body=body.body, category=body.category), user=user)

    @r.patch("/residents/{rid}/notes/{nid}")
    async def edit_note(rid: str, nid: str, body: case_notes.NotePatch, user=Depends(get_user)):
        await _note_of(rid, nid)
        return await update_note(note_id=nid, body=body, user=user)

    @r.delete("/residents/{rid}/notes/{nid}")
    async def remove_note(rid: str, nid: str, reason: str = "Removed from the Life Pass app", user=Depends(get_user)):
        await _note_of(rid, nid)
        return await archive_note(note_id=nid, body=case_notes.ArchiveIn(reason=reason), user=user)

    @r.get("/demerits/catalog")
    async def catalog(user=Depends(get_user)):  # noqa: ARG001
        rows = await db[C["conduct_ledger"]].aggregate([
            {"$match": {"voided": {"$ne": True}, "infraction_label": {"$nin": [None, ""]}}},
            {"$group": {"_id": "$infraction_label", "points": {"$max": "$points"}, "tier_label": {"$last": "$tier_label"}, "used": {"$sum": 1}}},
            {"$sort": {"used": -1}}, {"$limit": 200}]).to_list(200)
        items = [{"infraction_label": x["_id"], "points": min(x["points"], 25), "legacy_points": x["points"], "tier_label": x.get("tier_label") or "", "times_used": x["used"]} for x in rows]
        return {"catalog": items, "rows": items, "max_points": 25}

    @r.get("/residents/{rid}/demerits")
    async def demerits(rid: str, user=Depends(get_user)):
        return await conduct_for(rid=rid, user=user)

    @r.post("/residents/{rid}/demerits", status_code=201)
    async def add_demerit(rid: str, body: DemeritAppIn, user=Depends(get_user)):
        d = conduct.DemeritIn(resident_id=rid, incident_at=body.incident_at or datetime.now(TZ).isoformat(), infraction_label=body.infraction_label,
                              tier_label=body.tier_label, points=body.points, notes=body.notes, signature_status=body.signature_status)
        return await record(body=d, user=user)

    @r.get("/sanctuary/incidents")
    async def incidents(status: Optional[str] = None, user=Depends(get_user)):
        return await list_inc(status=status, user=user)

    @r.post("/sanctuary/incidents", status_code=201)
    async def add_incident(body: IncidentAppIn, user=Depends(get_user)):
        pid = body.property_id
        if not pid and body.resident_ids:
            first = await db[C["residents"]].find_one({"id": body.resident_ids[0]}, {"_id": 0, "housing": 1}) or {}
            pid = (first.get("housing") or {}).get("property_id")
        if not pid:
            raise HTTPException(status_code=422, detail="Pick the property where this happened")
        return await file_incident(body=sanctuary.IncidentIn(property_id=pid, resident_ids=body.resident_ids, incident_type=body.incident_type,
                                                             incident_date=body.incident_date or datetime.now(TZ).date().isoformat(),
                                                             description=body.description, action_taken=body.action_taken), user=user)

    @r.api_route("/sanctuary/incidents/{iid}/resolve", methods=["POST", "PATCH"])
    async def resolve_incident(iid: str, body: ResolveIn, user=Depends(get_user)):
        return await resolve(iid=iid, body=sanctuary.NoteIn(note=body.note or body.resolution_notes), user=user)

    async def _schedule(rid: str, week_start: Optional[str]) -> dict:
        start = _week(week_start)
        lo = datetime.combine(start, datetime.min.time(), TZ).astimezone(ZoneInfo("UTC")).isoformat()
        hi = datetime.combine(start + timedelta(days=7), datetime.min.time(), TZ).astimezone(ZoneInfo("UTC")).isoformat()
        rows = await db["sch_events"].find({"assigned_resident_ids": rid, "category": "work", "status": "active",
                                            "start_time": {"$gte": lo, "$lt": hi}}, {"_id": 0}).sort("start_time", 1).to_list(500)
        days = []
        for i in range(7):
            d = start + timedelta(days=i)
            shifts = [x for x in rows if datetime.fromisoformat(x["start_time"]).astimezone(TZ).date() == d]
            hrs = sum((datetime.fromisoformat(x["end_time"]) - datetime.fromisoformat(x["start_time"])).total_seconds() / 3600 for x in shifts)
            days.append({"date": d.isoformat(), "day": d.strftime("%A"), "shifts": shifts, "hours": round(hrs, 2)})
        return {"resident_id": rid, "week_start": start.isoformat(), "days": days, "total_hours": round(sum(x["hours"] for x in days), 2),
                "work_types": {k: EVENT_TYPES[k][0] for k in WORK_TYPES}, "category_label": CATEGORIES["work"]}

    @r.get("/schedules/employment/{rid}")
    async def work_schedule(rid: str, week_start: Optional[str] = None, user=Depends(get_user)):  # noqa: ARG001
        if not await db[C["residents"]].find_one({"id": rid}, {"_id": 1}):
            raise HTTPException(status_code=404, detail="Resident not found")
        return await _schedule(rid, week_start)

    @r.get("/portal/work-schedule")
    async def my_schedule(week_start: Optional[str] = None, token: Optional[str] = None):
        res = await token_resident(db, token)
        return await _schedule(res["id"], week_start)

    return r
