"""fin_paychecks — paycheck self-reporting, split verification, and ledger posting on verify."""
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field

from .common import C, ENGINE, actor, get_or_404, new_id, now, post_row, resident_or_404

SOURCES = {"employer_paycheck": "paycheck_split", "outside_income": "outside_income"}
SPLIT_KEYS = ("tithe", "rent", "case_management", "savings", "checking")
SPLIT_BUCKET = {"rent": "escrow", "case_management": "program_fee", "savings": "savings", "checking": "checking"}
STATUSES = {"pending_verification", "verified", "flagged"}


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


def build(db, get_user) -> APIRouter:
    r = APIRouter(prefix="/fin/paychecks", tags=["finance-engine"])

    @r.post("", status_code=201)
    async def submit_paycheck(body: PaycheckIn, user=Depends(get_user)):
        if body.source not in SOURCES:
            raise HTTPException(status_code=422, detail=f"source must be one of {sorted(SOURCES)}")
        if body.pay_period_start > body.pay_period_end:
            raise HTTPException(status_code=422, detail="Pay period start must be on or before the end")
        split = {k: round(v, 2) for k, v in body.split.model_dump().items()}
        if abs(sum(split.values()) - body.gross_amount) > 0.005:
            raise HTTPException(status_code=422, detail=f"Split must sum to the gross amount "
                                                        f"(${sum(split.values()):,.2f} ≠ ${body.gross_amount:,.2f})")
        await resident_or_404(db, body.resident_id)
        ts = now()
        doc = {"id": new_id(), **body.model_dump(), "gross_amount": round(body.gross_amount, 2), "split": split,
               "self_reported_at": ts, "self_reported_by": actor(user), "verified_by": None, "verified_at": None,
               "status": "pending_verification", "ledger_txn_ids": [], "engine_recommendation": ENGINE,
               "created_at": ts}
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
        pc = await get_or_404(db, "paychecks", pid, "Paycheck")
        if pc["status"] == "verified":
            raise HTTPException(status_code=409, detail="Paycheck is already verified")
        claim = await db[C["paychecks"]].update_one({"id": pid, "status": pc["status"]},
                                                    {"$set": {"status": "verified", "verified_by": actor(user),
                                                              "verified_at": now()}})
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
        pc = await get_or_404(db, "paychecks", pid, "Paycheck")
        if pc["status"] == "verified":
            raise HTTPException(status_code=409, detail="A verified paycheck cannot be flagged — post a ledger correction")
        await db[C["paychecks"]].update_one({"id": pid}, {"$set": {"status": "flagged", "notes": body.notes.strip(),
                                                                   "flagged_by": actor(user), "flagged_at": now()}})
        return await get_or_404(db, "paychecks", pid, "Paycheck")

    return r
