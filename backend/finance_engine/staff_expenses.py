"""fin_staff_expenses — reimbursable staff expenses: draft → submitted → approved → reimbursed (denied / voided)."""
from typing import Optional

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from .common import post_row
from .workflow import build_workflow_router, count_sum, is_super, stamp, void_transition

CATEGORIES = ("mileage", "supplies", "meals", "transportation", "other")
STATUSES = ("draft", "submitted", "approved", "reimbursed", "denied", "voided")
REF = "staff_expense"


class ExpenseIn(BaseModel):
    staff_id: Optional[str] = None
    expense_date: str
    category: str
    description: str
    amount: float = Field(gt=0)


async def _create(db, body: ExpenseIn, user: dict) -> dict:
    if body.category not in CATEGORIES:
        raise HTTPException(status_code=422, detail=f"category must be one of {list(CATEGORIES)}")
    if not body.description.strip():
        raise HTTPException(status_code=422, detail="A description is required")
    sid = body.staff_id if (is_super(user) and body.staff_id) else user["id"]
    if not await db.users.find_one({"id": sid}, {"_id": 1}):
        raise HTTPException(status_code=422, detail="Staff member not found")
    return {"staff_id": sid, "expense_date": body.expense_date, "category": body.category,
            "description": body.description.strip(), "amount": round(body.amount, 2), "receipt_url": None,
            "approved_by": None, "approved_at": None, "reimbursed_at": None, "denial_reason": None}


async def _reimburse(db, rec: dict, user: dict) -> None:
    await post_row(db, user, resident_id=None, type="disbursement", bucket="overhead", amount=rec["amount"],
                   direction="debit", description=f"Staff expense · {rec['category']} · {rec['description']}",
                   reference_id=rec["id"], reference_type=REF, staff_id=rec["staff_id"])


async def _summary(db, scope: dict) -> dict:
    return await count_sum(db, "staff_expenses", {**scope, "status": "submitted"}, "amount")


def build(db, get_user) -> APIRouter:
    return build_workflow_router(
        db, get_user, coll="staff_expenses", prefix="/fin/staff-expenses", label="Expense", ref_type=REF,
        create_model=ExpenseIn, on_create=_create, initial="draft", statuses=STATUSES, summary=_summary,
        owner_keys=("staff_id", "created_by"), url_field="receipt_url", sort=("expense_date", -1),
        transitions={
            "submit": {"frm": ("draft",), "to": "submitted", "sa": False, "owner_only": True},
            "approve": {"frm": ("submitted",), "to": "approved", "fields": stamp("approved_by", "approved_at")},
            "reimburse": {"frm": ("approved",), "to": "reimbursed", "fields": stamp("reimbursed_by", "reimbursed_at"),
                          "post": _reimburse},
            "deny": {"frm": ("submitted",), "to": "denied", "note": True, "note_field": "denial_reason"},
            "void": void_transition(("draft", "submitted", "approved", "reimbursed", "denied")),
        })
