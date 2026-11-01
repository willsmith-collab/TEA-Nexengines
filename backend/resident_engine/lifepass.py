"""PACT Life Pass (off-property check-out) — compatibility API for the PACT Life Pass phone app under /api/lp, mirroring the old site's paths.
Residents use their portal token (?token=rp_…); staff use their Bearer login. History lives in re_campus_checkouts."""
import math
from datetime import datetime, timedelta, timezone
from typing import Optional
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel

from .archive import archived_ids, not_archived
from .common import C, actor, new_id, now
from .portal import acting_staff, resident_for_token, staff_stamp

CHECKOUTS = "re_campus_checkouts"
TZ = ZoneInfo("America/New_York")
GEOFENCE = {"enabled": True, "radius_m": 2000, "center": {"lat": 33.8183, "lng": -78.6814}}


class LeaveIn(BaseModel):
    destination: str
    expected_return: Optional[str] = None
    note: Optional[str] = None
    lat: Optional[float] = None
    lng: Optional[float] = None
    geo_accuracy: Optional[float] = None


def _local(iso: str) -> str:
    return datetime.fromisoformat(iso).astimezone(TZ).strftime("%b %d, %Y · %-I:%M %p %Z")


def _distance_m(lat, lng) -> float:
    c = GEOFENCE["center"]
    p1, p2 = math.radians(c["lat"]), math.radians(lat)
    dp, dl = p2 - p1, math.radians(lng - c["lng"])
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return round(6371000 * 2 * math.asin(math.sqrt(a)), 1)


class CloseIn(BaseModel):
    returned_at: str
    note: str


def _due_at(o: dict) -> Optional[datetime]:
    """Parse 'back by' text like '6:30 PM' / '5pm' against the local day they left; earlier than departure means next day."""
    txt = (o.get("expected_return") or "").strip().upper().replace(".", "")
    if not txt:
        return None
    left = datetime.fromisoformat(o["left_at"]).astimezone(TZ)
    for fmt in ("%I:%M %p", "%I %p", "%I:%M%p", "%I%p", "%H:%M"):
        try:
            t = datetime.strptime(txt, fmt).time()
        except ValueError:
            continue
        due = left.replace(hour=t.hour, minute=t.minute, second=0, microsecond=0)
        return due + timedelta(days=1) if due < left else due
    return None


def _status(row: Optional[dict]) -> dict:
    off = bool(row and not row.get("returned_at"))
    return {"on_campus": not off, "status": "off_campus" if off else "on_campus", "active_checkout": row if off else None}


