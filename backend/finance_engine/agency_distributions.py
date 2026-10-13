"""fin_agency_distributions — funds from/to external agencies: pending → processed (or voided). Org-level ledger rows."""
from typing import Optional

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from .common import post_row, resident_or_404
from .workflow import build_workflow_router, count_sum, stamp, void_transition

STATUSES = ("pending", "processed", "voided")
AGENCY_TYPES = ("government", "nonprofit", "grant", "other")
REF = "agency_distribution"


class DistIn(BaseModel):
    agency_name: str
    agency_type: str
    direction: str
    distribution_date: str
    amount: float = Field(gt=0)
    purpose: str
    resident_id: Optional[str] = None
    ref_number: str = ""
    notes: str = ""


async def _create(db, body: DistIn, user: dict) -> dict:
    if not body.agency_name.strip() or not body.purpose.strip():
        raise HTTPException(status_code=422, detail="Agency name and purpose are required")
    if body.agency_type not in AGENCY_TYPES:
        raise HTTPException(status_code=422, detail=f"agency_type must be one of {list(AGENCY_TYPES)}")
    if body.direction not in ("inbound", "outbound"):
        raise HTTPException(status_code=422, detail="direction must be 'inbound' or 'outbound'")
    if body.resident_id:
        await resident_or_404(db, body.resident_id)
    return {"agency_name": body.agency_name.strip(), "agency_type": body.agency_type, "direction": body.direction,
            "distribution_date": body.distribution_date, "amount": round(body.amount, 2),
            "purpose": body.purpose.strip(), "resident_id": body.resident_id or None,
            "ref_number": body.ref_number.strip(), "notes": body.notes.strip(), "processed_by": None,
            "processed_at": None}


async def _process(db, rec: dict, user: dict) -> None:
    inbound = rec["direction"] == "inbound"
    await post_row(db, user, resident_id=None, type="deposit" if inbound else "disbursement", bucket="overhead",
                   amount=rec["amount"], direction="credit" if inbound else "debit",
                   description=f"Agency {rec['direction']} · {rec['agency_name']} · {rec['purpose']}",
                   reference_id=rec["id"], reference_type=REF, flow=rec["direction"],
                   resident_ref=rec.get("resident_id"), effective_date=rec["distribution_date"])


async def _summary(db, scope: dict) -> dict:
    return await count_sum(db, "agency_distributions", {**scope, "status": "pending"}, "amount")


def build(db, get_user) -> APIRouter:
    return build_workflow_router(
        db, get_user, coll="agency_distributions", prefix="/fin/agency-distributions", label="Agency distribution",
        ref_type=REF, create_model=DistIn, on_create=_create, initial="pending", statuses=STATUSES,
        summary=_summary, sa_only=True, sort=("distribution_date", -1),
        transitions={
            "process": {"frm": ("pending",), "to": "processed", "fields": stamp("processed_by", "processed_at"),
                        "post": _process},
            "void": void_transition(("pending", "processed")),
        })
