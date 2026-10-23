"""Shared factory for per-resident period obligations (fin_rent_roll, fin_program_fees).

Payments debit the resident's bucket; amount_paid / balance_due are always derived from fin_transactions.
Waive posts an org-level overhead adjustment debit (write-off). Void reverses every payment and any waive.
"""
from datetime import date
from typing import Optional

from fastapi import APIRouter, Depends, File, HTTPException, Query, UploadFile
from pydantic import BaseModel, Field

from . import docs
from .common import (C, ENGINE, RESIDENTS, actor, get_or_404, history_entry, new_id, now, post_row,
                     require_note, require_super, reverse_row)

STATUSES = ("current", "partial", "paid", "overdue", "waived", "voided")
OPEN = ("current", "partial", "overdue")


class GenerateIn(BaseModel):
    period_start: str
    period_end: str
    amount_due: float = Field(gt=0)
    fee_type: Optional[str] = None


class AmountIn(BaseModel):
    amount_due: float = Field(gt=0)


class PaymentIn(BaseModel):
    amount: float = Field(gt=0)
    note: str = ""


class NoteIn(BaseModel):
    note: str = ""


async def paid_map(db, ref_type: str, txn_type: str, ids) -> dict:
    out = {}
    async for g in db[C["transactions"]].aggregate([
        {"$match": {"reference_type": ref_type, "reference_id": {"$in": list(ids)}, "type": txn_type,
                    "voided": {"$ne": True}}},
        {"$group": {"_id": "$reference_id", "sum": {"$sum": "$amount"}}}]):
        out[g["_id"]] = round(g["sum"], 2)
    return out


def derive(rec: dict, paid: float) -> dict:
    closed = rec["status"] in ("waived", "voided")
    out = {k: v for k, v in rec.items() if k != "document_path"}
    out["amount_paid"] = paid
    out["balance_due"] = 0.0 if closed else round(max(rec["amount_due"] - paid, 0), 2)
    return out


async def summarize_obligations(db, coll: str, ref_type: str, txn_type: str, flt: dict | None = None) -> dict:
    """Read-only roll-up: open = current/partial/overdue; overdue includes anything past period_end with a balance."""
    recs = await db[C[coll]].find({"status": {"$in": list(OPEN)}, "archived": {"$ne": True}, **(flt or {})}, {"_id": 0}).to_list(20000)
    paid = await paid_map(db, ref_type, txn_type, [x["id"] for x in recs])
    today = date.today().isoformat()
    rows = [derive(x, paid.get(x["id"], 0.0)) for x in recs]
    overdue = [x for x in rows if x["status"] == "overdue" or (x["period_end"] < today and x["balance_due"] > 0)]
    return {"open_count": len(rows), "open_balance": round(sum(x["balance_due"] for x in rows), 2),
            "overdue_count": len(overdue), "overdue_balance": round(sum(x["balance_due"] for x in overdue), 2)}


def _next_status(balance: float, period_end: str) -> str:
    if balance <= 0:
        return "paid"
    return "overdue" if period_end < date.today().isoformat() else "partial"