def build(db, get_user) -> APIRouter:
    r = APIRouter(prefix="/lp", tags=["life-pass"])

    async def resident(token: Optional[str]) -> dict:
        if not token:
            raise HTTPException(status_code=401, detail="Missing portal token")
        return await resident_for_token(db, token)

    async def open_row(rid: str) -> Optional[dict]:
        return await db[CHECKOUTS].find_one({"resident_id": rid, "returned_at": None}, {"_id": 0}, sort=[("left_at", -1)])

    @r.get("/portal/resident/me")
    async def me(token: Optional[str] = None):
        res = await resident(token)
        prop = await db[C["properties"]].find_one({"id": (res.get("housing") or {}).get("property_id")}, {"_id": 0, "name": 1})
        return {"id": res["id"], "first_name": res.get("first_name"), "last_name": res.get("last_name"),
                "preferred_name": res.get("preferred_name"), "status": res.get("status"), "phase": res.get("current_phase"),
                "intake_date": res.get("intake_date"), "housing": {**(res.get("housing") or {}), "property_name": prop and prop.get("name")}}

    @r.get("/portal/resident/campus-status")
    async def campus_status(token: Optional[str] = None):
        res = await resident(token)
        return _status(await open_row(res["id"]))

    @r.post("/portal/resident/leaving-campus")
    async def leaving(body: LeaveIn, token: Optional[str] = None):
        res = await resident(token)
        if not body.destination.strip():
            raise HTTPException(status_code=422, detail="Destination / reason is required for a PACT Life Pass.")
        if await open_row(res["id"]):
            raise HTTPException(status_code=409, detail="You already have an open PACT Life Pass — return to campus first.")
        ts = now()
        has_geo = body.lat is not None and body.lng is not None
        dist = _distance_m(body.lat, body.lng) if has_geo else None
        row = {"id": new_id(), "resident_id": res["id"], "resident_name": f"{res.get('first_name', '')} {res.get('last_name', '')}".strip(),
               "destination": body.destination.strip(), "expected_return": body.expected_return, "note": body.note, "left_at": ts,
               "left_at_local": _local(ts), "departed_at": ts, "returned_at": None, "source": "life_pass_app", "created_at": ts,
               "lat": body.lat, "lng": body.lng, "geo_accuracy": body.geo_accuracy, "distance_m": dist,
               "geofence_status": "no_coords" if not has_geo else ("inside" if dist <= GEOFENCE["radius_m"] else "outside"),
               "geofence_snapshot": GEOFENCE, **staff_stamp()}
        await db[CHECKOUTS].insert_one(dict(row))
        return {"ok": True, "checkout": row, **_status(row)}

    @r.post("/portal/resident/return-to-campus")
    async def returning(token: Optional[str] = None):
        res = await resident(token)
        row = await open_row(res["id"])
        if not row:
            raise HTTPException(status_code=409, detail="No open PACT Life Pass to close.")
        ts = now()
        upd = {"returned_at": ts, "returned_at_local": _local(ts), "returned_source": "life_pass_app",
               "returned_by_id": res["id"], "returned_by_name": row["resident_name"]}
        if acting_staff():
            upd.update({"returned_by_id": acting_staff()["id"], "returned_by_name": f"{acting_staff()['name']} (staff, for {row['resident_name']})", **staff_stamp()})
        await db[CHECKOUTS].update_one({"id": row["id"]}, {"$set": upd})
        return {"ok": True, "checkout": {**row, **upd}, **_status(None)}

    @r.get("/admin/campus-checkout/recent")
    async def recent(limit: int = 50, user=Depends(get_user)):  # noqa: ARG001
        rows = await db[CHECKOUTS].find({"archived": {"$ne": True}, **not_archived(await archived_ids(db))}, {"_id": 0}).sort("left_at", -1).to_list(max(1, min(limit, 500)))
        return {"rows": rows}

    @r.get("/admin/campus-checkout/board")
    async def board(user=Depends(get_user)):  # noqa: ARG001
        live = not_archived(await archived_ids(db))
        off = await db[CHECKOUTS].find({"returned_at": None, **live}, {"_id": 0}).sort("left_at", 1).to_list(500)
        nowdt = datetime.now(timezone.utc)
        for o in off:
            o["minutes_out"] = int((nowdt - datetime.fromisoformat(o["left_at"])).total_seconds() // 60)
            due = _due_at(o)
            o["due_at"] = due and due.isoformat()
            o["overdue_minutes"] = max(0, int((nowdt - due).total_seconds() // 60)) if due else None
        today = datetime.now(TZ).replace(hour=0, minute=0, second=0, microsecond=0).astimezone(timezone.utc).isoformat()
        return {"off_campus": off, "today_count": await db[CHECKOUTS].count_documents({"left_at": {"$gte": today}, **live}),
                "total": await db[CHECKOUTS].count_documents(live), "geofence": GEOFENCE}

    @r.post("/admin/campus-checkout/{cid}/close")
    async def close(cid: str, body: CloseIn, user=Depends(get_user)):
        """Staff close a PACT Life Pass the resident never closed, with when they actually returned and a note."""
        row = await db[CHECKOUTS].find_one({"id": cid}, {"_id": 0})
        if not row:
            raise HTTPException(status_code=404, detail="PACT Life Pass not found")
        if row.get("returned_at"):
            raise HTTPException(status_code=409, detail="This PACT Life Pass is already closed")
        if not body.note.strip():
            raise HTTPException(status_code=422, detail="Add a note explaining when and how they returned")
        try:
            back = datetime.fromisoformat(body.returned_at)
        except ValueError as e:
            raise HTTPException(status_code=422, detail="Enter a real return date and time") from e
        back = (back.replace(tzinfo=TZ) if back.tzinfo is None else back).astimezone(timezone.utc)
        if back < datetime.fromisoformat(row["left_at"]) or back > datetime.now(timezone.utc):
            raise HTTPException(status_code=422, detail="Return time must be after they left and not in the future")
        who = actor(user)
        upd = {"returned_at": back.isoformat(), "returned_at_local": _local(back.isoformat()), "returned_source": "staff_close",
               "returned_by_id": who["id"], "returned_by_name": who["name"], "close_note": body.note.strip(), "closed_at": now()}
        await db[CHECKOUTS].update_one({"id": cid, "returned_at": None}, {"$set": upd})
        return {"ok": True, "checkout": {**row, **upd}}

    @r.get("/admin/campus-checkout/history")
    async def history(q: str = "", limit: int = 200, user=Depends(get_user)):  # noqa: ARG001
        flt = {"$or": [{"resident_name": {"$regex": q, "$options": "i"}}, {"destination": {"$regex": q, "$options": "i"}}]} if q.strip() else {}
        return {"rows": await db[CHECKOUTS].find({**flt, "archived": {"$ne": True}, **not_archived(await archived_ids(db))}, {"_id": 0}).sort("left_at", -1).to_list(max(1, min(limit, 1000)))}

    return r
