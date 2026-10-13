from typing import Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel

from .common import C, PHASES, actor, get_or_404, new_id, now


class Transition(BaseModel):
    resident_id: str
    to_phase: str
    reason: Optional[str] = None


def build(db, get_user) -> APIRouter:
    r = APIRouter(prefix="/re/phase-history", tags=["resident-engine"])

    @r.get("")
    async def list_history(resident_id: str, user=Depends(get_user)):  # noqa: ARG001
        docs = await db[C["phase_history"]].find({"resident_id": resident_id}, {"_id": 0}) \
            .sort("changed_at", -1).to_list(500)
        return {"history": docs, "phases": PHASES}

    @r.post("", status_code=201)
    async def append(body: Transition, user=Depends(get_user)):
        if body.to_phase not in PHASES:
            raise HTTPException(status_code=422, detail=f"to_phase must be one of {PHASES}")
        res = await get_or_404(db, "residents", body.resident_id, "Resident")
        if res.get("current_phase") == body.to_phase:
            raise HTTPException(status_code=409, detail=f"Resident is already in Phase {body.to_phase}")
        ts = now()
        doc = {"id": new_id(), "resident_id": body.resident_id, "from_phase": res.get("current_phase"),
               "to_phase": body.to_phase, "reason": body.reason, "changed_by": actor(user),
               "changed_at": ts, "created_at": ts}
        await db[C["phase_history"]].insert_one(dict(doc))
        await db[C["residents"]].update_one({"id": body.resident_id},
                                            {"$set": {"current_phase": body.to_phase, "updated_at": ts}})
        return doc

    return r
