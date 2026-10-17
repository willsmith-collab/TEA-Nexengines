"""Conduct ledger — demerit notices per resident with a 100-point conduct score. Standalone Resident Engine card."""
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from .access import require_cm, require_sa, resident_for
from .common import C, actor, new_id, now

START_SCORE = 100
SIGNATURE = ("signed", "pending", "not_required")


class DemeritIn(BaseModel):
    resident_id: str
    incident_at: str
    infraction_label: str
    tier_label: str = ""
    points: int = Field(..., ge=1, le=25)
    notes: str = ""
    signature_status: str = "pending"


class VoidIn(BaseModel):
    reason: str


def _hist(user, frm, to, note):
    return {"at": now(), "actor": actor(user) if user else {"id": None, "name": "system", "email": None}, "from": frm, "to": to, "note": note}


def build(db, get_user) -> APIRouter:
    r = APIRouter(prefix="/re/conduct", tags=["resident-engine"])
    L = db[C["conduct_ledger"]]

    async def _score(rid: str) -> dict:
        rows = await L.find({"resident_id": rid, "archived": {"$ne": True}}, {"_id": 0}).sort([("incident_at", 1), ("created_at", 1)]).to_list(2000)
        score = START_SCORE
        for x in rows:
            x["score_before"] = score
            if not x.get("voided"):
                score -= x["points"]
            x["score_after"] = score
        live = [x for x in rows if not x.get("voided")]
        return {"start_score": START_SCORE, "score": score, "points": sum(x["points"] for x in live), "count": len(live), "entries": rows[::-1]}

    @r.get("/residents/{rid}")
    async def resident_conduct(rid: str, user=Depends(get_user)):
        await resident_for(db, user, rid)
        s = await _score(rid)
        s["incidents"] = await db[C["incidents"]].find({"resident_ids": rid}, {"_id": 0, "sms_attempts": 0}).sort("incident_date", -1).to_list(500)
        s["writeups"] = await db[C["documents"]].find({"resident_id": rid, "document_type": "demerit_writeup"},
                                                      {"_id": 0, "id": 1, "label": 1, "uploaded_at": 1, "status": 1}).to_list(200)
        return s

    @r.post("", status_code=201)
    async def record(body: DemeritIn, user=Depends(get_user)):
        require_cm(user)
        await resident_for(db, user, body.resident_id)
        if body.signature_status not in SIGNATURE:
            raise HTTPException(status_code=422, detail=f"signature_status must be one of {list(SIGNATURE)}")
        if not body.infraction_label.strip():
            raise HTTPException(status_code=422, detail="An infraction is required")
        doc = {"id": new_id(), **body.model_dump(), "recorded_by": actor(user), "voided": False, "created_at": now(),
               "history": [_hist(user, None, "recorded", body.notes.strip())]}
        await L.insert_one(dict(doc))
        return doc

    @r.patch("/{did}/void")
    async def void(did: str, body: VoidIn, user=Depends(get_user)):
        require_sa(user, "void demerits")
        if not body.reason.strip():
            raise HTTPException(status_code=422, detail="A reason is required to void a demerit")
        d: Optional[dict] = await L.find_one({"id": did}, {"_id": 0})
        if not d:
            raise HTTPException(status_code=404, detail="Demerit not found")
        if d.get("voided"):
            raise HTTPException(status_code=409, detail="Demerit is already voided")
        await L.update_one({"id": did, "voided": False}, {"$set": {"voided": True, "voided_by": actor(user), "voided_at": now()},
                                                         "$push": {"history": _hist(user, "recorded", "voided", body.reason.strip())}})
        return await L.find_one({"id": did}, {"_id": 0})

    return r
