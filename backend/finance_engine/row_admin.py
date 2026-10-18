"""Super-admin row tools for the resident file's money lists: edit, archive (out of balances), unarchive, hard delete.
Covers ledger lines, savings requests and Life Pass expenses (paychecks use their own edit/archive/delete tools)."""
from collections import defaultdict
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field

from .common import actor, now, require_super

KINDS = {"ledger": ("fin_transactions", {"amount", "description", "direction"}),
         "savings": ("fin_savings_requests", {"amount", "reason"}),
         "expense": ("fin_resident_expenses", {"amount", "category", "note", "spent_on"})}


class RowEdit(BaseModel):
    amount: Optional[float] = Field(default=None, gt=0, le=1_000_000)
    description: Optional[str] = Field(default=None, max_length=2000)
    direction: Optional[str] = None
    reason: Optional[str] = Field(default=None, max_length=2000)
    category: Optional[str] = Field(default=None, max_length=80)
    note: Optional[str] = Field(default=None, max_length=2000)
    spent_on: Optional[str] = None


class Why(BaseModel):
    reason: Optional[str] = Field(default="", max_length=1000)


async def rebuild_balances(db, rid: str) -> None:
    """Recompute each ledger row's running balance after rows were edited, archived or deleted."""
    bal = defaultdict(float)
    async for row in db.fin_transactions.find({"resident_id": rid}, {"_id": 1, "bucket": 1, "amount": 1, "direction": 1, "excluded_from_balance": 1}).sort("created_at", 1):
        if not row.get("excluded_from_balance"):
            bal[row["bucket"]] += row["amount"] if row["direction"] == "credit" else -row["amount"]
        await db.fin_transactions.update_one({"_id": row["_id"]}, {"$set": {"balance_after": round(bal[row["bucket"]], 2)}})


def build(db, get_user) -> APIRouter:
    r = APIRouter(prefix="/fin/rows", tags=["finance-row-admin"])

    async def _get(kind: str, rid_: str, user: dict) -> tuple:
        require_super(user, "edit, archive or delete money lines")
        if kind not in KINDS:
            raise HTTPException(status_code=404, detail="Unknown list")
        coll = KINDS[kind][0]
        doc = await db[coll].find_one({"id": rid_}, {"_id": 0})
        if not doc:
            raise HTTPException(status_code=404, detail="Line not found")
        return coll, doc

    async def _linked(doc: dict, kind: str) -> dict:
        return {"reference_id": doc["id"], "reference_type": "fin_savings_requests"} if kind == "savings" else None

    @r.patch("/{kind}/{row_id}")
    async def edit(kind: str, row_id: str, body: RowEdit, user=Depends(get_user)):
        coll, doc = await _get(kind, row_id, user)
        d = {k: v for k, v in body.model_dump(exclude_none=True).items() if k in KINDS[kind][1]}
        if "direction" in d and d["direction"] not in ("credit", "debit"):
            raise HTTPException(status_code=422, detail="Direction must be credit or debit")
        if not d:
            raise HTTPException(status_code=422, detail="Nothing to change")
        await db[coll].update_one({"id": row_id}, {"$set": {**d, "edited_at": now(), "edited_by": actor(user)},
                                                   "$push": {"edit_history": {"at": now(), "by": actor(user), "before": {k: doc.get(k) for k in d}}}})
        if kind == "ledger":
            await rebuild_balances(db, doc["resident_id"])
        return await db[coll].find_one({"id": row_id}, {"_id": 0})

    @r.post("/{kind}/{row_id}/archive")
    async def archive(kind: str, row_id: str, body: Why, user=Depends(get_user)):
        coll, doc = await _get(kind, row_id, user)
        stamp = {"archived": True, "archived_at": now(), "archived_by": actor(user), "archive_reason": (body.reason or "").strip()}
        await db[coll].update_one({"id": row_id}, {"$set": stamp})
        txq = {"id": row_id} if kind == "ledger" else await _linked(doc, kind)
        if txq:
            await db.fin_transactions.update_many({**txq, "excluded_from_balance": {"$ne": True}}, {"$set": {**stamp, "excluded_from_balance": True, "row_archived": True}})
            await rebuild_balances(db, doc["resident_id"])
        return {"ok": True}

    @r.post("/{kind}/{row_id}/unarchive")
    async def unarchive(kind: str, row_id: str, user=Depends(get_user)):
        coll, doc = await _get(kind, row_id, user)
        await db[coll].update_one({"id": row_id}, {"$set": {"archived": False}, "$unset": {"archived_at": 1, "archived_by": 1, "archive_reason": 1}})
        txq = {"id": row_id} if kind == "ledger" else await _linked(doc, kind)
        if txq:
            await db.fin_transactions.update_many({**txq, "row_archived": True}, {"$set": {"archived": False, "excluded_from_balance": False},
                                                                                  "$unset": {"row_archived": 1, "archived_at": 1, "archived_by": 1}})
            await rebuild_balances(db, doc["resident_id"])
        return {"ok": True}

    @r.delete("/{kind}/{row_id}")
    async def hard_delete(kind: str, row_id: str, confirm: str = Query(""), user=Depends(get_user)):
        coll, doc = await _get(kind, row_id, user)
        if confirm != "DELETE":
            raise HTTPException(status_code=422, detail="Type DELETE to permanently remove this line")
        await db[coll].delete_one({"id": row_id})
        txq = await _linked(doc, kind)
        if txq:
            await db.fin_transactions.delete_many(txq)
        await db.sys_deletion_log.insert_one({"kind": f"fin_row_{kind}", "row": doc, "by": actor(user), "at": now()})
        if kind == "ledger" or txq:
            await rebuild_balances(db, doc["resident_id"])
        return {"ok": True}

    return r
