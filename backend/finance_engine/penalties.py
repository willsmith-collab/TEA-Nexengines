"""fin_penalties — NCN (stored as demerit), breach, restitution and forfeiture charges posted to the penalty bucket."""
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field

from .common import C, ENGINE, RESIDENTS, actor, get_or_404, new_id, now, post_row, resident_or_404

PENALTY_TYPES = ("demerit", "portal_breach", "restitution", "forfeiture")
STATUSES = ("issued", "paid", "waived", "voided")
REF = "fin_penalties"


class PenaltyIn(BaseModel):
    resident_id: str
    penalty_type: str
    amount: float = Field(gt=0)
    reason: str
    reference_id: Optional[str] = None
    reference_type: Optional[str] = None


class ReviewIn(BaseModel):
    review_notes: str = ""


async def issue(db, user, body: "PenaltyIn") -> dict:
    """Post the penalty-bucket debit and the fin_penalties doc (also used by incident NCNs)."""
    ts, pid = now(), new_id()
    row = await post_row(db, user, resident_id=body.resident_id, type="penalty", bucket="penalty",
                         amount=body.amount, direction="debit",
                         description=f"{body.penalty_type.replace('_', ' ').title()} · {body.reason.strip()}",
                         reference_id=pid, reference_type=REF)
    doc = {"id": pid, **body.model_dump(), "amount": round(body.amount, 2), "reason": body.reason.strip(),
           "status": "issued", "voided": False, "issued_by": actor(user), "issued_at": ts, "reviewed_by": None,
           "reviewed_at": None, "review_notes": None, "ledger_txn_id": row["id"], "engine_recommendation": ENGINE,
           "created_at": ts}
    await db[C["penalties"]].insert_one(dict(doc))
    return doc


class TextIn(BaseModel):
    message: str = Field(min_length=1, max_length=600)
    cc_staff_ids: list[str] = Field(default_factory=list, max_length=20)
    ncn: bool = False


