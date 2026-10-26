"""Resident loans: add to a resident's loan balance or record a repayment, with a note. Only inside an open sit-down session,
only for super admins or staff given 'manage_loans' on the permissions board. Loan balance owed = −(loan bucket)."""
from typing import Literal, Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from resident_engine.access import has, is_sa
from .common import C, actor, derive_balances, history_entry, now, post_row, require_note, resident_or_404

PERM = "manage_loans"


class LoanIn(BaseModel):
    kind: Literal["add", "repay"]
    amount: float = Field(gt=0)
    note: str
    checkin_id: Optional[str] = None
    paycheck_id: Optional[str] = None


class PendingIn(BaseModel):
    action: Literal["add", "waive"]
    note: str
    checkin_id: str


def pending_q(rid: str) -> dict:
    """Penalties / restitution charges still sitting in the penalty bucket, waiting to be verified into the loan at a session."""
    return {"resident_id": rid, "bucket": "penalty", "type": "penalty", "direction": "debit", "voided": {"$ne": True},
            "excluded_from_balance": {"$ne": True}, "archived": {"$ne": True}, "to_loan": {"$exists": False}}


def _need(user: dict) -> None:
    if not has(user, PERM):
        raise HTTPException(status_code=403, detail="Only a super admin or staff with the Line of Credit permission can change line of credit balances")


async def straight_to_loc(db, user, t: dict, why: str) -> None:
    """A penalty-bucket charge goes onto the LOC on its own date (no verify step): balanced penalty credit + loan debit."""
    what = t.get("description") or "Penalty"
    ids = [(await post_row(db, user, resident_id=t["resident_id"], type="correction", bucket="penalty", amount=t["amount"], direction="credit",
                           description=f"Moved to line of credit · {what}", reason=why, original_txn_id=t["id"], reference_id=t["id"],
                           reference_type="penalty_verify", created_at=t["created_at"]))["id"]]
    ids.append((await post_row(db, user, resident_id=t["resident_id"], type="loan_taken", bucket="loan", amount=t["amount"], direction="debit",
                               description=f"Penalty added to line of credit · {what}", reason=why, reference_id=t.get("reference_id"),
                               reference_type="penalty_to_loc", original_txn_id=t["id"], created_at=t["created_at"]))["id"])
    await db[C["transactions"]].update_one({"id": t["id"]}, {"$set": {"to_loan": {"action": "add", "note": why, "by": actor(user), "at": now(), "txn_ids": ids}}})
    if t.get("reference_type") == "fin_penalties" and t.get("reference_id"):
        await db[C["penalties"]].update_one({"id": t["reference_id"], "status": "issued"}, {"$set": {
            "status": "paid", "reviewed_by": actor(user), "reviewed_at": now(), "review_notes": f"Added to line of credit · {why}"}})


