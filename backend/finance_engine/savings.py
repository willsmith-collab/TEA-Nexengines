"""fin_savings_requests — savings withdrawal/transfer requests with staff approval and ledger posting."""
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field

from .common import C, ENGINE, actor, derive_balances, get_or_404, new_id, now, post_row, resident_or_404

REQUEST_TYPES = {"withdrawal", "transfer"}
STATUSES = {"pending", "approved", "denied", "voided"}


class RequestIn(BaseModel):
    resident_id: str
    request_type: str
    amount: float = Field(gt=0)
    reason: str


class ReviewIn(BaseModel):
    review_notes: str = ""
    for_week: Optional[str] = None  # week ending this approval counts in; blank = the week it's approved


def build(db, get_user) -> APIRouter:
    r = APIRouter(prefix="/fin/savings", tags=["finance-engine"])

    async def _pending(rid: str) -> dict:
        req = await get_or_404(db, "savings_requests", rid, "Savings request")
        if req["status"] != "pending":
            raise HTTPException(status_code=409, detail=f"Request is already {req['status']}")
        return req

    async def _review(req_id: str, status: str, user: dict, notes: str, extra=None) -> dict:
        res = await db[C["savings_requests"]].update_one(
            {"id": req_id, "status": "pending"},
            {"$set": {"status": status, "reviewed_by": actor(user), "reviewed_at": now(), "review_notes": notes,
                      **(extra or {})}})
        if not res.modified_count:
            raise HTTPException(status_code=409, detail="Request changed — reload and try again")
        return await get_or_404(db, "savings_requests", req_id, "Savings request")

    @r.post("/requests", status_code=201)
    async def submit_request(body: RequestIn, user=Depends(get_user)):
        if body.request_type not in REQUEST_TYPES:
            raise HTTPException(status_code=422, detail=f"request_type must be one of {sorted(REQUEST_TYPES)}")
        if not body.reason.strip():
            raise HTTPException(status_code=422, detail="A reason is required")
        await resident_or_404(db, body.resident_id)
        ts = now()
        doc = {"id": new_id(), **body.model_dump(), "amount": round(body.amount, 2), "reason": body.reason.strip(),
               "status": "pending", "requested_at": ts, "requested_by": actor(user), "reviewed_by": None,
               "reviewed_at": None, "review_notes": None, "ledger_txn_ids": [], "engine_recommendation": ENGINE,
               "created_at": ts}
        await db[C["savings_requests"]].insert_one(dict(doc))
        return doc

    @r.get("/requests")
    async def list_requests(resident_id: Optional[str] = None, status: Optional[str] = None,
                            limit: int = Query(1000, ge=1, le=5000), view: str = "active", user=Depends(get_user)):  # noqa: ARG001
        if status and status not in STATUSES:
            raise HTTPException(status_code=422, detail=f"status must be one of {sorted(STATUSES)}")
        flt = {"archived": {"$ne": True}, **{k: v for k, v in {"resident_id": resident_id, "status": status}.items() if v}}
        if resident_id and view != "active":
            flt.pop("archived")
            if view == "archived":
                flt["archived"] = True
        if not resident_id:
            from resident_engine.archive import archived_ids, not_archived  # noqa: PLC0415
            flt.update(not_archived(await archived_ids(db)))
        return {"requests": await db[C["savings_requests"]].find(flt, {"_id": 0}).sort("created_at", -1).to_list(limit)}

    @r.patch("/requests/{req_id}/approve")
    async def approve_request(req_id: str, body: Optional[ReviewIn] = None, user=Depends(get_user)):
        req = await _pending(req_id)
        req = await _review(req_id, "approved", user, (body.review_notes if body else "").strip())
        rid, amt = req["resident_id"], req["amount"]
        available = max((await derive_balances(rid, db))["savings"], 0)
        from_savings = round(min(amt, available), 2)
        shortfall = round(amt - from_savings, 2)
        ref = {"reference_id": req_id, "reference_type": "fin_savings_requests"}
        if body and body.for_week:
            from .moves import _friday  # noqa: PLC0415
            ref["dues_week"] = _friday(body.for_week)
        rows = []
        if from_savings > 0:
            rows.append(await post_row(db, user, resident_id=rid, type="savings_withdrawal", bucket="savings",
                                       amount=from_savings, direction="debit",
                                       description=f"Savings {req['request_type']} · {req['reason']}", **ref))
        if shortfall > 0:
            rows.append(await post_row(db, user, resident_id=rid, type="loan_taken", bucket="loan", amount=shortfall,
                                       direction="debit", description="Savings shortfall carried to line of credit", **ref))
        if req["request_type"] == "transfer":
            rows.append(await post_row(db, user, resident_id=rid, type="transfer", bucket="checking", amount=amt,
                                       direction="credit", description=f"Transfer from savings · {req['reason']}",
                                       **ref))
        await db[C["savings_requests"]].update_one({"id": req_id}, {"$set": {"ledger_txn_ids": [x["id"] for x in rows]}})
        return {**req, "ledger_txn_ids": [x["id"] for x in rows], "ledger_rows": rows}

    @r.patch("/requests/{req_id}/deny")
    async def deny_request(req_id: str, body: ReviewIn, user=Depends(get_user)):
        if not body.review_notes.strip():
            raise HTTPException(status_code=422, detail="Review notes are required to deny a request")
        await _pending(req_id)
        return await _review(req_id, "denied", user, body.review_notes.strip())

    @r.patch("/requests/{req_id}/void")
    async def void_request(req_id: str, body: Optional[ReviewIn] = None, user=Depends(get_user)):
        if user.get("role") != "super_admin":
            raise HTTPException(status_code=403, detail="Only a super admin can void a request")
        await _pending(req_id)
        return await _review(req_id, "voided", user, (body.review_notes if body else "").strip())

    return r