def build(db, get_user) -> APIRouter:
    r = APIRouter(prefix="/fin/penalties", tags=["finance-engine"])

    async def _issued(pid: str) -> dict:
        pen = await get_or_404(db, "penalties", pid, "Penalty")
        if pen["status"] != "issued":
            raise HTTPException(status_code=409, detail=f"Penalty is already {pen['status']}")
        return pen

    async def _close(pen: dict, status: str, user: dict, notes: str, extra=None) -> dict:
        res = await db[C["penalties"]].update_one(
            {"id": pen["id"], "status": "issued"},
            {"$set": {"status": status, "reviewed_by": actor(user), "reviewed_at": now(), "review_notes": notes,
                      **(extra or {})}})
        if not res.modified_count:
            raise HTTPException(status_code=409, detail="Penalty changed — reload and try again")
        return await get_or_404(db, "penalties", pen["id"], "Penalty")

    async def _reverse(pen: dict, user: dict, notes: str, label: str) -> dict:
        row = await post_row(db, user, resident_id=pen["resident_id"], type="correction", bucket="penalty",
                             amount=pen["amount"], direction="credit", description=f"{label} · {pen['reason']}",
                             reference_id=pen["id"], reference_type=REF, reason=notes,
                             original_txn_id=pen["ledger_txn_id"], void_of=pen["ledger_txn_id"])
        await db[C["transactions"]].update_one({"id": pen["ledger_txn_id"]},
                                               {"$set": {"voided": True, "voided_by_txn": row["id"]}})
        return row

    def _notes(body: Optional[ReviewIn], required: bool) -> str:
        notes = (body.review_notes if body else "").strip()
        if required and not notes:
            raise HTTPException(status_code=422, detail="Review notes are required")
        return notes

    @r.post("", status_code=201)
    async def issue_penalty(body: PenaltyIn, user=Depends(get_user)):
        if body.penalty_type not in PENALTY_TYPES:
            raise HTTPException(status_code=422, detail=f"penalty_type must be one of {list(PENALTY_TYPES)}")
        if not body.reason.strip():
            raise HTTPException(status_code=422, detail="A reason is required")
        await resident_or_404(db, body.resident_id)
        return await issue(db, user, body)

    @r.get("")
    async def list_penalties(resident_id: Optional[str] = None, penalty_type: Optional[str] = None,
                             status: Optional[str] = None, limit: int = Query(1000, ge=1, le=5000),
                             user=Depends(get_user)):  # noqa: ARG001
        if penalty_type and penalty_type not in PENALTY_TYPES:
            raise HTTPException(status_code=422, detail=f"penalty_type must be one of {list(PENALTY_TYPES)}")
        if status and status not in STATUSES:
            raise HTTPException(status_code=422, detail=f"status must be one of {list(STATUSES)}")
        flt = {"archived": {"$ne": True}, **{k: v for k, v in {"resident_id": resident_id, "penalty_type": penalty_type, "status": status}.items() if v}}
        return {"penalties": await db[C["penalties"]].find(flt, {"_id": 0}).sort("created_at", -1).to_list(limit)}

    @r.get("/summary")
    async def penalty_summary(user=Depends(get_user)):
        if user.get("role") != "super_admin":
            raise HTTPException(status_code=403, detail="Super admin access required")
        out = {t: {s: {"count": 0, "amount": 0.0} for s in STATUSES} for t in PENALTY_TYPES}
        async for g in db[C["penalties"]].aggregate([{"$group": {"_id": {"t": "$penalty_type", "s": "$status"},
                                                                 "count": {"$sum": 1}, "amount": {"$sum": "$amount"}}}]):
            out[g["_id"]["t"]][g["_id"]["s"]] = {"count": g["count"], "amount": round(g["amount"], 2)}
        totals = {s: {"count": sum(out[t][s]["count"] for t in PENALTY_TYPES),
                      "amount": round(sum(out[t][s]["amount"] for t in PENALTY_TYPES), 2)} for s in STATUSES}
        return {"by_type": out, "totals": totals}

    @r.get("/c2c")
    async def c2c(rids: str = Query(..., max_length=20000), user=Depends(get_user)):  # noqa: ARG001
        from .c2c_compliance import compliance  # noqa: PLC0415
        from .c2c_review import overrides  # noqa: PLC0415
        from .c2c_warn import sms_states  # noqa: PLC0415
        ids = [x for x in rids.split(",") if x][:500]
        areas, sms, rev = await compliance(db, ids), await sms_states(db, ids), await overrides(db, ids)
        return {"areas": {k: {**v, "sms_state": sms.get(k, "blue"), "review": rev.get(k, {})} for k, v in areas.items()}}

    class ReviewPillIn(BaseModel):
        pill: str
        checked: bool

    @r.post("/c2c/{rid}/review")
    async def c2c_review(rid: str, body: ReviewPillIn, user=Depends(get_user)):
        """Staff Review: tick a pill green for this week (clears Friday midnight)."""
        from .c2c_review import set_review  # noqa: PLC0415
        return {"review": await set_review(db, user, rid, body.pill, body.checked)}

    @r.get("/c2c/staff")
    async def c2c_staff(user=Depends(get_user)):  # noqa: ARG001
        """Staff who can be copied on a text (active, with a mobile number)."""
        return {"staff": [{"id": u["id"], "name": u.get("name") or u["email"]} async for u in db.users.find(
            {"role": {"$in": ["staff", "super_admin"]}, "status": {"$ne": "disabled"}, "mobile_phone_number": {"$nin": [None, ""]}},
            {"_id": 0, "id": 1, "name": 1, "email": 1}).sort("name", 1)]}

    @r.post("/c2c/{rid}/text")
    async def c2c_text(rid: str, body: TextIn, user=Depends(get_user)):
        if user.get("role") in ("partner_user", "resident"):
            raise HTTPException(status_code=403, detail="Staff only")
        from .c2c_compliance import text_resident  # noqa: PLC0415
        if body.ncn:
            from resident_engine.access import has, is_sa  # noqa: PLC0415
            if not (is_sa(user) or has(user, "case_manager")):
                raise HTTPException(status_code=403, detail="Only Super Admins and case managers can give an NCN")
        return await text_resident(db, rid, body.message, user, body.cc_staff_ids, body.ncn)

    from .c2c_warn import WarnIn  # noqa: PLC0415

    @r.post("/c2c/warn")
    async def c2c_warn(body: WarnIn, user=Depends(get_user)):
        """One compliance-warning text per ticked resident (their own red pills); NCNs follow automatically after the deadline."""
        if user.get("role") in ("partner_user", "resident"):
            raise HTTPException(status_code=403, detail="Staff only")
        from .c2c_warn import send_warnings  # noqa: PLC0415
        return await send_warnings(db, user, body)

    @r.get("/c2c/{rid}/warn-preview")
    async def c2c_warn_preview(rid: str, deadline: str = Query(..., pattern=r"^\d{4}-\d{2}-\d{2}$"), user=Depends(get_user)):
        """The exact compliance-warning text this resident would get right now (nothing is sent)."""
        if user.get("role") in ("partner_user", "resident"):
            raise HTTPException(status_code=403, detail="Staff only")
        from .c2c_warn import FIX, live_pills, warning_sms, warning_text  # noqa: PLC0415
        res = await db[RESIDENTS].find_one({"id": rid}, {"_id": 0, "first_name": 1, "mobile_phone_enc": 1})
        if not res:
            raise HTTPException(status_code=404, detail="Resident not found")
        p = (await live_pills(db, [rid])).get(rid) or {}
        red = [k for k in FIX if p.get(k) is False]
        msg = warning_text(res.get("first_name") or "there", p, deadline) if red else None
        return {"message": msg, "sms": warning_sms(deadline) if red else None, "red": len(red), "chars": len(msg or ""), "has_phone": bool(res.get("mobile_phone_enc"))}

    @r.get("/c2c/{rid}/history")
    async def c2c_history(rid: str, user=Depends(get_user)):
        if user.get("role") in ("partner_user", "resident"):
            raise HTTPException(status_code=403, detail="Staff only")
        from .c2c_warn import history  # noqa: PLC0415
        return await history(db, rid)

    @r.get("/{pid}")
    async def get_penalty(pid: str, user=Depends(get_user)):  # noqa: ARG001
        return await get_or_404(db, "penalties", pid, "Penalty")

    @r.patch("/{pid}/pay")
    async def pay_penalty(pid: str, body: Optional[ReviewIn] = None, user=Depends(get_user)):
        pen = await _issued(pid)
        pen = await _close(pen, "paid", user, _notes(body, False))
        row = await post_row(db, user, resident_id=pen["resident_id"], type="payment", bucket="penalty",
                             amount=pen["amount"], direction="credit", description=f"Penalty paid · {pen['reason']}",
                             reference_id=pid, reference_type=REF)
        await db[C["penalties"]].update_one({"id": pid}, {"$set": {"payment_txn_id": row["id"]}})
        return {**pen, "payment_txn_id": row["id"]}

    @r.patch("/{pid}/waive")
    async def waive_penalty(pid: str, body: ReviewIn, user=Depends(get_user)):
        notes = _notes(body, True)
        pen = await _close(await _issued(pid), "waived", user, notes)
        row = await _reverse(pen, user, notes, "Penalty waived")
        await db[C["penalties"]].update_one({"id": pid}, {"$set": {"correction_txn_id": row["id"]}})
        return {**pen, "correction_txn_id": row["id"]}

    @r.patch("/{pid}/void")
    async def void_penalty(pid: str, body: ReviewIn, user=Depends(get_user)):
        if user.get("role") != "super_admin":
            raise HTTPException(status_code=403, detail="Only a super admin can void a penalty")
        notes = _notes(body, True)
        pen = await _close(await _issued(pid), "voided", user, notes, {"voided": True})
        row = await _reverse(pen, user, notes, "Penalty voided")
        await db[C["penalties"]].update_one({"id": pid}, {"$set": {"correction_txn_id": row["id"]}})
        return {**pen, "correction_txn_id": row["id"]}

    return r
