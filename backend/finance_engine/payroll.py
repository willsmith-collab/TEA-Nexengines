"""fin_payroll — payroll runs per pay period: draft (editable lines) → approved (locked) → paid (or voided)."""
from typing import List, Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from .common import C, history_entry, pay_friday, post_row, require_super
from .workflow import build_workflow_router, count_sum, stamp, void_transition

STATUSES = ("draft", "approved", "paid", "voided")
REF = "payroll"


class LineIn(BaseModel):
    staff_id: str
    role: str = ""
    hours: float = Field(ge=0)
    rate: float = Field(ge=0)
    deductions: float = Field(0, ge=0)


class RunIn(BaseModel):
    period_start: str
    period_end: str
    pay_date: Optional[str] = None
    notes: str = ""
    line_items: List[LineIn] = []


class RunPatch(BaseModel):
    pay_date: Optional[str] = None
    notes: Optional[str] = None
    line_items: Optional[List[LineIn]] = None


async def _lines(db, items: List[LineIn]) -> dict:
    ids = {x.staff_id for x in items}
    if ids and await db.users.count_documents({"id": {"$in": list(ids)}}) != len(ids):
        raise HTTPException(status_code=422, detail="One or more staff members were not found")
    out = []
    for x in items:
        gross = round(x.hours * x.rate, 2)
        if x.deductions > gross:
            raise HTTPException(status_code=422, detail="Deductions cannot exceed gross pay")
        out.append({"staff_id": x.staff_id, "role": x.role.strip(), "hours": x.hours, "rate": round(x.rate, 2),
                    "gross": gross, "deductions": round(x.deductions, 2), "net": round(gross - x.deductions, 2)})
    return {"line_items": out, "total_gross": round(sum(x["gross"] for x in out), 2),
            "total_net": round(sum(x["net"] for x in out), 2)}


async def _create(db, body: RunIn, user: dict) -> dict:
    if body.period_start > body.period_end:
        raise HTTPException(status_code=422, detail="Period start must be on or before the end")
    return {"period_start": body.period_start, "period_end": body.period_end,
            "pay_date": body.pay_date or pay_friday(body.period_end, False), "notes": body.notes.strip(),
            **await _lines(db, body.line_items), "approved_by": None, "approved_at": None, "paid_at": None}


async def _approve_fields(db, rec, body, user) -> dict:
    if not rec["line_items"] or rec["total_gross"] <= 0:
        raise HTTPException(status_code=422, detail="Add at least one paid line item before approving")
    return await stamp("approved_by", "approved_at")(db, rec, body, user)


async def _pay(db, rec: dict, user: dict) -> None:
    for li in rec["line_items"]:
        if li["gross"] > 0:
            await post_row(db, user, resident_id=None, type="disbursement", bucket="payroll", amount=li["gross"],
                           direction="debit", description=f"Payroll {rec['period_start']}→{rec['period_end']}"
                                                          f" · {li.get('role') or 'staff'}",
                           reference_id=rec["id"], reference_type=REF, staff_id=li["staff_id"])


async def _summary(db, scope: dict) -> dict:
    return await count_sum(db, "payroll", {**scope, "status": "approved"}, "total_net")


def build(db, get_user) -> APIRouter:
    r = build_workflow_router(
        db, get_user, coll="payroll", prefix="/fin/payroll", label="Payroll run", ref_type=REF, create_model=RunIn,
        on_create=_create, initial="draft", statuses=STATUSES, summary=_summary, sa_only=True,
        sort=("period_start", -1),
        transitions={
            "approve": {"frm": ("draft",), "to": "approved", "fields": _approve_fields},
            "pay": {"frm": ("approved",), "to": "paid", "fields": stamp("paid_by", "paid_at"), "post": _pay},
            "void": void_transition(("draft", "approved", "paid")),
        })

    @r.patch("/{rid}")
    async def edit_run(rid: str, body: RunPatch, user=Depends(get_user)):
        require_super(user, "edit payroll runs")
        rec = await r.load(rid, user)
        if rec["status"] != "draft":
            raise HTTPException(status_code=409, detail="Line items are locked once the run leaves draft")
        upd = {k: v for k, v in {"pay_date": body.pay_date, "notes": body.notes}.items() if v is not None}
        if body.line_items is not None:
            upd.update(await _lines(db, body.line_items))
        res = await db[C["payroll"]].update_one({"id": rid, "status": "draft"}, {
            "$set": upd, "$push": {"history": history_entry(user, "draft", "draft", "edited")}})
        if not res.modified_count:
            raise HTTPException(status_code=409, detail="Payroll run changed — reload and try again")
        return (await r.names([r.view(await r.load(rid, user))]))[0]

    return r
