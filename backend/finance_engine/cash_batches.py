"""Register batches: a super admin folds several money-out lines into one reimbursement check (memo + check #), or several
money-in lines into one bank deposit (memo + deposit slip #).
Display/grouping only — every line keeps its own amount and history, so the balance never changes."""
from datetime import datetime, timezone
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from .common import new_id

REG, BATCH = "fin_cash_register", "fin_cash_batches"
TRANSFERS = ("petty_replenish", "imprest_open", "cash_back", "payroll_float", "closeout_funding", "opening_balance", "opening_deposit")  # not bills


class BatchIn(BaseModel):
    kind: str = Field("check", pattern="^(check|deposit)$")
    account_id: str
    row_ids: list[str] = Field(min_length=2, max_length=200)
    memo: str = Field(min_length=2, max_length=300)
    check_number: str = Field("", max_length=40)
    date: Optional[str] = Field(None, pattern=r"^\d{4}-\d{2}-\d{2}$")


class ClearIn(BaseModel):
    cleared: bool


def _sa(user: dict) -> None:
    if user.get("role") != "super_admin" or user.get("preview_by") or user.get("login_as_by"):
        raise HTTPException(status_code=403, detail="Only a super admin can manage reimbursement batches")


def _who(user: dict) -> str:
    return user.get("name") or user.get("email")


async def batches_for(db, account_id: str) -> list:
    return await db[BATCH].find({"account_id": account_id, "undone_at": None}, {"_id": 0}).to_list(1000)


def build(db, get_user) -> APIRouter:
    r = APIRouter(prefix="/fin/cash/batches", tags=["finance-cash"])

    @r.post("", status_code=201)
    async def create(body: BatchIn, user=Depends(get_user)):
        _sa(user)
        ids = list(dict.fromkeys(body.row_ids))
        if len(ids) < 2:
            raise HTTPException(status_code=422, detail="Pick at least 2 different bills")
        rows = await db[REG].find({"id": {"$in": ids}, "account_id": body.account_id, "archived": {"$ne": True}}, {"_id": 0}).to_list(len(ids))
        if len(rows) != len(ids):
            raise HTTPException(status_code=422, detail="Some lines weren't found on this account")
        dep = body.kind == "deposit"
        if any((x["amount"] <= 0 if dep else x["amount"] >= 0) or x["kind"] in TRANSFERS for x in rows):
            raise HTTPException(status_code=422, detail="Only money-in lines can go in a deposit batch" if dep
                                else "Only money-out bills can go in a reimbursement batch (not transfers or cash-backs)")
        if any(x.get("batch_id") for x in rows):
            raise HTTPException(status_code=409, detail="One of those lines is already in a batch")
        total = round(sum(x["amount"] for x in rows), 2)
        b = {"id": new_id(), "kind": body.kind, "account_id": body.account_id, "row_ids": ids, "memo": body.memo.strip(), "check_number": body.check_number.strip(),
             "date": body.date or max(x["date"] for x in rows), "total": total, "count": len(ids), "by": _who(user),
             "at": datetime.now(timezone.utc).isoformat(), "undone_at": None}
        got = await db[REG].update_many({"id": {"$in": ids}, "batch_id": {"$exists": False}}, {"$set": {"batch_id": b["id"]}})
        if got.modified_count != len(ids):  # someone batched one of them at the same moment
            await db[REG].update_many({"batch_id": b["id"]}, {"$unset": {"batch_id": ""}})
            raise HTTPException(status_code=409, detail="One of those lines is already in a batch")
        await db[BATCH].insert_one(dict(b))
        return b

    @r.delete("/{bid}")
    async def undo(bid: str, user=Depends(get_user)):
        _sa(user)
        b = await db[BATCH].find_one({"id": bid, "undone_at": None}, {"_id": 0})
        if not b:
            raise HTTPException(status_code=404, detail="Batch not found")
        await db[REG].update_many({"batch_id": bid}, {"$unset": {"batch_id": ""}})
        await db[BATCH].update_one({"id": bid}, {"$set": {"undone_at": datetime.now(timezone.utc).isoformat(), "undone_by": _who(user)}})
        return {"ok": True, "count": b["count"]}

    @r.post("/{bid}/cleared")
    async def cleared(bid: str, body: ClearIn, user=Depends(get_user)):
        """The one check cleared the bank: mark every line it covers."""
        b = await db[BATCH].find_one({"id": bid, "undone_at": None}, {"_id": 0})
        if not b:
            raise HTTPException(status_code=404, detail="Batch not found")
        ts = datetime.now(timezone.utc).isoformat()
        await db[REG].update_many({"batch_id": bid}, {"$set": {"cleared": body.cleared, "cleared_at": ts if body.cleared else None, "cleared_by": _who(user) if body.cleared else None}})
        return {"ok": True}

    return r