def build(db, get_user) -> APIRouter:
    r = APIRouter(prefix="/fin/loans", tags=["finance-engine"])

    async def _view(rid: str) -> dict:
        rows = await db[C["transactions"]].find({"resident_id": rid, "bucket": "loan", "excluded_from_balance": {"$ne": True}},
                                                {"_id": 0, "id": 1, "type": 1, "amount": 1, "direction": 1, "description": 1, "reason": 1,
                                                 "created_by": 1, "created_at": 1, "balance_after": 1}).sort("created_at", -1).to_list(200)
        return {"balance": round(-(await derive_balances(rid, db))["loan"], 2), "rows": rows}

    @r.get("/{rid}")
    async def get_loan(rid: str, user=Depends(get_user)):
        _need(user)
        await resident_or_404(db, rid)
        return await _view(rid)

    async def _session(rid: str, cid: str) -> None:
        if not await db.re_checkins.find_one({"id": cid, "resident_id": rid, "status": "draft"}, {"_id": 1}):
            raise HTTPException(status_code=409, detail="The line of credit can only be changed inside an open sit-down session for this resident")

    @r.get("/{rid}/pending")
    async def pending(rid: str, user=Depends(get_user)):
        _need(user)
        return {"rows": await db[C["transactions"]].find(pending_q(rid), {"_id": 0, "legacy": 0}).sort("created_at", 1).to_list(200)}

    @r.post("/{rid}/pending/{tid}")
    async def verify_pending(rid: str, tid: str, body: PendingIn, user=Depends(get_user)):
        _need(user)
        note = require_note(body.note, "verify a charge")
        await _session(rid, body.checkin_id)
        t = await db[C["transactions"]].find_one_and_update({**pending_q(rid), "id": tid}, {"$set": {"to_loan": {"action": "claiming"}}}, projection={"_id": 0})
        if not t:
            raise HTTPException(status_code=409, detail="That charge was already verified — reload")
        what = t.get("description") or "Penalty"
        out = await post_row(db, user, resident_id=rid, type="correction", bucket="penalty", amount=t["amount"], direction="credit",
                             description=f"{'Moved to line of credit' if body.action == 'add' else 'Waived in session'} · {what}", reason=note,
                             original_txn_id=tid, reference_id=tid, reference_type="penalty_verify")
        ids = [out["id"]]
        if body.action == "add":
            ids.append((await post_row(db, user, resident_id=rid, type="loan_taken", bucket="loan", amount=t["amount"], direction="debit",
                                       description=f"Penalty added to line of credit · {what}", reason=note, reference_id=body.checkin_id,
                                       reference_type="sit_down_session", original_txn_id=tid))["id"])
        await db[C["transactions"]].update_one({"id": tid}, {"$set": {"to_loan": {"action": body.action, "note": note, "by": actor(user), "at": now(), "txn_ids": ids}}})
        if t.get("reference_type") == "fin_penalties" and t.get("reference_id"):
            await db[C["penalties"]].update_one({"id": t["reference_id"], "status": "issued"}, {"$set": {
                "status": "paid" if body.action == "add" else "waived", "reviewed_by": actor(user), "reviewed_at": now(),
                "review_notes": f"{'Added to line of credit' if body.action == 'add' else 'Waived'} in session · {note}"}})
        return {"pending": await pending(rid, user), "loan": await _view(rid)}

    @r.post("/{rid}", status_code=201)
    async def change_loan(rid: str, body: LoanIn, user=Depends(get_user)):
        _need(user)
        note = require_note(body.note, "change a line of credit balance")
        await resident_or_404(db, rid)
        if body.checkin_id or not is_sa(user):
            await _session(rid, body.checkin_id or "")
        amount = round(body.amount, 2)
        pc = body.paycheck_id and await db[C["paychecks"]].find_one({"id": body.paycheck_id, "resident_id": rid, "status": {"$ne": "voided"}, "archived": {"$ne": True}}, {"_id": 0, "id": 1, "status": 1})
        if body.paycheck_id and not pc:
            raise HTTPException(status_code=404, detail="Paycheck not found for this resident")
        if body.kind == "repay":
            owed = (await _view(rid))["balance"]
            if amount > owed + 0.005:
                raise HTTPException(status_code=422, detail=f"Repayment is more than the line of credit balance (${owed:,.2f})")
        await post_row(db, user, resident_id=rid, type="loan_taken" if body.kind == "add" else "loan_repaid", bucket="loan", amount=amount,
                       direction="debit" if body.kind == "add" else "credit", description=("Line of credit added" if body.kind == "add" else "Line of credit repayment") + f" · {note}",
                       reason=note, reference_id=body.checkin_id, reference_type="sit_down_session" if body.checkin_id else "super_admin_edit", **({"paycheck_id": pc["id"]} if pc else {}))
        if pc:
            what = f"Line of credit {'+' if body.kind == 'add' else '−'}${amount:,.2f} {'added' if body.kind == 'add' else 'repaid'} · {note}"
            await db[C["paychecks"]].update_one({"id": pc["id"]}, {"$push": {"history": history_entry(user, pc["status"], pc["status"], what)}})
        return await _view(rid)

    return r
