"""Day tasks (/api/sch/tasks): to-dos that belong to a day but not a time. Assigned to staff and/or partners; checked off (done),
marked missed, or moved to another day (history kept). Open tasks whose day has passed come back as `overdue`."""
from datetime import date, datetime
from typing import List, Optional
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from .common import TZ, actor, new_id, now
from .sms_notify import text_people

T = "sch_tasks"


class TaskIn(BaseModel):
    title: str = Field(min_length=1, max_length=200)
    date: str
    notes: str = Field(default="", max_length=2000)
    staff_ids: List[str] = Field(default_factory=list, max_length=50)
    partner_ids: List[str] = Field(default_factory=list, max_length=50)


class TaskPatch(BaseModel):
    title: Optional[str] = Field(default=None, min_length=1, max_length=200)
    notes: Optional[str] = Field(default=None, max_length=2000)
    staff_ids: Optional[List[str]] = None
    partner_ids: Optional[List[str]] = None


class MoveIn(BaseModel):
    date: str
    note: str = ""


class NoteIn(BaseModel):
    note: str = ""


def today() -> str:
    return datetime.now(ZoneInfo(TZ)).date().isoformat()


def day(v: str) -> str:
    try:
        return date.fromisoformat(v[:10]).isoformat()
    except ValueError as e:
        raise HTTPException(status_code=422, detail="date must be YYYY-MM-DD") from e


def shape(t: dict) -> dict:
    return {**t, "overdue": t["status"] == "open" and t["date"] < today()}


async def list_tasks(db, start: str, end: str, flt: dict, include_overdue: bool = True) -> dict:
    s, e = day(start), day(end)
    rows = await db[T].find({**flt, "deleted": {"$ne": True}, "archived": {"$ne": True}, "date": {"$gte": s, "$lte": e}}, {"_id": 0}).sort([("date", 1), ("created_at", 1)]).to_list(2000)
    overdue = []
    if include_overdue:
        overdue = await db[T].find({**flt, "deleted": {"$ne": True}, "status": "open", "date": {"$lt": min(s, today())}}, {"_id": 0}).sort("date", 1).to_list(500)
    return {"tasks": [shape(x) for x in rows], "overdue": [shape(x) for x in overdue], "today": today()}


async def get_task(db, tid: str, flt: Optional[dict] = None) -> dict:
    t = await db[T].find_one({"id": tid, "deleted": {"$ne": True}, **(flt or {})}, {"_id": 0})
    if not t:
        raise HTTPException(status_code=404, detail="Task not found")
    return t


async def set_status(db, t: dict, status: str, who: dict, note: str = "") -> dict:
    upd = {"status": status, "updated_at": now(), "status_note": note.strip() or None}
    upd.update(done_at=now() if status == "done" else None, done_by=who if status == "done" else None,
               missed_at=now() if status == "missed" else None, missed_by=who if status == "missed" else None)
    await db[T].update_one({"id": t["id"]}, {"$set": upd, "$push": {"history": {"action": status if status != "open" else "reopened", "at": now(), "by": who, "note": note.strip() or None}}})
    return shape(await get_task(db, t["id"]))


