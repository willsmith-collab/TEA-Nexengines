"""Reimbursement batches: a super admin folds several money-out lines on a register into one check (memo + check #).
Display/grouping only — every line keeps its own amount and history, so the balance never changes."""
from datetime import datetime, timezone
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from .common import new_id

REG, BATCH = "fin_cash_register", "fin_cash_batches"


class BatchIn(BaseModel):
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
        rows = await db[REG].find({"id": {"$in": ids}, "account_id": body.account_id, "archived": {"$ne": True}}, {"_id": 0}).to_list(len(ids))
        if len(rows) != len(ids):
            raise HTTPException(status_code=422, detail="Some lines weren't found on this account")
        if any(x["amount"] >= 0 for x in rows):
            raise HTTPException(status_code=422, detail="Only money-out lines can go in a reimbursement batch")
        if any(x.get("batch_id") for x in rows):
            raise HTTPException(status_code=409, detail="One of those lines is already in a batch")
        total = round(sum(x["amount"] for x in rows), 2)
        b = {"id": new_id(), "account_id": body.account_id, "row_ids": ids, "memo": body.memo.strip(), "check_number": body.check_number.strip(),
             "date": body.date or max(x["date"] for x in rows), "total": total, "count": len(ids), "by": _who(user),
             "at": datetime.now(timezone.utc).isoformat(), "undone_at": None}
        await db[BATCH].insert_one(dict(b))
        await db[REG].update_many({"id": {"$in": ids}}, {"$set": {"batch_id": b["id"]}})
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
