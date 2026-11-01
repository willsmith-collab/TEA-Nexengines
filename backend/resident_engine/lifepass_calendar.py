"""PACT Life Pass app — calendar writes. Residents (portal token) add events and change only the ones they created; staff (Bearer) can change any
event on that resident's calendar. Every write goes through the Central Scheduler's own create/update/cancel, so its conflict rules apply;
from the app a clash is always blocked (no override) and returned as 409 with the clash details."""
from datetime import date, datetime, timedelta, timezone
from zoneinfo import ZoneInfo
from typing import Optional

from fastapi import APIRouter, Depends, Header, HTTPException
from pydantic import BaseModel, Field

from sch_engine.availability import availability
from sch_engine.common import EVENT_TYPES
from sch_engine.events import CancelIn, EventIn
from sch_engine.events import build as build_sch_events
from sch_engine.tasks import MoveIn, NoteIn, TaskIn

from .lp_common import caller, ep, resident_actor, token_resident

EV = "sch_events"
ALIASES = {"appointment": "medical_appointment", "medical": "medical_appointment", "court": "court_date", "work": "partner_work_assignment",
           "shift": "partner_work_assignment", "personal": "recreation", "class": "optional_class", "volunteer": "community_service",
           "church": "spiritual_counseling", "meeting": "house_meeting", "group": "house_meeting", "fitness": "fitness", "other": "recreation"}


class CalIn(BaseModel):
    title: str = Field(min_length=1, max_length=160)
    start_time: str
    end_time: str
    event_type: Optional[str] = None
    location: str = ""
    notes: str = ""


class GroupIn(CalIn):
    resident_ids: list[str] = Field(default_factory=list, max_length=200)
    staff_ids: list[str] = Field(default_factory=list, max_length=50)
    max_capacity: Optional[int] = Field(default=None, ge=1)


class ShiftDay(BaseModel):
    date: str = Field(pattern=r"^\d{4}-\d{2}-\d{2}$")
    start: str = Field(pattern=r"^([01]\d|2[0-3]):[0-5]\d$")
    end: str = Field(pattern=r"^([01]\d|2[0-3]):[0-5]\d$")
    title: str = Field(default="Work shift", max_length=120)


