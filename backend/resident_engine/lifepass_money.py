"""PACT Life Pass app — money screens. Resident (portal token): balances, savings, paychecks (self-report), withdrawal requests, expenses.
Staff (Bearer): withdrawal approval queue. Paychecks and withdrawals reuse the Finance Engine's own routes; money only moves when staff approve."""
from datetime import date
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from finance_engine.box_truth import display_balances
from finance_engine.common import C as FC, derive_balances
from finance_engine.paychecks import PaycheckIn, Split
from finance_engine.paychecks import build as build_paychecks
from finance_engine.paychecks_owed import CreateIn as OwedIn, owed_rows
from finance_engine.paychecks_owed import build as build_owed
from finance_engine.savings import RequestIn, ReviewIn
from finance_engine.savings import build as build_savings

from .common import C, new_id, now
from .lp_common import ep, resident_actor, staff_resident, token_resident
from .portal import acting_staff, staff_stamp

EXPENSES = "fin_resident_expenses"
REVIEW_MSG = "Your balance is being reviewed by your case manager. Check back soon."
EXPENSE_CATEGORIES = ("food", "transportation", "phone", "clothing", "hygiene", "medical", "debt", "family", "entertainment", "other")


class PaycheckAppIn(BaseModel):
    pay_period_start: str
    pay_period_end: str
    employer: str = ""
    gross_amount: float = Field(gt=0)
    split: Optional[Split] = None
    notes: str = ""
    line_id: Optional[str] = None


class WithdrawIn(BaseModel):
    amount: float = Field(gt=0)
    reason: str
    request_type: str = "withdrawal"


class ExpenseIn(BaseModel):
    amount: float = Field(gt=0, le=100000)
    note: str = Field(default="", max_length=500)
    category: str = "other"
    spent_on: Optional[str] = None


class FinReviewIn(BaseModel):
    on: bool


def under_review(res: dict) -> bool:
    """Resident sees no money while staff review their balance; staff sessions still see everything."""
    return bool(res.get("financial_review")) and not acting_staff()