def build(db, get_user) -> APIRouter:
    r = APIRouter()

    @r.get("/tasks")
    async def tasks(start: str, end: str, staff_id: Optional[str] = None, partner_id: Optional[str] = None, include_overdue: bool = True,
                    _=Depends(get_user)):
        flt = {**({"staff_ids": {"$in": staff_id.split(",")}} if staff_id else {}), **({"partner_ids": partner_id} if partner_id else {})}
        return await list_tasks(db, start, end, flt, include_overdue)

    @r.post("/tasks", status_code=201)
    async def create_task(body: TaskIn, user=Depends(get_user)):
        doc = {"id": new_id(), "title": body.title.strip(), "notes": body.notes.strip(), "date": day(body.date), "original_date": day(body.date),
               "staff_ids": list(dict.fromkeys(body.staff_ids)), "partner_ids": list(dict.fromkeys(body.partner_ids)), "status": "open",
               "moves": 0, "history": [{"action": "created", "at": now(), "by": actor(user)}], "created_by": actor(user),
               "created_at": now(), "updated_at": now()}
        await db[T].insert_one(dict(doc))
        text_people(db, msg=f"TEA: You've been assigned a new task for {doc['date']}. Open the calendar in the portal for details.",
                    category="calendar_task", trigger="calendar_assign", actor=user, related={"type": "sch_task", "id": doc["id"]},
                    user_ids=doc["staff_ids"], partner_ids=doc["partner_ids"], skip=[user.get("id")])
        return shape(doc)

    @r.patch("/tasks/{tid}")
    async def edit_task(tid: str, body: TaskPatch, user=Depends(get_user)):
        await get_task(db, tid)
        upd = {k: (v.strip() if isinstance(v, str) else list(dict.fromkeys(v))) for k, v in body.model_dump(exclude_none=True).items()}
        await db[T].update_one({"id": tid}, {"$set": {**upd, "updated_at": now()}, "$push": {"history": {"action": "edited", "at": now(), "by": actor(user)}}})
        return shape(await get_task(db, tid))

    @r.post("/tasks/{tid}/move")
    async def move_task(tid: str, body: MoveIn, user=Depends(get_user)):
        t = await get_task(db, tid)
        to = day(body.date)
        if t["status"] == "done":
            raise HTTPException(status_code=409, detail="This task is already done — reopen it first")
        await db[T].update_one({"id": tid}, {"$set": {"date": to, "status": "open", "updated_at": now()}, "$inc": {"moves": 1},
                                             "$push": {"history": {"action": "moved", "from": t["date"], "to": to, "at": now(), "by": actor(user),
                                                                   "note": body.note.strip() or None}}})
        return shape(await get_task(db, tid))

    @r.post("/tasks/{tid}/done")
    async def done_task(tid: str, body: Optional[NoteIn] = None, user=Depends(get_user)):
        return await set_status(db, await get_task(db, tid), "done", actor(user), (body or NoteIn()).note)

    @r.post("/tasks/{tid}/missed")
    async def miss_task(tid: str, body: Optional[NoteIn] = None, user=Depends(get_user)):
        return await set_status(db, await get_task(db, tid), "missed", actor(user), (body or NoteIn()).note)

    @r.post("/tasks/{tid}/reopen")
    async def reopen_task(tid: str, user=Depends(get_user)):
        return await set_status(db, await get_task(db, tid), "open", actor(user))

    @r.delete("/tasks/{tid}")
    async def delete_task(tid: str, user=Depends(get_user)):
        await get_task(db, tid)
        await db[T].update_one({"id": tid}, {"$set": {"deleted": True, "deleted_at": now(), "deleted_by": actor(user)}})
        return {"ok": True}

    return r


def build_partner(db, get_partner) -> APIRouter:
    from partner_engine.common import perm_dep  # noqa: PLC0415
    get_partner = perm_dep(db, get_partner, "view_tasks")
    """Partners see and check off only tasks assigned to them."""
    r = APIRouter()

    def who(p: dict) -> dict:
        return {"id": p["id"], "name": f"{p.get('first_name', '')} {p.get('last_name', '')}".strip(), "email": p.get("email"), "kind": "partner"}

    @r.get("/portal/partner/tasks")
    async def par_tasks(start: str, end: str, p=Depends(get_partner)):
        return await list_tasks(db, start, end, {"partner_ids": p["id"]})

    @r.post("/portal/partner/tasks/{tid}/done")
    async def par_done(tid: str, body: Optional[NoteIn] = None, p=Depends(get_partner)):
        return await set_status(db, await get_task(db, tid, {"partner_ids": p["id"]}), "done", who(p), (body or NoteIn()).note)

    @r.post("/portal/partner/tasks/{tid}/move")
    async def par_move(tid: str, body: MoveIn, p=Depends(get_partner)):
        t = await get_task(db, tid, {"partner_ids": p["id"]})
        if t["status"] == "done":
            raise HTTPException(status_code=409, detail="This task is already done — reopen it first")
        to = day(body.date)
        await db[T].update_one({"id": tid}, {"$set": {"date": to, "status": "open", "updated_at": now()}, "$inc": {"moves": 1},
                                             "$push": {"history": {"action": "moved", "from": t["date"], "to": to, "at": now(), "by": who(p),
                                                                   "note": body.note.strip() or None}}})
        return shape(await get_task(db, tid))

    @r.post("/portal/partner/tasks/{tid}/reopen")
    async def par_reopen(tid: str, p=Depends(get_partner)):
        return await set_status(db, await get_task(db, tid, {"partner_ids": p["id"]}), "open", who(p))

    return r
