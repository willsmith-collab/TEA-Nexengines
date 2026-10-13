"""fin_fund_requests — resident discretionary fund requests: pending → approved → disbursed (denied / voided)."""
from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from .common import actor, now, post_row, resident_or_404
from .workflow import build_workflow_router, count_sum, void_transition

STATUSES = ("pending", "approved", "denied", "disbursed", "voided")
REF = "fund_request"


class FundIn(BaseModel):
    resident_id: str
    request_date: str
    purpose: str
    amount_requested: float = Field(gt=0)
    notes: str = ""


async def _create(db, body: FundIn, user: dict) -> dict:
    if not body.purpose.strip():
        raise HTTPException(status_code=422, detail="A purpose is required")
    await resident_or_404(db, body.resident_id)
    return {"resident_id": body.resident_id, "request_date": body.request_date, "purpose": body.purpose.strip(),
            "amount_requested": round(body.amount_requested, 2), "amount_approved": None, "notes": body.notes.strip(),
            "approved_by": None, "approved_at": None, "disbursed_at": None, "denial_reason": None}


async def _approve_fields(db, rec, body, user) -> dict:
    return {"amount_approved": round(body.amount if body.amount else rec["amount_requested"], 2),
            "approved_by": actor(user), "approved_at": now()}


async def _disburse(db, rec: dict, user: dict) -> None:
    await post_row(db, user, resident_id=None, type="disbursement", bucket="overhead", amount=rec["amount_approved"],
                   direction="debit", description=f"Fund request · {rec['purpose']}", reference_id=rec["id"],
                   reference_type=REF, resident_ref=rec["resident_id"])


async def _summary(db, scope: dict) -> dict:
    return await count_sum(db, "fund_requests", {**scope, "status": "pending"}, "amount_requested")


async def _disburse_fields(db, rec, body, user) -> dict:
    return {"disbursed_by": actor(user), "disbursed_at": now()}


def build(db, get_user) -> APIRouter:
    return build_workflow_router(
        db, get_user, coll="fund_requests", prefix="/fin/fund-requests", label="Fund request", ref_type=REF,
        create_model=FundIn, on_create=_create, initial="pending", statuses=STATUSES, summary=_summary,
        owner_keys=("created_by",), sort=("request_date", -1),
        transitions={
            "approve": {"frm": ("pending",), "to": "approved", "fields": _approve_fields},
            "deny": {"frm": ("pending",), "to": "denied", "note": True, "note_field": "denial_reason"},
            "disburse": {"frm": ("approved",), "to": "disbursed", "fields": _disburse_fields, "post": _disburse},
            "void": void_transition(("pending", "approved", "denied", "disbursed")),
        })
