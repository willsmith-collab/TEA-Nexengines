"""Scheduler Round 2: resident self-scheduling, partner calendar/booking, public booking (/api/sch/portal|public/*)."""
import html
import secrets
from datetime import datetime, timedelta, timezone
from typing import Optional
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field

from doc_engine.common import brand_email
from partner_engine.common import C as PC, has_perm
from resident_engine.portal import resident_for_token

from .common import C, EVENT_TYPES, INDIVIDUAL_TYPES, audit, new_id, now, to_utc
from .logic import evaluate
from .tasks import build_partner as build_partner_tasks

PUBLIC_FIELDS = ("id", "title", "event_type", "category", "location", "start_time", "end_time", "max_capacity",
                 "current_enrollment", "status", "visibility", "shared_program")
NOT_FULL = {"$or": [{"max_capacity": None}, {"$expr": {"$lt": ["$current_enrollment", "$max_capacity"]}}]}


class PartnerBookIn(BaseModel):
    resident_id: str


class PublicBookIn(BaseModel):
    name: str = Field(min_length=2, max_length=120)
    email: str = Field(min_length=5, max_length=200)
    phone: str = Field(min_length=7, max_length=40)
    confirm_duplicate: bool = False


class TokenIn(BaseModel):
    token: str


def _pub(ev: dict) -> dict:
    full = bool(ev.get("max_capacity")) and ev["current_enrollment"] >= ev["max_capacity"]
    return {**{k: ev.get(k) for k in PUBLIC_FIELDS}, "is_full": full,
            "type_label": EVENT_TYPES[ev["event_type"]][0]}


def _range(start: Optional[str], end: Optional[str]) -> dict:
    s = to_utc(start) if start else now()
    e = to_utc(end) if end else (datetime.now(timezone.utc) + timedelta(days=60)).isoformat()
    return {"end_time": {"$gt": s}, "start_time": {"$lt": e}}


