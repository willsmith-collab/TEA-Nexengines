"""Resident archive (simplified from the old site): archive hides a resident everywhere, frees their bed, cancels upcoming
appointments, closes open homework and turns off portal sign-in (portal + PIN login require status "active").
Money, notes, conduct, signed documents and history are never touched; waiting documents are cancelled. Unarchive only flips status back to active."""
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel

from .access import has, history_entry, log_resident
from .common import C, actor, get_or_404, now, public_resident

ARCHIVE_REASONS = {
    "program_graduation": "Program graduation",
    "left_voluntarily": "Left voluntarily",
    "non_compliance": "Non-compliance",
    "relapse_transfer": "Relapse / transfer",
    "lost_contact": "Lost contact",
}
PERM = "archive_records"


def view_filter(view: str) -> dict:
    """Active / Archived / All roster filter shared by every resident list."""
    return {"status": "archived"} if view in ("archived", "inactive") else {} if view == "all" else {"status": {"$ne": "archived"}}


async def archived_ids(db) -> list:
    """Archived residents — kept out of every staff work list and to-do count."""
    return await db.re_residents.distinct("id", {"status": "archived"})


def not_archived(ids: list, key: str = "resident_id") -> dict:
    return {key: {"$nin": ids}} if ids else {}


def require_archiver(user: dict) -> None:
    if not has(user, PERM):
        raise HTTPException(status_code=403, detail="You need the 'Archive & unarchive records' permission")


class ArchiveIn(BaseModel):
    reason: str
    notes: Optional[str] = None


async def cascade(db, rid: str, user: dict, reason: str) -> dict:
    ts, who = now(), actor(user)
    note = f"Resident archived · {ARCHIVE_REASONS.get(reason, reason)}"
    rooms = await db[C["room_assignments"]].update_many({"resident_id": rid, "status": "active"}, {
        "$set": {"status": "ended", "move_out_date": ts[:10], "move_out_reason": note},
        "$push": {"history": {"at": ts, "actor": who, "from_status": "active", "to_status": "ended", "note": note}}})
    ev = db.sch_events
    upcoming = {"status": "active", "start_time": {"$gte": ts}, "assigned_resident_ids": rid}
    solo = await ev.update_many({**upcoming, "assigned_resident_ids": [rid]}, {
        "$set": {"status": "cancelled", "cancel_reason": note, "cancelled_at": ts, "cancelled_by": who, "auto_closed_on_archive": True}})
    group = await ev.update_many(upcoming, {"$pull": {"assigned_resident_ids": rid, "self_booked_resident_ids": rid},
                                            "$inc": {"current_enrollment": -1}, "$set": {"updated_at": ts}})
    hw = await db[C["homework_tasks"]].update_many(
        {"resident_id": rid, "status": {"$in": ["assigned", "pending_resident_response", "overdue"]}},
        {"$set": {"status": "closed", "closed_at": ts, "closed_by": who, "auto_closed_on_archive": True, "closed_reason": note}})
    docs = await db.doc_requests.update_many({"person_type": "resident", "person_id": rid, "status": "pending"},
                                             {"$set": {"status": "voided", "voided_at": ts, "void_reason": "Resident archived"}})
    return {"documents_cancelled": docs.modified_count, "beds_released": rooms.modified_count, "appointments_cancelled": solo.modified_count,
            "group_sessions_left": group.modified_count, "homework_closed": hw.modified_count}


async def archive_one(db, rid: str, user: dict, reason: str, notes: Optional[str] = None) -> dict:
    if reason not in ARCHIVE_REASONS:
        raise HTTPException(status_code=422, detail="Pick an archive reason")
    res = await get_or_404(db, "residents", rid, "Resident")
    if res["status"] == "archived":
        raise HTTPException(status_code=409, detail="Resident is already archived")
    notes = (notes or "").strip()[:4000] or None
    closed = await cascade(db, rid, user, reason)
    from finance_engine.archived_funds import sweep  # noqa: PLC0415
    closed["moved_to_archived_funds"] = await sweep(db, user, rid)
    await db[C["residents"]].update_one({"id": rid}, {"$set": {"funds_swept_at": now()}})
    ts = now()
    await log_resident(db, rid, history_entry(user, "status", res["status"], "archived",
                                              f"Archived · {ARCHIVE_REASONS[reason]}" + (f" · {notes}" if notes else "")), {
        "status": "archived", "archived_at": ts, "archived_by": actor(user), "archive_reason": reason, "archive_notes": notes,
        "archive_closed": closed, "previous_status": res["status"], "previous_housing": res.get("housing"), "housing": None,
        "updated_at": ts, "updated_by": actor(user)})
    return closed


async def unarchive_one(db, rid: str, user: dict) -> None:
    res = await get_or_404(db, "residents", rid, "Resident")
    if res["status"] != "archived":
        raise HTTPException(status_code=409, detail="Resident is not archived")
    from finance_engine.archived_funds import restore  # noqa: PLC0415
    await restore(db, user, rid)
    await db[C["residents"]].update_one({"id": rid}, {"$set": {"funds_swept_at": None}})
    await log_resident(db, rid, history_entry(user, "status", "archived", "active", "Unarchived · returned to active"), {
        "status": "active", "unarchived_at": now(), "unarchived_by": actor(user), "updated_at": now(), "updated_by": actor(user)})


def build(db, get_user) -> APIRouter:
    r = APIRouter(prefix="/re/residents", tags=["resident-archive"])

    @r.get("/archive/reasons")
    async def reasons(user=Depends(get_user)):  # noqa: ARG001
        return {"reasons": [{"key": k, "label": v} for k, v in ARCHIVE_REASONS.items()], "can_archive": has(user, PERM)}

    @r.post("/{rid}/archive")
    async def archive(rid: str, body: ArchiveIn, user=Depends(get_user)):
        require_archiver(user)
        closed = await archive_one(db, rid, user, body.reason, body.notes)
        return {**public_resident(await get_or_404(db, "residents", rid, "Resident")), "closed": closed}

    @r.post("/{rid}/unarchive")
    async def unarchive(rid: str, user=Depends(get_user)):
        require_archiver(user)
        await unarchive_one(db, rid, user)
        return public_resident(await get_or_404(db, "residents", rid, "Resident"))

    return r


async def migrate_exited(db) -> None:
    """One-time: residents marked exited become archived, with the old site's reason when we have it."""
    res = db[C["residents"]]
    async for x in res.find({"status": "exited"}, {"_id": 0, "id": 1}):
        old = await db.residents.find_one({"id": x["id"]}, {"_id": 0, "archive_reason": 1, "archived_at": 1, "archived_by_email": 1, "archive_notes": 1})
        old = old or {}
        reason = old.get("archive_reason") if old.get("archive_reason") in ARCHIVE_REASONS else None
        await res.update_one({"id": x["id"], "status": "exited"}, {"$set": {
            "status": "archived", "archive_reason": reason, "archive_notes": old.get("archive_notes"),
            "archived_at": old.get("archived_at"), "archived_by": {"email": old.get("archived_by_email")} if old.get("archived_by_email") else None,
            "previous_status": "exited"}, "$push": {"history": history_entry(None, "status", "exited", "archived", "Status migration (exited → archived)")}})
