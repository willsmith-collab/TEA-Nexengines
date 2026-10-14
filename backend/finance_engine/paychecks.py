"""fin_paychecks — paycheck self-reporting, split verification, and ledger posting on verify."""
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field

from .common import C, ENGINE, actor, get_or_404, history_entry, new_id, now, post_row, require_note, resident_or_404

SOURCES = {"employer_paycheck": "paycheck_split", "outside_income": "outside_income"}
SPLIT_KEYS = ("tithe", "rent", "case_management", "savings", "checking")
SPLIT_BUCKET = {"rent": "escrow", "case_management": "program_fee", "savings": "savings", "checking": "checking"}
STATUSES = {"pending_verification", "verified", "flagged", "voided"}
EDITABLE = ("pending_verification", "flagged")


class Split(BaseModel):
    tithe: float = Field(0, ge=0)
    rent: float = Field(0, ge=0)
    case_management: float = Field(0, ge=0)
    savings: float = Field(0, ge=0)
    checking: float = Field(0, ge=0)


class PaycheckIn(BaseModel):
    resident_id: str
    pay_period_start: str
    pay_period_end: str
    employer: str = ""
    gross_amount: float = Field(gt=0)
    source: str = "employer_paycheck"
    split: Split
    notes: str = ""


class FlagIn(BaseModel):
    notes: str


class PaycheckPatch(BaseModel):
    pay_period_start: Optional[str] = None
    pay_period_end: Optional[str] = None
    employer: Optional[str] = None
    gross_amount: Optional[float] = Field(None, gt=0)
    split: Optional[Split] = None
    notes: Optional[str] = None
    reason: str


def _balanced(split: dict, gross: float) -> None:
    if abs(sum(split.values()) - gross) > 0.005:
        raise HTTPException(status_code=422, detail=f"Split must sum to the gross amount "
                                                    f"(${sum(split.values()):,.2f} ≠ ${gross:,.2f})")


async def _editable(db, pid: str) -> dict:
    pc = await get_or_404(db, "paychecks", pid, "Paycheck")
    if pc["status"] not in EDITABLE:
        raise HTTPException(status_code=409, detail=f"A {pc['status']} paycheck is locked — post a ledger correction instead")
    return pc


def _not_posted(pc: dict, what: str) -> None:
    if pc.get("ledger_already_posted"):
        raise HTTPException(status_code=409, detail=f"This paycheck's money is already in the ledger. Post a ledger correction before you {what} it")


