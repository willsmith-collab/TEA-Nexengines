"""Central Scheduler routes (/api/sch/*): events CRUD with conflict/capacity enforcement, overrides, audit."""
from datetime import datetime, timedelta
from typing import List, Literal, Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from zoneinfo import ZoneInfo

from .common import C, CATEGORIES, EVENT_TYPES, TZ, VISIBILITY, actor, audit, is_admin, is_group, new_id, now, to_utc
from .sms_notify import text_people
from .availability import build as build_availability
from .avail_grid import build as build_avail_grid
from .tasks import build as build_tasks
from .logic import evaluate, expand
from .payouts import sync_payouts

MAX_BOOKING = 25


class RecurIn(BaseModel):
    enabled: bool = False
    freq: Literal["daily", "weekly", "custom"] = "weekly"
    interval: int = Field(default=1, ge=1, le=12)
    days: List[int] = []
    until: Optional[str] = None


class EventIn(BaseModel):
    title: str = Field(min_length=1, max_length=160)
    event_type: Literal[tuple(EVENT_TYPES)]
    location: str = Field(default="", max_length=200)
    start_time: str
    end_time: str
    recurring: RecurIn = RecurIn()
    max_capacity: Optional[int] = Field(default=None, ge=1, le=10000)
    assigned_staff_ids: List[str] = []
    assigned_resident_ids: List[str] = []
    partner_id: Optional[str] = None
    is_mandatory: bool = False
    shared_program: bool = False
    visibility: Literal[VISIBILITY] = "internal"
    notes: str = Field(default="", max_length=4000)
    override: bool = False            # admin override of hard blocks
    confirm_warnings: bool = False    # proceed past staff-group warnings
    override_reason: str = Field(default="", max_length=500)
    apply_to: Literal["this", "future"] = "this"


class CancelIn(BaseModel):
    reason: str = Field(default="", max_length=500)
    apply_to: Literal["this", "future"] = "this"


def _key(c: dict) -> tuple:
    return c["kind"], c.get("subject_id"), c.get("other_event_id")


