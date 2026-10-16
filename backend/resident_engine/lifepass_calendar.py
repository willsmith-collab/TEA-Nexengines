"""Life Pass app — calendar writes. Residents (portal token) add events and change only the ones they created; staff (Bearer) can change any
event on that resident's calendar. Every write goes through the Central Scheduler's own create/update/cancel, so its conflict rules apply;
from the app a clash is always blocked (no override) and returned as 409 with the clash details."""
from datetime import datetime, timedelta, timezone
from typing import Optional

from fastapi import APIRouter, Header, HTTPException
from pydantic import BaseModel, Field

from sch_engine.common import EVENT_TYPES
from sch_engine.events import CancelIn, EventIn
from sch_engine.events import build as build_sch_events

from .lp_common import caller, ep, resident_actor

EV = "sch_events"
ALIASES = {"appointment": "medical_appointment", "medical": "medical_appointment", "court": "court_date", "work": "partner_work_assignment",
           "shift": "partner_work_assignment", "personal": "recreation", "class": "optional_class", "volunteer": "community_service",
           "church": "spiritual_counseling", "fitness": "fitness", "other": "recreation"}


class CalIn(BaseModel):
    title: str = Field(min_length=1, max_length=160)
    start_time: str
    end_time: str
    event_type: Optional[str] = None
    location: str = ""
    notes: str = ""


class CalPatch(BaseModel):
    title: Optional[str] = None
    start_time: Optional[str] = None
    end_time: Optional[str] = None
    event_type: Optional[str] = None
    location: Optional[str] = None
    notes: Optional[str] = None


def _type(t: Optional[str]) -> str:
    t = (t or "personal").strip().lower()
    out = t if t in EVENT_TYPES else ALIASES.get(t)
    if not out:
        raise HTTPException(status_code=422, detail=f"Unknown event type '{t}'")
    return out


def _clash(e: HTTPException):
    """Scheduler clash → always a block from the app, with a readable message and the clashing events."""
    d = e.detail if isinstance(e.detail, dict) else {}
    if e.status_code == 409 and d.get("code") in ("hard_block", "warning"):
        items = d.get("blocks", []) + d.get("warnings", [])
        raise HTTPException(status_code=409, detail={"code": "conflict", "message": d["message"], "conflicts": items,
                                                     "can_override": False}) from e
    raise e


def build(db, get_user) -> APIRouter:
    r = APIRouter(prefix="/lp", tags=["life-pass-calendar"])
    sch = build_sch_events(db, get_user)
    create, update, cancel = ep(sch, "create"), ep(sch, "update"), ep(sch, "cancel")

    def _shape(ev: dict, kind: str, rid: str) -> dict:
        mine = ev.get("created_by_resident_id") == rid
        return {**ev, "created_by_resident": mine, "can_edit": kind == "staff" or mine}

    async def _who(kind: str, who: dict) -> dict:
        return resident_actor(who) if kind == "resident" else who

    async def _event(rid: str, eid: str, kind: str) -> dict:
        ev = await db[EV].find_one({"id": eid, "assigned_resident_ids": rid}, {"_id": 0})
        if not ev:
            raise HTTPException(status_code=404, detail="Event not found on this calendar")
        if ev["status"] != "active":
            raise HTTPException(status_code=409, detail=f"This event is already {ev['status']}")
        if kind == "resident" and ev.get("created_by_resident_id") != rid:
            raise HTTPException(status_code=403, detail="You can only change events you added yourself")
        return ev

    @r.get("/residents/{rid}/calendar-events")
    async def list_events(rid: str, days_back: int = 30, days_ahead: int = 60, token: Optional[str] = None,
                          authorization: Optional[str] = Header(None)):
        kind, _ = await caller(db, get_user, rid, token, authorization)
        lo = (datetime.now(timezone.utc) - timedelta(days=max(0, min(days_back, 365)))).isoformat()
        hi = (datetime.now(timezone.utc) + timedelta(days=max(0, min(days_ahead, 365)))).isoformat()
        rows = await db[EV].find({"assigned_resident_ids": rid, "start_time": {"$gte": lo, "$lte": hi}, "status": {"$ne": "cancelled"}},
                                 {"_id": 0}).sort("start_time", 1).to_list(1000)
        rows = [_shape(x, kind, rid) for x in rows]
        return {"events": rows, "rows": rows}

    @r.post("/residents/{rid}/calendar-events", status_code=201)
    async def add_event(rid: str, body: CalIn, token: Optional[str] = None, authorization: Optional[str] = Header(None)):
        kind, who = await caller(db, get_user, rid, token, authorization)
        ev_in = EventIn(title=body.title, event_type=_type(body.event_type), location=body.location, start_time=body.start_time,
                        end_time=body.end_time, assigned_resident_ids=[rid], notes=body.notes)
        try:
            out = await create(body=ev_in, user=await _who(kind, who))
        except HTTPException as e:
            _clash(e)
        ev = out["events"][0]
        stamp = {"source": "life_pass_app", "created_by_resident_id": rid if kind == "resident" else None}
        await db[EV].update_one({"id": ev["id"]}, {"$set": stamp})
        return {"ok": True, "event": _shape({**ev, **stamp}, kind, rid)}

    @r.patch("/residents/{rid}/calendar-events/{eid}")
    async def edit_event(rid: str, eid: str, body: CalPatch, token: Optional[str] = None, authorization: Optional[str] = Header(None)):
        kind, who = await caller(db, get_user, rid, token, authorization)
        ev = await _event(rid, eid, kind)
        p = body.model_dump(exclude_unset=True, exclude_none=True)
        if "title" in p and not p["title"].strip():
            raise HTTPException(status_code=422, detail="Title is required")
        ev_in = EventIn(title=p.get("title", ev["title"]), event_type=_type(p["event_type"]) if "event_type" in p else ev["event_type"],
                        location=p.get("location", ev.get("location") or ""), start_time=p.get("start_time", ev["start_time"]),
                        end_time=p.get("end_time", ev["end_time"]), max_capacity=ev.get("max_capacity"),
                        assigned_staff_ids=ev.get("assigned_staff_ids") or [], assigned_resident_ids=ev.get("assigned_resident_ids") or [rid],
                        partner_id=ev.get("partner_id"), is_mandatory=ev.get("is_mandatory", False), shared_program=ev.get("shared_program", False),
                        visibility=ev.get("visibility") or "internal", notes=p.get("notes", ev.get("notes") or ""), apply_to="this")
        try:
            out = await update(eid=eid, body=ev_in, user=await _who(kind, who))
        except HTTPException as e:
            _clash(e)
        return {"ok": True, "event": _shape(out["events"][0], kind, rid)}

    @r.delete("/residents/{rid}/calendar-events/{eid}")
    async def remove_event(rid: str, eid: str, token: Optional[str] = None, authorization: Optional[str] = Header(None)):
        kind, who = await caller(db, get_user, rid, token, authorization)
        await _event(rid, eid, kind)
        out = await cancel(eid=eid, body=CancelIn(reason="Removed from the Life Pass app"), user=await _who(kind, who))
        return {"ok": True, "event": out["events"][0]}

    return r