def build(db, get_partner, send_email) -> APIRouter:
    from partner_engine.common import perm_dep  # noqa: PLC0415
    raw_partner, get_partner = get_partner, perm_dep(db, get_partner, "view_schedule")
    r = APIRouter(prefix="/sch", tags=["scheduler-portals"])
    E = db[C["events"]]

    async def _resident_block(ev: dict, rid: str, name: str) -> None:
        """Round 1 hard-block logic for one resident; no override path for portal users."""
        others = await E.find({"status": "active", "assigned_resident_ids": rid, "start_time": {"$lt": ev["end_time"]},
                               "end_time": {"$gt": ev["start_time"]}, "id": {"$ne": ev["id"]}}, {"_id": 0}).to_list(50)
        res = evaluate({**ev, "assigned_resident_ids": [rid], "assigned_staff_ids": [], "max_capacity": None}, others, {rid: name})
        if res["blocks"]:
            raise HTTPException(status_code=409, detail={"code": "hard_block", "message": res["blocks"][0]["message"],
                                                         "blocks": res["blocks"], "warnings": [], "can_override": False})

    async def _enroll(ev: dict, rid: str, extra_push: dict) -> dict:
        res = await E.find_one_and_update(
            {"id": ev["id"], "status": "active", "assigned_resident_ids": {"$ne": rid}, **NOT_FULL},
            {"$push": {"assigned_resident_ids": rid, **extra_push}, "$inc": {"current_enrollment": 1}, "$set": {"updated_at": now()}},
            projection={"_id": 0}, return_document=True)
        if not res:
            raise HTTPException(status_code=409, detail={"code": "full", "message": "This session is full", "blocks": [], "warnings": [], "can_override": False})
        return res

    async def _unenroll(ev: dict, rid: str, extra_pull: dict) -> dict:
        return await E.find_one_and_update({"id": ev["id"], "assigned_resident_ids": rid}, {
            "$pull": {"assigned_resident_ids": rid, **extra_pull}, "$inc": {"current_enrollment": -1}, "$set": {"updated_at": now()}},
            projection={"_id": 0}, return_document=True)

    async def _future_active(eid: str) -> dict:
        ev = await E.find_one({"id": eid}, {"_id": 0})
        if not ev or ev["status"] != "active":
            raise HTTPException(status_code=404, detail="Session not found")
        if ev["start_time"] <= now():
            raise HTTPException(status_code=400, detail="This session has already started")
        return ev

    # ── Resident self-scheduling (magic-link token) ──────────────
    def _res_actor(res: dict) -> dict:
        from resident_engine.lp_common import portal_who  # noqa: PLC0415
        return portal_who(res, {"id": res["id"], "name": f"{res.get('preferred_name') or res.get('first_name', '')} {res.get('last_name', '')}".strip(),
                                "email": None, "kind": "resident"})

    def _open_q(rid: str) -> dict:
        return {"status": "active", "is_mandatory": False, "visibility": "internal", "event_type": {"$nin": list(INDIVIDUAL_TYPES)},
                "start_time": {"$gt": now()}, "assigned_resident_ids": {"$ne": rid}, **NOT_FULL}

    @r.get("/portal/resident/schedule")
    async def res_schedule(token: str, start: Optional[str] = None, end: Optional[str] = None):
        res = await resident_for_token(db, token)
        rows = await E.find({"assigned_resident_ids": res["id"], "status": {"$ne": "cancelled"}, **_range(start, end)},
                            {"_id": 0}).sort("start_time", 1).to_list(500)
        return {"events": [{**_pub(e), "is_mandatory": e["is_mandatory"], "self_booked": res["id"] in e.get("self_booked_resident_ids", []),
                            "can_cancel": res["id"] in e.get("self_booked_resident_ids", []) and e["status"] == "active" and e["start_time"] > now()}
                           for e in rows]}

    @r.get("/portal/resident/available")
    async def res_available(token: str):
        res = await resident_for_token(db, token)
        rows = await E.find(_open_q(res["id"]), {"_id": 0}).sort("start_time", 1).to_list(200)
        return {"events": [_pub(e) for e in rows]}

    @r.post("/portal/resident/book/{eid}")
    async def res_book(eid: str, token: str):
        res = await resident_for_token(db, token)
        ev = await _future_active(eid)
        if not await E.find_one({"id": eid, **_open_q(res["id"])}, {"_id": 1}):
            if res["id"] in ev["assigned_resident_ids"]:
                raise HTTPException(status_code=400, detail="You're already booked for this session")
            if ev.get("max_capacity") and ev["current_enrollment"] >= ev["max_capacity"]:
                raise HTTPException(status_code=409, detail={"code": "full", "message": "This session is full", "blocks": [], "warnings": [], "can_override": False})
            raise HTTPException(status_code=403, detail="This session isn't open for self-booking")
        await _resident_block(ev, res["id"], _res_actor(res)["name"])
        after = await _enroll(ev, res["id"], {"self_booked_resident_ids": res["id"]})
        await audit(db, _res_actor(res), "self_book", before=ev, after=after, note="Resident self-booked")
        return _pub(after)

    @r.post("/portal/resident/cancel/{eid}")
    async def res_cancel(eid: str, token: str):
        res = await resident_for_token(db, token)
        ev = await _future_active(eid)
        if res["id"] not in ev.get("self_booked_resident_ids", []):
            raise HTTPException(status_code=403, detail="Staff-assigned sessions can't be changed from the portal")
        after = await _unenroll(ev, res["id"], {"self_booked_resident_ids": res["id"]})
        await audit(db, _res_actor(res), "self_cancel", before=ev, after=after, note="Resident cancelled own booking")
        return _pub(after)

    # ── Partner portal ──────────────────────────────────────────
    def _partner_q(p: dict) -> dict:
        return {"visibility": "partner", "category": {"$ne": "mandatory_individual"},
                "$or": [{"partner_id": p["id"]}, {"shared_program": True}]}

    async def _my_residents(p: dict) -> dict:
        ids = [a["resident_id"] async for a in db[PC["assignments"]].find({"partner_id": p["id"], "status": "active"}, {"_id": 0, "resident_id": 1})]
        return {x["id"]: f"{x.get('preferred_name') or x.get('first_name', '')} {x.get('last_name', '')}".strip()
                async for x in db.re_residents.find({"id": {"$in": ids}}, {"_id": 0})}

    async def _can_book(p: dict) -> bool:
        return p["type"] == "agency_caseworker" or await has_perm(db, p, "book_resident_sessions")

    def _par_view(e: dict, mine: dict, p: dict) -> dict:
        booked = {b["resident_id"] for b in e.get("partner_bookings", []) if b["partner_id"] == p["id"]}
        return {**_pub(e), "my_residents": [{"id": rid, "name": mine[rid], "booked_by_me": rid in booked}
                                            for rid in e["assigned_resident_ids"] if rid in mine]}

    @r.get("/portal/partner/events")
    async def par_events(start: Optional[str] = None, end: Optional[str] = None, limit: int = 500, p=Depends(get_partner)):
        mine = await _my_residents(p)
        rows = await E.find({**_partner_q(p), "status": {"$ne": "cancelled"}, **_range(start, end)}, {"_id": 0}).sort("start_time", 1).to_list(min(limit, 500))
        return {"events": [_par_view(e, mine, p) for e in rows], "can_book": await _can_book(p),
                "residents": [{"id": k, "name": v} for k, v in mine.items()]}

    async def _par_target(eid: str, rid: str, p: dict) -> tuple:
        if not await _can_book(p):
            raise HTTPException(status_code=403, detail="Missing permission: book_resident_sessions")
        mine = await _my_residents(p)
        if rid not in mine:
            raise HTTPException(status_code=403, detail="You can only book residents assigned to you")
        ev = await _future_active(eid)
        if not await E.find_one({"id": eid, **_partner_q(p)}, {"_id": 1}):
            raise HTTPException(status_code=404, detail="Session not found")
        return ev, mine

    @r.post("/portal/partner/book/{eid}")
    async def par_book(eid: str, body: PartnerBookIn, p=Depends(get_partner)):
        ev, mine = await _par_target(eid, body.resident_id, p)
        if body.resident_id in ev["assigned_resident_ids"]:
            raise HTTPException(status_code=400, detail="That resident is already in this session")
        await _resident_block(ev, body.resident_id, mine[body.resident_id])
        after = await _enroll(ev, body.resident_id, {"partner_bookings": {"resident_id": body.resident_id, "partner_id": p["id"], "at": now()}})
        who = {"id": p["id"], "name": f"{p['first_name']} {p['last_name']}", "email": p.get("email"), "kind": "partner"}
        await audit(db, who, "partner_book", before=ev, after=after, note=f"Partner booked {mine[body.resident_id]}")
        return _par_view(after, mine, p)

    @r.post("/portal/partner/cancel/{eid}")
    async def par_cancel(eid: str, body: PartnerBookIn, p=Depends(get_partner)):
        ev, mine = await _par_target(eid, body.resident_id, p)
        if not any(b["resident_id"] == body.resident_id and b["partner_id"] == p["id"] for b in ev.get("partner_bookings", [])):
            raise HTTPException(status_code=403, detail="You can only cancel bookings you made")
        after = await _unenroll(ev, body.resident_id, {"partner_bookings": {"resident_id": body.resident_id, "partner_id": p["id"]}})
        who = {"id": p["id"], "name": f"{p['first_name']} {p['last_name']}", "email": p.get("email"), "kind": "partner"}
        await audit(db, who, "partner_cancel", before=ev, after=after, note=f"Partner cancelled {mine[body.resident_id]}")
        return _par_view(after, mine, p)

    # ── Public booking (/schedule) ───────────────────────────────
    PB = db.sch_public_bookings

    @r.get("/public/events")
    async def public_events():
        rows = await E.find({"visibility": "public", "status": "active", "start_time": {"$gt": now()}}, {"_id": 0}).sort("start_time", 1).to_list(300)
        return {"events": [_pub(e) for e in rows]}

    @r.post("/public/book/{eid}", status_code=201)
    async def public_book(eid: str, body: PublicBookIn, request: Request):
        email = body.email.strip().lower()
        if "@" not in email or "." not in email.split("@")[-1]:
            raise HTTPException(status_code=400, detail="Enter a valid email")
        ev = await _future_active(eid)
        if ev["visibility"] != "public":
            raise HTTPException(status_code=404, detail="Session not found")
        dup = await PB.find_one({"event_id": eid, "email": email, "status": "active"}, {"_id": 1})
        if dup and not body.confirm_duplicate:
            raise HTTPException(status_code=409, detail={"code": "duplicate_warning", "message": "This email already has a booking for this session. Book another seat anyway?"})
        after = await E.find_one_and_update({"id": eid, "status": "active", **NOT_FULL},
                                            {"$inc": {"current_enrollment": 1, "public_count": 1}, "$set": {"updated_at": now()}},
                                            projection={"_id": 0}, return_document=True)
        if not after:
            raise HTTPException(status_code=409, detail={"code": "full", "message": "This session is full"})
        bk = {"id": new_id(), "booking_id": None, "event_id": eid, "name": body.name.strip(), "email": email, "phone": body.phone.strip(),
              "booked_at": now(), "status": "active", "duplicate_flag": bool(dup), "cancel_token": f"sc_{secrets.token_urlsafe(24)}"}
        bk["booking_id"] = bk["id"]
        await PB.insert_one(dict(bk))
        await audit(db, {"id": None, "name": bk["name"], "email": email, "kind": "public"}, "public_book", before=ev, after=after,
                    note=f"Public booking {bk['id']}{' (duplicate email)' if dup else ''}")
        origin = (request.headers.get("Origin") or request.headers.get("Referer") or str(request.base_url)).split("/schedule")[0].rstrip("/")
        sent = await send_email(email, f"You're booked: {ev['title']}", confirmation_html(bk, ev, origin))
        await PB.update_one({"id": bk["id"]}, {"$set": {"email_status": "sent" if sent else "not_sent"}})
        return {**{k: v for k, v in bk.items() if k != "cancel_token"}, "event": _pub(after), "email_sent": bool(sent)}

    @r.get("/public/booking")
    async def public_booking(token: str):
        bk = await PB.find_one({"cancel_token": token}, {"_id": 0, "cancel_token": 0})
        if not bk:
            raise HTTPException(status_code=404, detail="Booking not found")
        ev = await E.find_one({"id": bk["event_id"]}, {"_id": 0})
        return {**bk, "event": ev and _pub(ev)}

    @r.post("/public/cancel")
    async def public_cancel(body: TokenIn):
        bk = await PB.find_one({"cancel_token": body.token}, {"_id": 0})
        if not bk:
            raise HTTPException(status_code=404, detail="Booking not found")
        if bk["status"] != "active":
            raise HTTPException(status_code=400, detail="This booking is already cancelled")
        ev = await E.find_one({"id": bk["event_id"]}, {"_id": 0})
        await PB.update_one({"id": bk["id"], "status": "active"}, {"$set": {"status": "cancelled", "cancelled_at": now()}})
        after = await E.find_one_and_update({"id": bk["event_id"], "public_count": {"$gt": 0}},
                                            {"$inc": {"current_enrollment": -1, "public_count": -1}, "$set": {"updated_at": now()}},
                                            projection={"_id": 0}, return_document=True)
        await audit(db, {"id": None, "name": bk["name"], "email": bk["email"], "kind": "public"}, "public_cancel",
                    before=ev, after=after or ev, note=f"Public booking {bk['id']} cancelled")
        return {"success": True}

    r.include_router(build_partner_tasks(db, raw_partner))
    return r


def confirmation_html(bk: dict, ev: dict, origin: str) -> str:
    when = datetime.fromisoformat(ev["start_time"]).astimezone(ZoneInfo("America/New_York"))
    return brand_email(
        f"<p>Hello {html.escape(bk['name'])},</p><p>You're booked for <b>{html.escape(ev['title'])}</b>.</p>"
        f"<p><b>When:</b> {when.strftime('%A, %B %-d, %Y at %-I:%M %p')} (Eastern)<br/><b>Where:</b> {html.escape(ev.get('location') or 'TBA')}</p>"
        f"<p>Can't make it? <a href=\"{origin}/schedule/cancel?token={bk['cancel_token']}\">Cancel your booking</a> so someone else can take the seat.</p>",
        origin)
