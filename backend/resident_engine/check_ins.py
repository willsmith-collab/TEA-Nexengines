from typing import Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel

from .common import C, actor, get_or_404, new_id, now

TYPES = {
    "room_ready": {"pass", "fail", "missed", "pending"},
    "schedule": {"pending", "confirmed", "canceled", "expired", "attended"},
    "wellness": {"good", "fair", "concern"},
}


class CheckInIn(BaseModel):
    resident_id: str
    type: str
    status: str
    notes: Optional[str] = None
    occurred_at: Optional[str] = None
    data: Optional[dict] = None


class CheckInPatch(BaseModel):
    status: Optional[str] = None
    notes: Optional[str] = None
    occurred_at: Optional[str] = None


def build(db, get_user) -> APIRouter:
    r = APIRouter(prefix="/re/check-ins", tags=["resident-engine"])

    @r.get("")
    async def list_check_ins(resident_id: str, type: Optional[str] = None, user=Depends(get_user)):  # noqa: A002, ARG001
        flt = {"resident_id": resident_id, "archived": {"$ne": True}, **({"type": type} if type else {})}
        docs = await db[C["check_ins"]].find(flt, {"_id": 0}).sort("occurred_at", -1).to_list(2000)
        return {"check_ins": docs, "types": {k: sorted(v) for k, v in TYPES.items()}}

    @r.post("/submit", status_code=201)
    async def submit(body: CheckInIn, user=Depends(get_user)):
        if body.type not in TYPES:
            raise HTTPException(status_code=422, detail=f"type must be one of {sorted(TYPES)}")
        if body.status not in TYPES[body.type]:
            raise HTTPException(status_code=422, detail=f"status for {body.type} must be one of {sorted(TYPES[body.type])}")
        await get_or_404(db, "residents", body.resident_id, "Resident")
        ts = now()
        doc = {"id": new_id(), "resident_id": body.resident_id, "type": body.type, "status": body.status,
               "notes": body.notes, "occurred_at": body.occurred_at or ts, "data": body.data or {},
               "recorded_by": actor(user), "created_at": ts}
        await db[C["check_ins"]].insert_one(dict(doc))
        return doc

    @r.patch("/{check_in_id}")
    async def update_check_in(check_in_id: str, body: CheckInPatch, user=Depends(get_user)):
        cur = await get_or_404(db, "check_ins", check_in_id, "Check-in")
        upd = body.model_dump(exclude_unset=True)
        if "status" in upd and upd["status"] not in TYPES[cur["type"]]:
            raise HTTPException(status_code=422, detail="Invalid status for this check-in type")
        await db[C["check_ins"]].update_one({"id": check_in_id}, {"$set": {**upd, "updated_at": now(),
                                                                           "updated_by": actor(user)}})
        return await get_or_404(db, "check_ins", check_in_id, "Check-in")

    @r.delete("/{check_in_id}")
    async def delete_check_in(check_in_id: str, user=Depends(get_user)):  # noqa: ARG001
        if not (await db[C["check_ins"]].delete_one({"id": check_in_id})).deleted_count:
            raise HTTPException(status_code=404, detail="Check-in not found")
        return {"ok": True}

    return r
