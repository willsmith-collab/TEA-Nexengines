"""Conduct ledger — NCN (Non Compliance Notice) entries per resident, each with a $10 restitution, with a 100-point conduct score. Standalone Resident Engine card."""
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from .access import has, require_cm, resident_for
from .common import C, actor, new_id, now

START_SCORE = 100
NCN_AMOUNT = 10.0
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

    async def _void_restitution(d: dict, user, reason: str) -> None:
        """The NCN's $10 comes off too — unless a session already added it to the loan (then fix it on the loan)."""
        from finance_engine.common import reverse_row  # noqa: PLC0415
        pen = d.get("penalty_id") and await db.fin_penalties.find_one({"id": d["penalty_id"], "status": "issued"}, {"_id": 0})
        txn = pen and await db.fin_transactions.find_one({"id": pen["ledger_txn_id"], "voided": {"$ne": True}, "to_loan": {"$exists": False}}, {"_id": 0})
        if txn:
            await reverse_row(db, user, txn, reason, "NCN voided · restitution removed")
            await db.fin_penalties.update_one({"id": pen["id"]}, {"$set": {"status": "voided", "voided": True, "reviewed_by": actor(user), "reviewed_at": now(), "review_notes": reason}})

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
        from finance_engine.penalties import PenaltyIn, issue  # noqa: PLC0415
        did = new_id()
        pen = await issue(db, user, PenaltyIn(resident_id=body.resident_id, penalty_type="restitution", amount=NCN_AMOUNT,
                                              reason=f"NCN · {body.infraction_label.strip()}", reference_id=did, reference_type="re_conduct_ledger"))
        doc = {"id": did, **body.model_dump(), "recorded_by": actor(user), "voided": False, "created_at": now(), "penalty_id": pen["id"],
               "restitution": NCN_AMOUNT, "history": [_hist(user, None, "recorded", body.notes.strip())]}
        await L.insert_one(dict(doc))
        from sms_panel import fire_event  # noqa: PLC0415
        await fire_event(db, "ncn_notice", body.resident_id)
        return doc

    @r.patch("/{did}/void")
    async def void(did: str, body: VoidIn, user=Depends(get_user)):
        if not has(user, "void_ncn"):
            raise HTTPException(status_code=403, detail="Only a super admin or someone with the Void NCNs permission can void an NCN")
        if not body.reason.strip():
            raise HTTPException(status_code=422, detail="A reason is required to void an NCN")
        d: Optional[dict] = await L.find_one({"id": did}, {"_id": 0})
        if not d:
            raise HTTPException(status_code=404, detail="NCN not found")
        if d.get("voided"):
            raise HTTPException(status_code=409, detail="NCN is already voided")
        await L.update_one({"id": did, "voided": False}, {"$set": {"voided": True, "voided_by": actor(user), "voided_at": now()},
                                                         "$push": {"history": _hist(user, "recorded", "voided", body.reason.strip())}})
        await _void_restitution(d, user, body.reason.strip())
        return await L.find_one({"id": did}, {"_id": 0})

    return r
