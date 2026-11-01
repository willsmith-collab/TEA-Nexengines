"""Super-admin row tools for the resident file's money lists: edit, archive (out of balances), unarchive, hard delete.
Covers ledger lines, savings requests and PACT Life Pass expenses (paychecks use their own edit/archive/delete tools)."""
from collections import defaultdict
from datetime import date
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field
from pymongo import UpdateOne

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


class Bulk(BaseModel):
    ids: list[str] = Field(min_length=1, max_length=500)
    reason: Optional[str] = Field(default="", max_length=1000)
    confirm: Optional[str] = ""


class Why(BaseModel):
    reason: Optional[str] = Field(default="", max_length=1000)


async def rebuild_balances(db, rid: str) -> None:
    """Recompute each ledger row's running balance after rows were edited, archived or deleted."""
    bal, ops = defaultdict(float), []
    async for row in db.fin_transactions.find({"resident_id": rid}, {"_id": 1, "bucket": 1, "amount": 1, "direction": 1, "excluded_from_balance": 1}).sort([("created_at", 1), ("id", 1)]):
        if not row.get("excluded_from_balance"):
            bal[row["bucket"]] += row["amount"] if row["direction"] == "credit" else -row["amount"]
        ops.append(UpdateOne({"_id": row["_id"]}, {"$set": {"balance_after": round(bal[row["bucket"]], 2)}}))
    if ops:
        await db.fin_transactions.bulk_write(ops, ordered=False)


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
        if kind == "ledger" and (doc.get("voided") or doc.get("void_of") or doc.get("original_txn_id") or doc.get("archived")):
            raise HTTPException(status_code=422, detail="Voided, correction and archived lines can't be edited — archive or delete them instead")
        if kind == "savings" and "amount" in d and doc.get("status") == "approved":
            raise HTTPException(status_code=422, detail="This request is approved and already on the ledger — edit or archive its ledger lines instead")
        if kind == "expense":
            from resident_engine.lifepass_money import EXPENSE_CATEGORIES  # noqa: PLC0415
            if "category" in d and d["category"] not in EXPENSE_CATEGORIES:
                raise HTTPException(status_code=422, detail=f"Category must be one of: {', '.join(EXPENSE_CATEGORIES)}")
            if "spent_on" in d:
                try:
                    date.fromisoformat(d["spent_on"])
                except ValueError:
                    raise HTTPException(status_code=422, detail="Date must be YYYY-MM-DD") from None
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
            await db.fin_transactions.update_many({**txq, "excluded_from_balance": {"$ne": True}}, {"$set": {**stamp, "excluded_from_balance": True, "row_archived": f"{kind}:{row_id}"}})
            await rebuild_balances(db, doc["resident_id"])
        return {"ok": True}

    @r.post("/{kind}/{row_id}/unarchive")
    async def unarchive(kind: str, row_id: str, user=Depends(get_user)):
        coll, doc = await _get(kind, row_id, user)
        await db[coll].update_one({"id": row_id}, {"$set": {"archived": False}, "$unset": {"archived_at": 1, "archived_by": 1, "archive_reason": 1}})
        txq = {"id": row_id} if kind == "ledger" else await _linked(doc, kind)
        if txq:
            await db.fin_transactions.update_many({**txq, "row_archived": f"{kind}:{row_id}"}, {"$set": {"archived": False, "excluded_from_balance": False},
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
        linked = await db.fin_transactions.find(txq, {"_id": 0}).to_list(None) if txq else []
        if txq:
            await db.fin_transactions.delete_many(txq)
        await db.sys_deletion_log.insert_one({"kind": f"fin_row_{kind}", "row": doc, "linked_transactions": linked, "by": actor(user), "at": now()})
        if kind == "ledger" or txq:
            await rebuild_balances(db, doc["resident_id"])
        return {"ok": True}

    @r.post("/{kind}/bulk-archive")
    async def bulk_archive(kind: str, body: Bulk, user=Depends(get_user)):
        require_super(user, "archive money lines")
        if kind not in KINDS:
            raise HTTPException(status_code=404, detail="Unknown list")
        todo = await db[KINDS[kind][0]].distinct("id", {"id": {"$in": body.ids}, "archived": {"$ne": True}})
        for i in todo:
            await archive(kind, i, Why(reason=body.reason), user)
        return {"ok": True, "archived": len(todo)}

    @r.post("/{kind}/bulk-unarchive")
    async def bulk_unarchive(kind: str, body: Bulk, user=Depends(get_user)):
        require_super(user, "unarchive money lines")
        if kind not in KINDS:
            raise HTTPException(status_code=404, detail="Unknown list")
        todo = await db[KINDS[kind][0]].distinct("id", {"id": {"$in": body.ids}, "archived": True})
        for i in todo:
            await unarchive(kind, i, user)
        return {"ok": True, "unarchived": len(todo)}

    @r.post("/{kind}/bulk-delete")
    async def bulk_delete(kind: str, body: Bulk, user=Depends(get_user)):
        require_super(user, "delete money lines")
        if kind not in KINDS:
            raise HTTPException(status_code=404, detail="Unknown list")
        if body.confirm != "DELETE":
            raise HTTPException(status_code=422, detail="Type DELETE to permanently remove these lines")
        n = 0
        for i in body.ids:
            try:
                await hard_delete(kind, i, "DELETE", user)
                n += 1
            except HTTPException as e:
                if e.status_code != 404:
                    raise
        return {"ok": True, "deleted": n}

    return r