def build(db, get_user) -> APIRouter:
    r = APIRouter(prefix="/sch", tags=["scheduler"])

    async def _names(ids: set) -> dict:
        out = {}
        async for x in db.re_residents.find({"id": {"$in": list(ids)}}, {"_id": 0, "id": 1, "first_name": 1, "last_name": 1, "preferred_name": 1}):
            out[x["id"]] = f"{x.get('preferred_name') or x.get('first_name', '')} {x.get('last_name', '')}".strip()
        async for x in db.users.find({"id": {"$in": list(ids)}}, {"_id": 0, "id": 1, "name": 1, "email": 1}):
            out[x["id"]] = x.get("name") or x["email"]
        return out

    async def _validate_people(body: EventIn, user: Optional[dict] = None, before: Optional[dict] = None):
        rids = set(body.assigned_resident_ids)
        allowed = (user or {}).get("allowed_resident_ids")
        if allowed is not None and rids - set(allowed) - set((before or {}).get("assigned_resident_ids") or []):
            raise HTTPException(status_code=403, detail="You can only book residents assigned to you")
        if len(rids) > MAX_BOOKING and len(rids) > len((before or {}).get("assigned_resident_ids") or []):
            raise HTTPException(status_code=422, detail=f"One booking can include at most {MAX_BOOKING} residents ({len(rids)} selected)")
        if body.assigned_resident_ids:
            found = await db.re_residents.count_documents({"id": {"$in": body.assigned_resident_ids}})
            if found != len(set(body.assigned_resident_ids)):
                raise HTTPException(status_code=400, detail="One or more residents were not found")
        if body.assigned_staff_ids:
            found = await db.users.count_documents({"id": {"$in": body.assigned_staff_ids}})
            if found != len(set(body.assigned_staff_ids)):
                raise HTTPException(status_code=400, detail="One or more staff members were not found")
        if body.partner_id and not await db.par_partners.find_one({"id": body.partner_id}, {"_id": 1}):
            raise HTTPException(status_code=400, detail="Partner not found")

    async def _check(occ: list[dict], prior: dict, user: dict, body: EventIn, exclude_ids: set) -> list[dict]:
        """Evaluate every occurrence; raise 409/403 unless overridden/confirmed. Returns accepted exception records."""
        lo, hi = min(o["start_time"] for o in occ), max(o["end_time"] for o in occ)
        people = list({*body.assigned_resident_ids, *body.assigned_staff_ids})
        others = await db[C["events"]].find({
            "status": "active", "start_time": {"$lt": hi}, "end_time": {"$gt": lo}, "id": {"$nin": list(exclude_ids)},
            "$or": [{"assigned_resident_ids": {"$in": people}}, {"assigned_staff_ids": {"$in": people}}]}, {"_id": 0}).to_list(5000) if people else []
        names = await _names(set(people))
        blocks, warnings = [], []
        for ev in occ:
            res = evaluate(ev, others, names)
            known = {_key(c) for c in prior.get(ev.get("id"), {}).get("conflicts", [])}
            p = prior.get(ev.get("id"), {})
            before_count = len(p.get("assigned_resident_ids", [])) + int(p.get("public_count") or 0)
            for b in res["blocks"]:
                if _key(b) in known or (b["kind"] == "capacity" and before_count >= len(ev["assigned_resident_ids"]) + int(ev.get("public_count") or 0)):
                    continue
                blocks.append({**b, "occurrence_start": ev["start_time"]})
            warnings += [{**w, "occurrence_start": ev["start_time"]} for w in res["warnings"] if _key(w) not in known]
        if blocks and not body.override:
            raise HTTPException(status_code=409, detail={"code": "hard_block", "message": blocks[0]["message"],
                                                         "blocks": blocks, "warnings": warnings, "can_override": is_admin(user)})
        if blocks and not is_admin(user):
            raise HTTPException(status_code=403, detail="Only an admin or Super Admin can override this conflict")
        if warnings and not body.confirm_warnings:
            raise HTTPException(status_code=409, detail={"code": "warning", "message": warnings[0]["message"],
                                                         "blocks": [], "warnings": warnings, "can_override": True})
        stamp = {"at": now(), "by": actor(user), "reason": body.override_reason.strip() or None}
        return [{**b, "severity": "hard_block", "resolution": "overridden", **stamp} for b in blocks] + \
               [{**w, "severity": "hard_warning", "resolution": "confirmed", **stamp} for w in warnings]

    def _fields(body: EventIn) -> dict:
        return {"title": body.title.strip(), "event_type": body.event_type, "category": EVENT_TYPES[body.event_type][1],
                "location": body.location.strip(), "max_capacity": body.max_capacity,
                "assigned_staff_ids": list(dict.fromkeys(body.assigned_staff_ids)),
                "assigned_resident_ids": list(dict.fromkeys(body.assigned_resident_ids)),
                "current_enrollment": len(set(body.assigned_resident_ids)), "partner_id": body.partner_id,
                "is_mandatory": body.is_mandatory, "shared_program": body.shared_program, "visibility": body.visibility, "notes": body.notes}

    def _times(body: EventIn) -> tuple:
        s, e = to_utc(body.start_time), to_utc(body.end_time)
        if e <= s:
            raise HTTPException(status_code=400, detail="End time must be after start time")
        return s, e

    async def _log_exceptions(user, ev: dict, accepted: list):
        for c in accepted:
            await audit(db, user, "override" if c["severity"] == "hard_block" else "warning_confirmed", after=ev, note=c["message"])

    # ── Read ──────────────────────────────────────────────
    @r.get("/meta")
    async def meta(_=Depends(get_user)):
        from resident_engine.access import resident_scope  # noqa: PLC0415
        res = await db.re_residents.find({"status": {"$in": ["active", "on_leave"]}, **resident_scope(_)}, {"_id": 0, "id": 1, "first_name": 1, "last_name": 1, "preferred_name": 1}).to_list(2000)
        staff = await db.users.find({"role": {"$ne": "partner_user"}, "status": {"$ne": "disabled"}}, {"_id": 0, "id": 1, "name": 1, "email": 1, "role": 1}).to_list(2000)
        partners = await db.par_partners.find({"status": "active"}, {"_id": 0, "id": 1, "first_name": 1, "last_name": 1, "organization": 1}).to_list(2000)
        return {"categories": CATEGORIES, "event_types": {k: {"label": v[0], "category": v[1], "group": is_group(k)} for k, v in EVENT_TYPES.items()},
                "residents": [{"id": x["id"], "name": f"{x.get('preferred_name') or x.get('first_name', '')} {x.get('last_name', '')}".strip()} for x in res],
                "staff": [{"id": x["id"], "name": x.get("name") or x["email"], "role": x.get("role")} for x in staff],
                "partners": [{"id": x["id"], "name": x.get("organization") or f"{x['first_name']} {x['last_name']}"} for x in partners],
                "locations": sorted(x for x in await db[C["events"]].distinct("location") if x)}

    @r.get("/events")
    async def list_events(start: Optional[str] = None, end: Optional[str] = None, event_type: Optional[str] = None,
                          resident_id: Optional[str] = None, staff_id: Optional[str] = None, location: Optional[str] = None,
                          status: Optional[str] = None, conflicts_only: bool = False, _=Depends(get_user)):
        q = {}
        if _.get("allowed_resident_ids") is not None:  # partners on the desk: only events for their residents
            q["assigned_resident_ids"] = {"$in": _["allowed_resident_ids"]}
        if start:
            q["end_time"] = {"$gt": to_utc(start)}
        if end:
            q["start_time"] = {"$lt": to_utc(end)}
        if event_type:
            q["event_type"] = {"$in": event_type.split(",")}
        rids = [x for x in (resident_id or "").split(",") if x]
        sids = [x for x in (staff_id or "").split(",") if x]
        if not rids:
            from resident_engine.archive import archived_ids  # noqa: PLC0415
            gone = await archived_ids(db)
            if gone:
                q["$or"] = [{"assigned_resident_ids": {"$in": [None, []]}}, {"assigned_resident_ids": {"$exists": False}}, {"assigned_resident_ids": {"$elemMatch": {"$nin": gone}}}]
        people = ([{"assigned_resident_ids": {"$in": rids}}] if rids else []) + ([{"assigned_staff_ids": {"$in": sids}}] if sids else [])
        if people:
            q["$and"] = [{"$or": people}]
        if location:
            q["location"] = location
        q["status"] = {"$in": status.split(",")} if status else {"$ne": "cancelled"}
        q["archived"] = {"$ne": True}
        if conflicts_only:
            q["has_conflicts"] = True
        evs = await db[C["events"]].find(q, {"_id": 0}).sort("start_time", 1).to_list(3000)
        if not rids and not location and not conflicts_only and (not sids or _.get("id") in sids) and (not event_type or "comm_action" in event_type):
            from .comm import calendar_entries  # noqa: PLC0415
            ok = set(status.split(",")) if status else {"active", "completed"}
            evs = sorted(evs + [e for e in await calendar_entries(db, _, start, end) if e["status"] in ok], key=lambda e: e.get("start_time") or "")
        return {"events": evs}

    @r.get("/events/{eid}")
    async def get_event(eid: str, _=Depends(get_user)):
        ev = await db[C["events"]].find_one({"id": eid}, {"_id": 0})
        if not ev:
            raise HTTPException(status_code=404, detail="Event not found")
        return {**ev, "names": await _names({*ev["assigned_resident_ids"], *ev["assigned_staff_ids"]})}

    @r.get("/events/{eid}/public-bookings")
    async def public_bookings(eid: str, _=Depends(get_user)):
        return {"bookings": await db.sch_public_bookings.find({"event_id": eid}, {"_id": 0, "cancel_token": 0}).sort("booked_at", 1).to_list(1000)}

    @r.get("/audit")
    async def audit_log(event_id: Optional[str] = None, action: Optional[str] = None, limit: int = 300, _=Depends(get_user)):
        q = {**({"$or": [{"event_id": event_id}, {"series_id": event_id}]} if event_id else {}), **({"action": action} if action else {})}
        return {"rows": await db[C["audit"]].find(q, {"_id": 0}).sort("at", -1).limit(min(limit, 1000)).to_list(1000)}

    @r.get("/stats")
    async def stats(_=Depends(get_user)):
        return await sch_stats(db)

    # ── Write ─────────────────────────────────────────────
    @r.post("/events", status_code=201)
    async def create(body: EventIn, user=Depends(get_user)):
        s, e = _times(body)
        await _validate_people(body, user)
        rule = body.recurring.model_dump() if body.recurring.enabled else {"enabled": False}
        series_id = new_id() if rule["enabled"] else None
        base = _fields(body)
        occ = [{"id": new_id(), **base, "public_count": 0, "self_booked_resident_ids": [], "partner_bookings": [],
                "start_time": a, "end_time": b} for a, b in expand(s, e, rule)]
        accepted = await _check(occ, {}, user, body, set())
        docs = []
        for i, o in enumerate(occ):
            mine = [c for c in accepted if c["occurrence_start"] == o["start_time"]]
            docs.append({**o, "series_id": series_id, "occurrence_index": i, "recurring": rule, "status": "active",
                         "conflicts": mine, "has_conflicts": bool(mine), "created_by": actor(user), "created_at": now(),
                         "updated_at": now(), "cancel_reason": None})
        await db[C["events"]].insert_many([dict(d) for d in docs])
        for d in docs:
            await audit(db, user, "create", after=d, note=f"group booking · {len(d['assigned_resident_ids'])} residents" if len(d["assigned_resident_ids"]) > 1 else "")
            await _log_exceptions(user, d, d["conflicts"])
            await sync_payouts(db, d, user)
        when = datetime.fromisoformat(docs[0]["start_time"].replace("Z", "+00:00")).astimezone(ZoneInfo(TZ)).strftime("%b %-d at %-I:%M %p") if docs else ""
        text_people(db, msg=f"TEA: You've been added to a new calendar event on {when}{' (repeats)' if series_id else ''}. Open the calendar in the portal for details.",
                    category="calendar_event", trigger="calendar_assign", actor=user, related={"type": "sch_event", "id": docs[0]["id"] if docs else None},
                    user_ids=base.get("assigned_staff_ids") or [], partner_ids=[base["partner_id"]] if base.get("partner_id") else [],
                    resident_ids=base.get("assigned_resident_ids") or [], skip=[user.get("id")]) if docs else None
        return {"events": docs, "count": len(docs), "series_id": series_id}

    async def _targets(ev: dict, apply_to: str) -> list:
        if apply_to == "future" and ev.get("series_id"):
            return await db[C["events"]].find({"series_id": ev["series_id"], "start_time": {"$gte": ev["start_time"]},
                                               "status": "active"}, {"_id": 0}).sort("start_time", 1).to_list(500)
        return [ev]

    @r.put("/events/{eid}")
    async def update(eid: str, body: EventIn, user=Depends(get_user)):
        ev = await db[C["events"]].find_one({"id": eid}, {"_id": 0})
        if not ev:
            raise HTTPException(status_code=404, detail="Event not found")
        if ev["status"] != "active":
            raise HTTPException(status_code=400, detail=f"A {ev['status']} event cannot be edited")
        s, e = _times(body)
        await _validate_people(body, user, ev)
        targets = await _targets(ev, body.apply_to)
        shift_s = _delta(ev["start_time"], s)
        dur = _delta(s, e)
        base = _fields(body)
        occ = [{**t, **base, "start_time": _shift(t["start_time"], shift_s), "end_time": _shift(_shift(t["start_time"], shift_s), dur)} for t in targets]
        accepted = await _check(occ, {t["id"]: t for t in targets}, user, body, {t["id"] for t in targets})
        out = []
        for before, o in zip(targets, occ):
            mine = before.get("conflicts", []) + [c for c in accepted if c["occurrence_start"] == o["start_time"]]
            kept = set(o["assigned_resident_ids"])
            patch = {k: o[k] for k in (*base, "start_time", "end_time")} | {
                "conflicts": mine, "has_conflicts": bool(mine), "updated_at": now(),
                "current_enrollment": len(kept) + int(before.get("public_count") or 0),
                "self_booked_resident_ids": [x for x in before.get("self_booked_resident_ids", []) if x in kept],
                "partner_bookings": [x for x in before.get("partner_bookings", []) if x["resident_id"] in kept]}
            await db[C["events"]].update_one({"id": before["id"]}, {"$set": patch})
            after = {**before, **patch}
            await audit(db, user, "update", before=before, after=after)
            await _log_exceptions(user, after, [c for c in accepted if c["occurrence_start"] == o["start_time"]])
            await sync_payouts(db, after, user)
            out.append(after)
        return {"events": out, "count": len(out)}

    @r.post("/events/{eid}/cancel")
    async def cancel(eid: str, body: CancelIn, user=Depends(get_user)):
        ev = await db[C["events"]].find_one({"id": eid}, {"_id": 0})
        if not ev:
            raise HTTPException(status_code=404, detail="Event not found")
        if ev["status"] != "active":
            raise HTTPException(status_code=400, detail=f"Event is already {ev['status']}")
        out = []
        for t in await _targets(ev, body.apply_to):
            patch = {"status": "cancelled", "cancel_reason": body.reason.strip() or None, "cancelled_by": actor(user),
                     "cancelled_at": now(), "updated_at": now()}
            await db[C["events"]].update_one({"id": t["id"]}, {"$set": patch})
            await audit(db, user, "cancel", before=t, after={**t, **patch}, note=body.reason)
            await sync_payouts(db, {**t, **patch}, user)
            out.append({**t, **patch})
        return {"events": out, "count": len(out)}

    @r.post("/events/{eid}/complete")
    async def complete(eid: str, user=Depends(get_user)):
        ev = await db[C["events"]].find_one({"id": eid}, {"_id": 0})
        if not ev:
            raise HTTPException(status_code=404, detail="Event not found")
        if ev["status"] != "active":
            raise HTTPException(status_code=400, detail=f"Event is already {ev['status']}")
        patch = {"status": "completed", "completed_by": actor(user), "completed_at": now(), "updated_at": now()}
        await db[C["events"]].update_one({"id": eid}, {"$set": patch})
        await audit(db, user, "complete", before=ev, after={**ev, **patch})
        return {**ev, **patch}

    r.include_router(build_availability(db, get_user))
    r.include_router(build_avail_grid(db, get_user))
    r.include_router(build_tasks(db, get_user))
    return r


def _delta(a: str, b: str):
    return datetime.fromisoformat(b) - datetime.fromisoformat(a)


def _shift(t: str, d) -> str:
    return (datetime.fromisoformat(t) + d).isoformat()


async def sch_stats(db) -> dict:
    n = now()
    week = _shift(n, timedelta(days=7))
    return {"upcoming_7d": await db[C["events"]].count_documents({"status": "active", "start_time": {"$gte": n, "$lt": week}}),
            "with_conflicts": await db[C["events"]].count_documents({"status": "active", "has_conflicts": True}),
            "today": await db[C["events"]].count_documents({"status": "active", "start_time": {"$gte": n[:10], "$lt": n[:10] + "T23:59:59.999999+00:00"}}),
            "audit_rows": await db[C["audit"]].estimated_document_count()}
