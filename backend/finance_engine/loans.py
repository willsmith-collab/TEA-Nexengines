"""Resident loans: add to a resident's loan balance or record a repayment, with a note. Only inside an open sit-down session,
only for super admins or staff given 'manage_loans' on the permissions board. Loan balance owed = −(loan bucket)."""
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from resident_engine.access import has
from .common import C, derive_balances, post_row, require_note, resident_or_404

PERM = "manage_loans"


class LoanIn(BaseModel):
    kind: Literal["add", "repay"]
    amount: float = Field(gt=0)
    note: str
    checkin_id: str


def _need(user: dict) -> None:
    if not has(user, PERM):
        raise HTTPException(status_code=403, detail="Only a super admin or staff with the Loans permission can change loan balances")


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

    @r.post("/{rid}", status_code=201)
    async def change_loan(rid: str, body: LoanIn, user=Depends(get_user)):
        _need(user)
        note = require_note(body.note, "change a loan balance")
        await resident_or_404(db, rid)
        if not await db.re_checkins.find_one({"id": body.checkin_id, "resident_id": rid, "status": "draft"}, {"_id": 1}):
            raise HTTPException(status_code=409, detail="Loans can only be changed inside an open sit-down session for this resident")
        amount = round(body.amount, 2)
        if body.kind == "repay":
            owed = (await _view(rid))["balance"]
            if amount > owed + 0.005:
                raise HTTPException(status_code=422, detail=f"Repayment is more than the loan balance (${owed:,.2f})")
        await post_row(db, user, resident_id=rid, type="loan_taken" if body.kind == "add" else "loan_repaid", bucket="loan", amount=amount,
                       direction="debit" if body.kind == "add" else "credit", description=("Loan added" if body.kind == "add" else "Loan repayment") + f" · {note}",
                       reason=note, reference_id=body.checkin_id, reference_type="sit_down_session")
        return await _view(rid)

    return r