def build(db, get_user) -> APIRouter:
    r = APIRouter(prefix="/fin/paychecks", tags=["finance-engine"])

    @r.post("", status_code=201)
    async def submit_paycheck(body: PaycheckIn, user=Depends(get_user)):
        if body.source not in SOURCES:
            raise HTTPException(status_code=422, detail=f"source must be one of {sorted(SOURCES)}")
        if body.pay_period_start > body.pay_period_end:
            raise HTTPException(status_code=422, detail="Pay period start must be on or before the end")
        split = {k: round(v, 2) for k, v in body.split.model_dump().items()}
        _balanced(split, body.gross_amount)
        await resident_or_404(db, body.resident_id)
        ts = now()
        doc = {"id": new_id(), **body.model_dump(), "gross_amount": round(body.gross_amount, 2), "split": split,
               "self_reported_at": ts, "self_reported_by": actor(user), "verified_by": None, "verified_at": None,
               "status": "pending_verification", "ledger_txn_ids": [], "engine_recommendation": ENGINE,
               "created_at": ts, "history": [history_entry(user, None, "pending_verification", "Submitted")]}
        await db[C["paychecks"]].insert_one(dict(doc))
        return doc

    @r.get("")
    async def list_paychecks(resident_id: Optional[str] = None, status: Optional[str] = None,
                             limit: int = Query(1000, ge=1, le=5000), user=Depends(get_user)):  # noqa: ARG001
        if status and status not in STATUSES:
            raise HTTPException(status_code=422, detail=f"status must be one of {sorted(STATUSES)}")
        flt = {k: v for k, v in {"resident_id": resident_id, "status": status}.items() if v}
        return {"paychecks": await db[C["paychecks"]].find(flt, {"_id": 0}).sort("created_at", -1).to_list(limit)}

    @r.get("/{pid}")
    async def get_paycheck(pid: str, user=Depends(get_user)):  # noqa: ARG001
        return await get_or_404(db, "paychecks", pid, "Paycheck")

    @r.patch("/{pid}/verify")
    async def verify_paycheck(pid: str, user=Depends(get_user)):
        pc = await _editable(db, pid)
        if pc.get("ledger_already_posted"):
            await db[C["paychecks"]].update_one({"id": pid, "status": pc["status"]}, {
                "$set": {"status": "verified", "verified_by": actor(user), "verified_at": now()},
                "$push": {"history": history_entry(user, pc["status"], "verified", "Kept · money already in the ledger, nothing posted")}})
            return await get_or_404(db, "paychecks", pid, "Paycheck")
        _balanced(pc["split"], pc["gross_amount"])
        claim = await db[C["paychecks"]].update_one({"id": pid, "status": pc["status"]},
                                                    {"$set": {"status": "verified", "verified_by": actor(user),
                                                              "verified_at": now()},
                                                     "$push": {"history": history_entry(user, pc["status"], "verified", "Approved · posted to ledger")}})
        if not claim.modified_count:
            raise HTTPException(status_code=409, detail="Paycheck changed — reload and try again")
        ids = []
        for key, bucket in SPLIT_BUCKET.items():
            if pc["split"].get(key, 0) > 0:
                row = await post_row(db, user, resident_id=pc["resident_id"], type=SOURCES[pc["source"]],
                                     bucket=bucket, amount=pc["split"][key], direction="credit",
                                     description=f"{pc.get('employer') or 'Paycheck'} · {key.replace('_', ' ')} · "
                                                 f"{pc['pay_period_start']}→{pc['pay_period_end']}",
                                     reference_id=pid, reference_type="fin_paychecks")
                ids.append(row["id"])
        await db[C["paychecks"]].update_one({"id": pid}, {"$set": {"ledger_txn_ids": ids}})
        return await get_or_404(db, "paychecks", pid, "Paycheck")

    @r.patch("/{pid}/flag")
    async def flag_paycheck(pid: str, body: FlagIn, user=Depends(get_user)):
        if not body.notes.strip():
            raise HTTPException(status_code=422, detail="Notes are required to flag a paycheck")
        pc = await _editable(db, pid)
        await db[C["paychecks"]].update_one({"id": pid}, {"$set": {"status": "flagged", "notes": body.notes.strip(),
                                                                   "flagged_by": actor(user), "flagged_at": now()},
                                                          "$push": {"history": history_entry(user, pc["status"], "flagged", body.notes.strip())}})
        return await get_or_404(db, "paychecks", pid, "Paycheck")

    @r.patch("/{pid}")
    async def edit_paycheck(pid: str, body: PaycheckPatch, user=Depends(get_user)):
        reason = require_note(body.reason, "edit a paycheck")
        pc = await _editable(db, pid)
        _not_posted(pc, "edit")
        new = {k: v for k, v in body.model_dump(exclude={"reason"}, exclude_none=True).items()}
        if "split" in new:
            new["split"] = {k: round(v, 2) for k, v in new["split"].items()}
        if "gross_amount" in new:
            new["gross_amount"] = round(new["gross_amount"], 2)
        changes = {k: {"from": pc.get(k), "to": v} for k, v in new.items() if pc.get(k) != v}
        if not changes:
            raise HTTPException(status_code=422, detail="Nothing changed")
        merged = {**pc, **new}
        if merged["pay_period_start"] > merged["pay_period_end"]:
            raise HTTPException(status_code=422, detail="Pay period start must be on or before the end")
        _balanced(merged["split"], merged["gross_amount"])
        entry = {**history_entry(user, pc["status"], pc["status"], reason), "changes": changes}
        res = await db[C["paychecks"]].update_one({"id": pid, "status": pc["status"]},
                                                  {"$set": {**new, "updated_at": now()}, "$push": {"history": entry}})
        if not res.modified_count:
            raise HTTPException(status_code=409, detail="Paycheck changed — reload and try again")
        return await get_or_404(db, "paychecks", pid, "Paycheck")

    @r.patch("/{pid}/void")
    async def void_paycheck(pid: str, body: FlagIn, user=Depends(get_user)):
        note = require_note(body.notes, "void a paycheck")
        pc = await _editable(db, pid)
        _not_posted(pc, "void")
        res = await db[C["paychecks"]].update_one({"id": pid, "status": pc["status"]}, {
            "$set": {"status": "voided", "voided_by": actor(user), "voided_at": now()},
            "$push": {"history": history_entry(user, pc["status"], "voided", note)}})
        if not res.modified_count:
            raise HTTPException(status_code=409, detail="Paycheck changed — reload and try again")
        return await get_or_404(db, "paychecks", pid, "Paycheck")

    return r