def build(db, get_user) -> APIRouter:
    r = APIRouter(prefix="/lp", tags=["life-pass-money"])

    async def money_resident(token: Optional[str]) -> dict:
        res = await token_resident(db, token)
        if under_review(res):
            raise HTTPException(status_code=423, detail=REVIEW_MSG)
        return res

    @r.get("/portal/resident/financial-review")
    async def review_status(token: Optional[str] = None):
        res = await token_resident(db, token)
        return {"on": under_review(res), "staff_view": bool(res.get("financial_review") and acting_staff()), "message": REVIEW_MSG}

    @r.get("/residents/{rid}/financial-review")
    async def review_get(rid: str, user=Depends(get_user)):
        await staff_resident(db, user, rid)
        res = await db[C["residents"]].find_one({"id": rid}, {"_id": 0, "financial_review": 1, "financial_review_at": 1, "financial_review_by": 1})
        return {"on": bool(res.get("financial_review")), "at": res.get("financial_review_at"), "by": res.get("financial_review_by")}

    @r.put("/residents/{rid}/financial-review")
    async def review_set(rid: str, body: FinReviewIn, user=Depends(get_user)):
        if user.get("role") in ("partner_user", "resident"):
            raise HTTPException(status_code=403, detail="Only staff can change Financial Review")
        await staff_resident(db, user, rid)
        from .access import history_entry  # noqa: PLC0415
        from .common import actor  # noqa: PLC0415
        old = await db[C["residents"]].find_one({"id": rid}, {"_id": 0, "financial_review": 1})
        await db[C["residents"]].update_one({"id": rid}, {"$set": {"financial_review": body.on, "financial_review_at": now(), "financial_review_by": actor(user)},
                                                        "$push": {"history": history_entry(user, "financial_review", bool(old.get("financial_review")), body.on,
                                                                                           "Financial review turned on" if body.on else "Financial review turned off")}})
        return await review_get(rid, user)
    pay, sav = build_paychecks(db, get_user), build_savings(db, get_user)
    submit_paycheck, submit_request = ep(pay, "submit_paycheck"), ep(sav, "submit_request")
    owed_create = ep(build_owed(db, get_user), "create_one")

    async def _prefill(rid: str) -> Optional[dict]:
        rows = [x for x in await owed_rows(db, [rid]) if not x["legacy"]]
        if not rows:
            return None
        x = rows[-1]  # oldest invoice line still waiting for a paycheck
        return {"line_id": x["line_id"], "invoice_number": x["invoice_number"], "vendor_name": x["vendor_name"], "pay_period_start": x["period_start"],
                "pay_period_end": x["period_end"], "employer": x["vendor_name"], "gross_amount": x["line_pay"], "split": x["split"],
                "locked": ["gross_amount", "rent", "case_management"], "waiting": len(rows)}

    async def _from_invoice(res: dict, body: PaycheckAppIn) -> dict:
        row = next((x for x in await owed_rows(db, [res["id"]]) if x["line_id"] == body.line_id and not x["legacy"]), None)
        if not row:
            raise HTTPException(status_code=409, detail="This invoice paycheck was already logged. Reload.")
        split = {k: round(v, 2) for k, v in (body.split or Split(**row["split"])).model_dump().items()}
        if abs(round(body.gross_amount, 2) - row["line_pay"]) > 0.005:
            raise HTTPException(status_code=422, detail=f"The check amount comes from the invoice (${row['line_pay']:,.2f}) and can't be changed")
        for k, label in (("rent", "Rent"), ("case_management", "PACT Fee")):
            if abs(split[k] - row["split"][k]) > 0.005:
                raise HTTPException(status_code=422, detail=f"{label} is set from the invoice (${row['split'][k]:,.2f}) and can't be changed")
        if split.get("loan"):
            raise HTTPException(status_code=422, detail="Only Cash in Hand can be moved — to Savings or Tithe")
        doc = await owed_create(line_id=row["line_id"], body=OwedIn(split=Split(**split)), user=resident_actor(res))
        await db[FC["paychecks"]].update_one({"id": doc["id"]}, {"$set": {"source_app": "life_pass_app"}})
        return doc

    @r.get("/portal/resident/financials/paycheck-prefill")
    async def paycheck_prefill(token: Optional[str] = None):
        res = await money_resident(token)
        return {"prefill": await _prefill(res["id"])}
    approve, deny, void = ep(sav, "approve_request"), ep(sav, "deny_request"), ep(sav, "void_request")

    async def _paychecks(rid: str, limit: int = 100) -> list:
        return await db[FC["paychecks"]].find({"resident_id": rid, "status": {"$ne": "voided"}, "archived": {"$ne": True}}, {"_id": 0, "history": 0, "legacy": 0, "waterfall": 0}).sort("pay_period_end", -1).to_list(limit)

    async def _requests(rid: str) -> list:
        return await db[FC["savings_requests"]].find({"resident_id": rid}, {"_id": 0}).sort("created_at", -1).to_list(200)

    async def _expenses(rid: str, limit: int = 200) -> list:
        return await db[EXPENSES].find({"resident_id": rid, "deleted": {"$ne": True}, "archived": {"$ne": True}}, {"_id": 0}).sort("spent_on", -1).to_list(limit)

    def _month_total(rows: list) -> float:
        month = now()[:7]
        return round(sum(x["amount"] for x in rows if (x.get("spent_on") or "")[:7] == month), 2)

    @r.get("/portal/resident/financials/v2")
    async def overview(token: Optional[str] = None):
        res = await money_resident(token)
        bal = await display_balances(res["id"], db)
        reqs, exp = await _requests(res["id"]), await _expenses(res["id"])
        return {"balances": bal, "savings": bal["savings"], "checking": bal["checking"], "loan": bal["loan"],
                "recent_paychecks": await _paychecks(res["id"], 5), "pending_withdrawals": [x for x in reqs if x["status"] == "pending"],
                "expenses_this_month": _month_total(exp), "recent_expenses": exp[:5]}

    @r.get("/portal/resident/savings")
    async def savings(token: Optional[str] = None):
        res = await money_resident(token)
        bal = await display_balances(res["id"], db)
        reqs = await _requests(res["id"])
        pending = round(sum(x["amount"] for x in reqs if x["status"] == "pending"), 2)
        txns = await db[FC["transactions"]].find({"resident_id": res["id"], "bucket": "savings"}, {"_id": 0}).sort("created_at", -1).to_list(200)
        return {"balance": bal["savings"], "pending_withdrawals": pending, "available": round(max(bal["savings"] - pending, 0), 2),
                "transactions": txns, "requests": reqs}

    @r.get("/portal/resident/financials/paychecks")
    async def paychecks(token: Optional[str] = None):
        res = await money_resident(token)
        rows = await _paychecks(res["id"])
        return {"paychecks": rows, "rows": rows}

    @r.post("/portal/resident/financials/paychecks", status_code=201)
    async def report_paycheck(body: PaycheckAppIn, token: Optional[str] = None):
        raise HTTPException(status_code=410, detail="Paychecks are logged by staff in Paycheck Intake")
        res = await money_resident(token)
        if body.line_id:
            doc = await _from_invoice(res, body)
            doc.pop("history", None)
            return {"ok": True, "paycheck": doc}
        split = body.split or Split(checking=body.gross_amount)
        notes = body.notes.strip() or ("" if body.split else "Reported from the PACT Life Pass app — staff set the split when verifying")
        doc = await submit_paycheck(body=PaycheckIn(resident_id=res["id"], pay_period_start=body.pay_period_start, pay_period_end=body.pay_period_end,
                                                    employer=body.employer, gross_amount=body.gross_amount, split=split, notes=notes),
                                    user=resident_actor(res))
        await db[FC["paychecks"]].update_one({"id": doc["id"]}, {"$set": {"source_app": "life_pass_app"}})
        doc.pop("history", None)
        return {"ok": True, "paycheck": doc}

    @r.get("/portal/savings/withdrawal-history")
    async def withdrawal_history(token: Optional[str] = None):
        res = await money_resident(token)
        rows = await _requests(res["id"])
        return {"requests": rows, "rows": rows}

    @r.post("/portal/savings/request-withdrawal", status_code=201)
    async def request_withdrawal(body: WithdrawIn, token: Optional[str] = None):
        res = await money_resident(token)
        info = await savings(token)
        if round(body.amount, 2) > info["available"]:
            raise HTTPException(status_code=422, detail=f"You can request up to ${info['available']:,.2f} right now")
        doc = await submit_request(body=RequestIn(resident_id=res["id"], request_type=body.request_type, amount=body.amount, reason=body.reason),
                                   user=resident_actor(res))
        await db[FC["savings_requests"]].update_one({"id": doc["id"]}, {"$set": {"source": "life_pass_app"}})
        return {"ok": True, "request": doc}

    @r.get("/portal/resident/financials/expenses")
    async def expenses(token: Optional[str] = None):
        res = await money_resident(token)
        rows = await _expenses(res["id"])
        return {"expenses": rows, "rows": rows, "this_month_total": _month_total(rows), "categories": list(EXPENSE_CATEGORIES)}

    @r.post("/portal/resident/financials/expenses", status_code=201)
    async def add_expense(body: ExpenseIn, token: Optional[str] = None):
        res = await money_resident(token)
        if body.category not in EXPENSE_CATEGORIES:
            raise HTTPException(status_code=422, detail=f"category must be one of {list(EXPENSE_CATEGORIES)}")
        try:
            spent = date.fromisoformat((body.spent_on or now())[:10]).isoformat()
        except ValueError as e:
            raise HTTPException(status_code=422, detail="spent_on must be a date like 2026-06-14") from e
        doc = {"id": new_id(), "resident_id": res["id"], "amount": round(body.amount, 2), "category": body.category, "note": body.note.strip(),
               "spent_on": spent, "source": "life_pass_app", "created_at": now(), **staff_stamp()}
        await db[EXPENSES].insert_one(dict(doc))
        return {"ok": True, "expense": doc}

    @r.delete("/portal/resident/financials/expenses/{xid}")
    async def delete_expense(xid: str, token: Optional[str] = None):
        res = await money_resident(token)
        out = await db[EXPENSES].update_one({"id": xid, "resident_id": res["id"], "deleted": {"$ne": True}}, {"$set": {"deleted": True, "deleted_at": now()}})
        if not out.modified_count:
            raise HTTPException(status_code=404, detail="Expense not found")
        return {"ok": True}

    @r.get("/residents/{rid}/financial/expenses")
    async def staff_expenses(rid: str, view: str = "active", user=Depends(get_user)):
        await staff_resident(db, user, rid)
        arch = {"active": {"archived": {"$ne": True}}, "archived": {"archived": True}}.get(view, {})
        rows = await db[EXPENSES].find({"resident_id": rid, "deleted": {"$ne": True}, **arch}, {"_id": 0}).sort("spent_on", -1).to_list(500)
        return {"expenses": rows, "this_month_total": _month_total(rows)}

    @r.get("/admin/savings-withdrawal-requests")
    async def queue(status: Optional[str] = None, user=Depends(get_user)):  # noqa: ARG001
        from .archive import archived_ids, not_archived  # noqa: PLC0415
        rows = await db[FC["savings_requests"]].find({**({"status": status} if status else {}), **not_archived(await archived_ids(db))}, {"_id": 0}).sort("created_at", -1).to_list(1000)
        names = {x["id"]: f"{x.get('preferred_name') or x.get('first_name', '')} {x.get('last_name', '')}".strip()
                 async for x in db[C["residents"]].find({"id": {"$in": list({x["resident_id"] for x in rows})}}, {"_id": 0, "id": 1, "first_name": 1,
                                                                                                              "last_name": 1, "preferred_name": 1})}
        rows = [{**x, "resident_name": names.get(x["resident_id"])} for x in rows]
        return {"requests": rows, "rows": rows, "pending": sum(1 for x in rows if x["status"] == "pending")}

    @r.api_route("/admin/savings-withdrawal-requests/{req_id}/approve", methods=["POST", "PATCH"])
    async def approve_req(req_id: str, body: Optional[ReviewIn] = None, user=Depends(get_user)):
        return await approve(req_id=req_id, body=body, user=user)

    @r.api_route("/admin/savings-withdrawal-requests/{req_id}/deny", methods=["POST", "PATCH"])
    async def deny_req(req_id: str, body: ReviewIn, user=Depends(get_user)):
        return await deny(req_id=req_id, body=body, user=user)

    @r.api_route("/admin/savings-withdrawal-requests/{req_id}/void", methods=["POST", "PATCH"])
    async def void_req(req_id: str, body: Optional[ReviewIn] = None, user=Depends(get_user)):
        return await void(req_id=req_id, body=body, user=user)

    return r