class WorkWeekIn(BaseModel):
    week_start: str
    days: list[ShiftDay] = Field(default_factory=list, max_length=7)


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
    create, update, cancel, meta = ep(sch, "create"), ep(sch, "update"), ep(sch, "cancel"), ep(sch, "meta")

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

    # ── Staff: group meetings (several residents / staff in one event) ──
    @r.get("/calendar/people")
    async def people(user=Depends(get_user)):
        m = await meta(_=user)
        ids = user.get("allowed_resident_ids")
        return {"residents": m["residents"] if ids is None else [x for x in m["residents"] if x.get("id") in ids], "staff": m["staff"], "event_types": {k: v["label"] for k, v in m["event_types"].items()},
                "aliases": sorted(ALIASES)}

    @r.get("/calendar/availability")
    async def group_availability(date: str, resident_ids: str = "", staff_ids: str = "", exclude_event_id: Optional[str] = None,
                                 user=Depends(get_user)):  # noqa: ARG001
        split = lambda raw: list(dict.fromkeys(x.strip() for x in raw.split(",") if x.strip()))[:200]  # noqa: E731
        return await availability(db, date, split(resident_ids), split(staff_ids), exclude_event_id)

    @r.post("/calendar/group-events", status_code=201)
    async def add_group_event(body: GroupIn, user=Depends(get_user)):
        if not body.resident_ids and not body.staff_ids:
            raise HTTPException(status_code=422, detail="Pick at least one person for the meeting")
        ev_in = EventIn(title=body.title, event_type=_type(body.event_type or "house_meeting"), location=body.location, start_time=body.start_time,
                        end_time=body.end_time, assigned_resident_ids=body.resident_ids, assigned_staff_ids=body.staff_ids,
                        max_capacity=body.max_capacity, notes=body.notes)
        try:
            out = await create(body=ev_in, user=user)
        except HTTPException as e:
            _clash(e)
        ev = out["events"][0]
        await db[EV].update_one({"id": ev["id"]}, {"$set": {"source": "life_pass_app", "created_by_resident_id": None}})
        return {"ok": True, "event": {**ev, "source": "life_pass_app", "can_edit": True}}

    # ── Staff: day tasks (to-dos on a day, no time) — same rules as the web Scheduler ──
    t_list, t_create, t_move, t_done, t_miss, t_reopen = (ep(sch, n) for n in ("tasks", "create_task", "move_task", "done_task", "miss_task", "reopen_task"))

    @r.get("/calendar/tasks")
    async def lp_tasks(start: str, end: Optional[str] = None, mine: bool = False, user=Depends(get_user)):
        return await t_list(start=start, end=end or start, staff_id=user["id"] if mine else None, partner_id=None, include_overdue=True, _=user)

    @r.post("/calendar/tasks", status_code=201)
    async def lp_add_task(body: TaskIn, user=Depends(get_user)):
        return await t_create(body=body, user=user)

    @r.post("/calendar/tasks/{tid}/move")
    async def lp_move_task(tid: str, body: MoveIn, user=Depends(get_user)):
        return await t_move(tid=tid, body=body, user=user)

    @r.post("/calendar/tasks/{tid}/done")
    async def lp_done_task(tid: str, body: Optional[NoteIn] = None, user=Depends(get_user)):
        return await t_done(tid=tid, body=body, user=user)

    @r.post("/calendar/tasks/{tid}/missed")
    async def lp_miss_task(tid: str, body: Optional[NoteIn] = None, user=Depends(get_user)):
        return await t_miss(tid=tid, body=body, user=user)

    @r.post("/calendar/tasks/{tid}/reopen")
    async def lp_reopen_task(tid: str, user=Depends(get_user)):
        return await t_reopen(tid=tid, user=user)

    # ── Resident: whole work week in one save (one shift per day; days left out are cleared) ──
    @r.put("/portal/work-schedule")
    async def save_work_week(body: WorkWeekIn, token: Optional[str] = None):
        res = await token_resident(db, token)
        return await _save_week(res["id"], resident_actor(res), body, by_resident=True)

    @r.put("/residents/{rid}/work-schedule")
    async def staff_save_work_week(rid: str, body: WorkWeekIn, user=Depends(get_user)):
        """Staff set the resident's whole next week (e.g. in a sit-down session). Replaces that week's work shifts."""
        if not await db.re_residents.find_one({"id": rid}, {"_id": 1}):
            raise HTTPException(status_code=404, detail="Resident not found")
        return await _save_week(rid, user, body, by_resident=False)

    async def _save_week(rid: str, who: dict, body: WorkWeekIn, by_resident: bool):
        tz = ZoneInfo("America/New_York")
        try:
            start = date.fromisoformat(body.week_start[:10])
        except ValueError as e:
            raise HTTPException(status_code=422, detail="week_start must be YYYY-MM-DD") from e
        start -= timedelta(days=start.weekday())
        week = [(start + timedelta(days=i)).isoformat() for i in range(7)]
        outside = [d.date for d in body.days if d.date not in week]
        if outside:
            raise HTTPException(status_code=422, detail=f"These days aren't in that week: {', '.join(outside)}")
        wanted = {d.date: d for d in body.days}
        lo = datetime.combine(start, datetime.min.time(), tz).astimezone(timezone.utc).isoformat()
        hi = datetime.combine(start + timedelta(days=7), datetime.min.time(), tz).astimezone(timezone.utc).isoformat()
        own = {"created_by_resident_id": rid} if by_resident else {}
        mine = await db[EV].find({"assigned_resident_ids": rid, **own, "category": "work", "status": "active",
                                  "start_time": {"$gte": lo, "$lt": hi}}, {"_id": 0}).to_list(100)
        by_day = {}
        for ev in mine:
            by_day.setdefault(datetime.fromisoformat(ev["start_time"]).astimezone(tz).date().isoformat(), []).append(ev)
        saved, cleared, conflicts = [], [], []
        for d in week:
            existing = by_day.get(d, [])
            want = wanted.get(d)
            if not want:
                for ev in existing:
                    await cancel(eid=ev["id"], body=CancelIn(reason="Removed from my work week"), user=who)
                    cleared.append(d)
                continue
            day0 = date.fromisoformat(d)
            st = datetime.combine(day0, datetime.strptime(want.start, "%H:%M").time(), tz)
            en = datetime.combine(day0, datetime.strptime(want.end, "%H:%M").time(), tz)
            if en <= st:
                en += timedelta(days=1)
            ev_in = EventIn(title=want.title or "Work shift", event_type="partner_work_assignment", start_time=st.astimezone(timezone.utc).isoformat(),
                            end_time=en.astimezone(timezone.utc).isoformat(), assigned_resident_ids=[rid], notes="Entered in my work week")
            try:
                if existing:
                    ev_in.apply_to = "this"
                    await update(eid=existing[0]["id"], body=ev_in, user=who)
                    for extra in existing[1:]:
                        await cancel(eid=extra["id"], body=CancelIn(reason="Replaced in my work week"), user=who)
                else:
                    out = await create(body=ev_in, user=who)
                    if by_resident:
                        await db[EV].update_one({"id": out["events"][0]["id"]}, {"$set": {"source": "life_pass_app", "created_by_resident_id": rid}})
                saved.append(d)
            except HTTPException as e:
                det = e.detail if isinstance(e.detail, dict) else {"message": str(e.detail)}
                items = det.get("blocks", []) + det.get("warnings", [])
                msg = (items[0].get("message") if items else det.get("message")) or "That time clashes"
                conflicts.append({"date": d, "message": msg.replace(f"{who['name']} is already booked for ", "You already have ")})
        if not conflicts:
            await db.re_work_weeks.update_one({"resident_id": rid, "week_start": week[0]}, {"$set": {
                "days": [d.model_dump() for d in body.days], "submitted_by": who.get("name") or who.get("email"), "by_resident": by_resident,
                "submitted_at": datetime.now(timezone.utc).isoformat()}}, upsert=True)
        return {"ok": not conflicts, "saved": saved, "cleared": sorted(set(cleared)), "conflicts": conflicts}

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
        out = await cancel(eid=eid, body=CancelIn(reason="Removed from the PACT Life Pass app"), user=await _who(kind, who))
        return {"ok": True, "event": out["events"][0]}

    return r
