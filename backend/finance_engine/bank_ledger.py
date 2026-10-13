"""fin_bank_ledger — standalone manual bank register for statement reconciliation.

Does NOT post to fin_transactions. unreconciled → reconciled (read-only), or voided (soft delete, unreconciled only).
"""
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from .common import C, history_entry, require_super
from .workflow import build_workflow_router, count_sum, stamp

STATUSES = ("unreconciled", "reconciled", "voided")
ACCOUNTS = ("operating", "reserve", "other")
TXN_TYPES = ("deposit", "withdrawal", "transfer", "fee", "adjustment")
REF = "bank_ledger"


class EntryIn(BaseModel):
    entry_date: str
    bank_account: str
    transaction_type: str
    description: str
    amount: float = Field(gt=0)
    ref_number: str = ""
    notes: str = ""


class EntryPatch(BaseModel):
    entry_date: Optional[str] = None
    bank_account: Optional[str] = None
    transaction_type: Optional[str] = None
    description: Optional[str] = None
    amount: Optional[float] = Field(default=None, gt=0)
    ref_number: Optional[str] = None
    notes: Optional[str] = None


def _validate(d: dict) -> dict:
    if "bank_account" in d and d["bank_account"] not in ACCOUNTS:
        raise HTTPException(status_code=422, detail=f"bank_account must be one of {list(ACCOUNTS)}")
    if "transaction_type" in d and d["transaction_type"] not in TXN_TYPES:
        raise HTTPException(status_code=422, detail=f"transaction_type must be one of {list(TXN_TYPES)}")
    if "description" in d and not d["description"].strip():
        raise HTTPException(status_code=422, detail="A description is required")
    return {k: (v.strip() if isinstance(v, str) else round(v, 2) if k == "amount" else v) for k, v in d.items()}


async def _create(db, body: EntryIn, user: dict) -> dict:
    return {**_validate(body.model_dump()), "reconciled": False, "reconciled_at": None, "reconciled_by": None,
            "voided": False}


async def _reconcile(db, rec, body, user) -> dict:
    return {"reconciled": True, **await stamp("reconciled_by", "reconciled_at")(db, rec, body, user)}


async def _void(db, rec, body, user) -> dict:
    return {"voided": True, **await stamp("voided_by", "voided_at")(db, rec, body, user)}


async def _summary(db, scope: dict) -> dict:
    return await count_sum(db, "bank_ledger", {**scope, "status": "unreconciled"}, "amount")


def build(db, get_user) -> APIRouter:
    r = build_workflow_router(
        db, get_user, coll="bank_ledger", prefix="/fin/bank-ledger", label="Bank entry", ref_type=REF,
        create_model=EntryIn, on_create=_create, initial="unreconciled", statuses=STATUSES, summary=_summary,
        sa_only=True, sort=("entry_date", -1), doc_locked=("reconciled", "voided"),
        transitions={
            "reconcile": {"frm": ("unreconciled",), "to": "reconciled", "fields": _reconcile},
            "void": {"frm": ("unreconciled",), "to": "voided", "note": True, "note_field": "void_reason",
                     "fields": _void},
        })

    @r.patch("/{rid}")
    async def edit_entry(rid: str, body: EntryPatch, user=Depends(get_user)):
        require_super(user, "edit bank entries")
        rec = await r.load(rid, user)
        if rec["status"] != "unreconciled":
            raise HTTPException(status_code=409, detail=f"Bank entry is {rec['status']} and read-only")
        upd = _validate(body.model_dump(exclude_none=True))
        if not upd:
            raise HTTPException(status_code=422, detail="Nothing to update")
        changed = ", ".join(f"{k}: {rec.get(k)} → {v}" for k, v in upd.items() if rec.get(k) != v)
        res = await db[C["bank_ledger"]].update_one({"id": rid, "status": "unreconciled"}, {
            "$set": upd, "$push": {"history": history_entry(user, "unreconciled", "unreconciled",
                                                            f"edited · {changed}" if changed else "edited")}})
        if not res.modified_count:
            raise HTTPException(status_code=409, detail="Bank entry changed — reload and try again")
        return r.view(await r.load(rid, user))

    return r