def build_obligation_router(db, get_user, *, coll: str, prefix: str, ref_type: str, bucket: str, txn_type: str,
                            label: str, type_field: Optional[str] = None, type_values: tuple = ()) -> APIRouter:
    r = APIRouter(prefix=prefix, tags=["finance-engine"])
    col = C[coll]

    async def _with_paid(recs: list) -> list:
        paid = await paid_map(db, ref_type, txn_type, [x["id"] for x in recs])
        return [derive(x, paid.get(x["id"], 0.0)) for x in recs]

    async def _sweep(recs: list) -> list:
        """current/partial past period_end with a balance owing → overdue (logged as system)."""
        today = date.today().isoformat()
        out = []
        for rec in await _with_paid(recs):
            if rec["status"] in ("current", "partial") and rec["period_end"] < today and rec["balance_due"] > 0:
                entry = history_entry(None, rec["status"], "overdue", "Past period end with balance")
                res = await db[col].update_one({"id": rec["id"], "status": rec["status"]}, {
                    "$set": {"status": "overdue"}, "$push": {"history": entry}})
                if res.modified_count:
                    rec = {**rec, "status": "overdue", "history": [*rec.get("history", []), entry]}
            out.append(rec)
        return out

    async def _one(rid: str) -> dict:
        return (await _sweep([await get_or_404(db, coll, rid, label)]))[0]

    async def _move(rec: dict, to: str, user, note: str = "", fields=None) -> None:
        res = await db[col].update_one({"id": rec["id"], "status": rec["status"]}, {
            "$set": {"status": to, **(fields or {})}, "$push": {"history": history_entry(user, rec["status"], to, note)}})
        if not res.modified_count:
            raise HTTPException(status_code=409, detail=f"{label} changed — reload and try again")

    async def _names(recs: list) -> list:
        ids = list({x["resident_id"] for x in recs})
        names = {x["id"]: f"{x.get('first_name', '')} {x.get('last_name', '')}".strip() async for x in db[RESIDENTS].find(
            {"id": {"$in": ids}}, {"_id": 0, "id": 1, "first_name": 1, "last_name": 1})}
        return [{**x, "resident_name": names.get(x["resident_id"], "—")} for x in recs]

    @r.post("/generate", status_code=201)
    async def generate(body: GenerateIn, user=Depends(get_user)):
        require_super(user, f"generate {label.lower()} records")
        if body.period_start > body.period_end:
            raise HTTPException(status_code=422, detail="Period start must be on or before the end")
        if type_field and body.fee_type not in type_values:
            raise HTTPException(status_code=422, detail=f"{type_field} must be one of {list(type_values)}")
        key = {"period_start": body.period_start, "period_end": body.period_end,
               **({type_field: body.fee_type} if type_field else {})}
        residents = await db[RESIDENTS].find({"status": "active", "intake_date": {"$not": {"$gt": body.period_end}}}, {"_id": 0, "id": 1}).to_list(10000)  # not before move-in
        existing = set(await db[col].distinct("resident_id", key))
        ts, docs_ = now(), []
        for res in residents:
            if res["id"] in existing:
                continue
            docs_.append({"id": new_id(), "resident_id": res["id"], **key, "amount_due": round(body.amount_due, 2),
                          "status": "current", "waive_reason": None, "waived_by": None, "waived_at": None,
                          "waived_amount": None, "void_reason": None, "document_url": None,
                          "history": [history_entry(user, None, "current", "Generated")], "created_by": actor(user),
                          "engine_recommendation": ENGINE, "created_at": ts})
        if docs_:
            await db[col].insert_many([dict(d) for d in docs_])
        return {"created": len(docs_), "skipped": len(existing & {x["id"] for x in residents})}

    @r.get("/summary")
    async def summary(user=Depends(get_user)):  # noqa: ARG001
        await _sweep(await db[col].find({"status": {"$in": ["current", "partial"]}}, {"_id": 0}).to_list(20000))
        return await summarize_obligations(db, coll, ref_type, txn_type)

    @r.get("")
    async def list_records(resident_id: Optional[str] = None, status: Optional[str] = None,
                           period_start: Optional[str] = None, fee_type: Optional[str] = None,
                           limit: int = Query(2000, ge=1, le=20000), user=Depends(get_user)):  # noqa: ARG001
        if status and status not in STATUSES:
            raise HTTPException(status_code=422, detail=f"status must be one of {list(STATUSES)}")
        flt = {"archived": {"$ne": True}, **{k: v for k, v in {"resident_id": resident_id, "period_start": period_start}.items() if v}}
        if type_field and fee_type:
            flt[type_field] = fee_type
        if not resident_id:
            from resident_engine.archive import archived_ids, not_archived  # noqa: PLC0415
            flt.update(not_archived(await archived_ids(db)))
        recs = await _sweep(await db[col].find(flt, {"_id": 0}).sort([("period_start", -1), ("created_at", 1)])
                            .to_list(limit))
        if status:
            recs = [x for x in recs if x["status"] == status]
        return {"records": await _names(recs)}

    @r.get("/{rid}")
    async def get_record(rid: str, user=Depends(get_user)):  # noqa: ARG001
        return (await _names([await _one(rid)]))[0]

    @r.patch("/{rid}/amount")
    async def edit_amount(rid: str, body: AmountIn, user=Depends(get_user)):
        require_super(user, "edit amounts")
        rec = await _one(rid)
        if rec["status"] not in ("current", "overdue") or rec["amount_paid"] > 0:
            raise HTTPException(status_code=409, detail="Amount can only be edited before any payment")
        await db[col].update_one({"id": rid}, {"$set": {"amount_due": round(body.amount_due, 2)}, "$push": {
            "history": history_entry(user, rec["status"], rec["status"],
                                     f"Amount ${rec['amount_due']:,.2f} → ${body.amount_due:,.2f}")}})
        return await get_record(rid, user)

    @r.post("/{rid}/payments", status_code=201)
    async def record_payment(rid: str, body: PaymentIn, user=Depends(get_user)):
        require_super(user, "record payments")
        rec = await _one(rid)
        if rec["status"] not in OPEN:
            raise HTTPException(status_code=409, detail=f"{label} is {rec['status']}")
        amount = round(body.amount, 2)
        if amount > rec["balance_due"]:
            raise HTTPException(status_code=422, detail=f"Payment exceeds the balance due (${rec['balance_due']:,.2f})")
        to = _next_status(round(rec["balance_due"] - amount, 2), rec["period_end"])
        await _move(rec, to, user, body.note.strip() or f"Payment ${amount:,.2f}")
        await post_row(db, user, resident_id=rec["resident_id"], type=txn_type, bucket=bucket, amount=amount,
                       direction="debit", description=f"{label} {rec['period_start']}→{rec['period_end']}",
                       reference_id=rid, reference_type=ref_type)
        return await get_record(rid, user)

    @r.patch("/{rid}/waive")
    async def waive(rid: str, body: NoteIn, user=Depends(get_user)):
        require_super(user, "waive balances")
        reason = require_note(body.note, "waive a balance")
        rec = await _one(rid)
        if rec["status"] not in OPEN or rec["balance_due"] <= 0:
            raise HTTPException(status_code=409, detail=f"{label} has no open balance to waive")
        amount = rec["balance_due"]
        await _move(rec, "waived", user, reason, {"waive_reason": reason, "waived_by": actor(user), "waived_at": now(),
                                                  "waived_amount": amount})
        await post_row(db, user, resident_id=None, type="adjustment", bucket="overhead", amount=amount,
                       direction="debit", description=f"{label} write-off · {rec['period_start']}→{rec['period_end']}",
                       reference_id=rid, reference_type=ref_type, reason=reason, resident_ref=rec["resident_id"])
        return await get_record(rid, user)

    @r.patch("/{rid}/void")
    async def void(rid: str, body: NoteIn, user=Depends(get_user)):
        require_super(user, f"void {label.lower()} records")
        reason = require_note(body.note, f"void a {label.lower()} record")
        rec = await _one(rid)
        if rec["status"] == "voided":
            raise HTTPException(status_code=409, detail=f"{label} is already voided")
        await _move(rec, "voided", user, reason, {"void_reason": reason, "voided_by": actor(user), "voided_at": now()})
        async for txn in db[C["transactions"]].find({"reference_type": ref_type, "reference_id": rid,
                                                     "type": {"$in": [txn_type, "adjustment"]},
                                                     "voided": {"$ne": True}}, {"_id": 0}):
            await reverse_row(db, user, txn, reason, f"{label} voided")
        return await get_record(rid, user)

    @r.post("/{rid}/document", status_code=201)
    async def upload(rid: str, file: UploadFile = File(...), user=Depends(get_user)):  # noqa: ARG001
        return await docs.attach(db, coll, rid, prefix, file, label)

    @r.get("/{rid}/document")
    async def download(rid: str, user=Depends(get_user)):  # noqa: ARG001
        return await docs.download(db, coll, rid, label)

    return r
