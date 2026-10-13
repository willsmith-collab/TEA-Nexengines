"""fin_director_credits — discretionary director credits to a resident bucket: active → applied (or voided)."""
from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from .common import post_row, resident_or_404
from .workflow import build_workflow_router, count_sum, stamp, void_transition

CREDIT_BUCKETS = {"checking": "checking", "savings": "savings", "escrow": "escrow", "program_fee": "program_fee",
                  "case_management": "program_fee", "loan": "loan"}
STATUSES = ("active", "applied", "voided")
REF = "director_credit"


class CreditIn(BaseModel):
    resident_id: str
    credit_date: str
    bucket: str
    amount: float = Field(gt=0)
    reason: str


async def _create(db, body: CreditIn, user: dict) -> dict:
    if body.bucket not in CREDIT_BUCKETS:
        raise HTTPException(status_code=422, detail=f"bucket must be one of {list(CREDIT_BUCKETS)}")
    if not body.reason.strip():
        raise HTTPException(status_code=422, detail="A reason is required")
    await resident_or_404(db, body.resident_id)
    return {"resident_id": body.resident_id, "issued_by": user["id"], "credit_date": body.credit_date,
            "bucket": body.bucket, "amount": round(body.amount, 2), "reason": body.reason.strip(), "applied_at": None}


async def _apply(db, rec: dict, user: dict) -> None:
    await post_row(db, user, resident_id=rec["resident_id"], type="adjustment", bucket=CREDIT_BUCKETS[rec["bucket"]],
                   amount=rec["amount"], direction="credit", description=f"Director credit · {rec['reason']}",
                   reference_id=rec["id"], reference_type=REF, reason=rec["reason"])


async def _summary(db, scope: dict) -> dict:
    return await count_sum(db, "director_credits", {**scope, "status": "active"}, "amount")


def build(db, get_user) -> APIRouter:
    return build_workflow_router(
        db, get_user, coll="director_credits", prefix="/fin/director-credits", label="Director credit", ref_type=REF,
        create_model=CreditIn, on_create=_create, initial="active", statuses=STATUSES, summary=_summary, sa_only=True,
        sort=("credit_date", -1),
        transitions={
            "apply": {"frm": ("active",), "to": "applied", "fields": stamp("applied_by", "applied_at"), "post": _apply},
            "void": void_transition(("active", "applied")),
        })
