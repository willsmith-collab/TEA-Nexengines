"""fin_session_payouts — staff payouts for facilitating sessions: draft → approved → paid (or voided)."""
from typing import List, Optional

from fastapi import APIRouter, Depends, File, HTTPException, Query, UploadFile
from pydantic import BaseModel, Field

from . import docs
from .common import (C, ENGINE, RESIDENTS, actor, get_or_404, history_entry, new_id, now, post_row,
                     require_note, require_super, reverse_row)

SESSION_TYPES = ("case_management", "life_skills", "employment", "other")
STATUSES = ("draft", "approved", "paid", "voided")
REF = "session_payout"
PREFIX = "/fin/session-payouts"
STAFF_ROLES = ("staff", "partner", "super_admin")


class PayoutIn(BaseModel):
    staff_id: str
    resident_ids: List[str] = []
    session_date: str
    session_type: str
    hours: float = Field(gt=0)
    rate_per_hour: float = Field(ge=0)
    notes: str = ""


class PayoutPatch(BaseModel):
    staff_id: Optional[str] = None
    resident_ids: Optional[List[str]] = None
    session_date: Optional[str] = None
    session_type: Optional[str] = None
    hours: Optional[float] = Field(default=None, gt=0)
    rate_per_hour: Optional[float] = Field(default=None, ge=0)
    notes: Optional[str] = None


class NoteIn(BaseModel):
    note: str = ""


def _view(p: dict) -> dict:
    return {k: v for k, v in p.items() if k != "document_path"}


async def payout_summary(db) -> dict:
    rows = await db[C["session_payouts"]].find({"status": "approved"}, {"_id": 0, "gross_amount": 1}).to_list(10000)
    ck = await db[C["session_payouts"]].find({"source": "weekly_checkin", "status": {"$ne": "voided"}}, {"_id": 0, "program_cost": 1, "gross_amount": 1, "in_kind_amount": 1}).to_list(100000)
    return {"approved_count": len(rows), "approved_total": round(sum(r["gross_amount"] for r in rows), 2),
            "checkins": {"counted": len(ck), "program_cost": round(sum(r.get("program_cost") or 0 for r in ck), 2),
                         "payout": round(sum(r["gross_amount"] for r in ck), 2), "in_kind": round(sum(r.get("in_kind_amount") or 0 for r in ck), 2)}}


async def checkin_payout(db, rec: dict, user: dict, pay: float, cost: float, in_kind: float) -> str:
    """A counted weekly check-in: $cost program cost = $pay to the case manager specialist (waits for approval) + $in_kind in-kind services."""
    who = rec.get("completed_by") or actor(user)
    doc = {"id": new_id(), "staff_id": who.get("id"), "resident_ids": [rec["resident_id"]], "session_date": rec["checkin_date"], "session_type": "case_management",
           "hours": 1, "rate_per_hour": pay, "gross_amount": pay, "notes": f"Weekly check-in · week {rec.get('week_number')}", "source": "weekly_checkin", "checkin_id": rec["id"],
           "program_cost": cost, "in_kind_amount": in_kind, "status": "draft", "approved_by": None, "approved_at": None, "paid_by": None, "paid_at": None,
           "void_reason": None, "ledger_txn_id": None, "document_url": None, "history": [history_entry(user, None, "draft", "Counted weekly check-in")],
           "created_by": actor(user), "engine_recommendation": ENGINE, "created_at": now()}
    await db[C["session_payouts"]].insert_one(dict(doc))
    return doc["id"]


def build(db, get_user) -> APIRouter:
    r = APIRouter(prefix=PREFIX, tags=["finance-engine"])
    coll = C["session_payouts"]

    async def _validate(d: dict) -> None:
        if "session_type" in d and d["session_type"] not in SESSION_TYPES:
            raise HTTPException(status_code=422, detail=f"session_type must be one of {list(SESSION_TYPES)}")
        if "staff_id" in d and not await db.users.find_one({"id": d["staff_id"], "role": {"$in": list(STAFF_ROLES)}},
                                                           {"_id": 1}):
            raise HTTPException(status_code=422, detail="Staff member not found")
        rids = d.get("resident_ids") or []
        if rids and await db[RESIDENTS].count_documents({"id": {"$in": rids}}) != len(set(rids)):
            raise HTTPException(status_code=422, detail="One or more residents were not found")

    async def _move(p: dict, to: str, user: dict, note: str = "", fields=None) -> dict:
        res = await db[coll].update_one({"id": p["id"], "status": p["status"]}, {
            "$set": {"status": to, **(fields or {})}, "$push": {"history": history_entry(user, p["status"], to, note)}})
        if not res.modified_count:
            raise HTTPException(status_code=409, detail="Payout changed — reload and try again")
        return _view(await get_or_404(db, "session_payouts", p["id"], "Payout"))

    async def _require(pid: str, status: str) -> dict:
        p = await get_or_404(db, "session_payouts", pid, "Payout")
        if p["status"] != status:
            raise HTTPException(status_code=409, detail=f"Payout is {p['status']}, expected {status}")
        return p

    @r.get("/staff")
    async def staff_options(user=Depends(get_user)):  # noqa: ARG001
        rows = await db.users.find({"role": {"$in": list(STAFF_ROLES)}}, {"_id": 0, "id": 1, "name": 1, "email": 1,
                                                                         "role": 1}).sort("name", 1).to_list(1000)
        return {"staff": rows}

    @r.get("/summary")
    async def summary(user=Depends(get_user)):  # noqa: ARG001
        return await payout_summary(db)

    @r.post("", status_code=201)
    async def create_payout(body: PayoutIn, user=Depends(get_user)):
        d = body.model_dump()
        d["resident_ids"] = list(dict.fromkeys(d["resident_ids"]))
        await _validate(d)
        doc = {"id": new_id(), **d, "gross_amount": round(body.hours * body.rate_per_hour, 2), "status": "draft",
               "approved_by": None, "approved_at": None, "paid_by": None, "paid_at": None, "void_reason": None,
               "ledger_txn_id": None, "document_url": None, "history": [history_entry(user, None, "draft")],
               "created_by": actor(user), "engine_recommendation": ENGINE, "created_at": now()}
        await db[coll].insert_one(dict(doc))
        return _view(doc)

    @r.get("")
    async def list_payouts(status: Optional[str] = None, staff_id: Optional[str] = None,
                           date_from: Optional[str] = None, date_to: Optional[str] = None,
                           limit: int = Query(1000, ge=1, le=5000), user=Depends(get_user)):  # noqa: ARG001
        if status and status not in STATUSES:
            raise HTTPException(status_code=422, detail=f"status must be one of {list(STATUSES)}")
        flt = {k: v for k, v in {"status": status, "staff_id": staff_id}.items() if v}
        if date_from or date_to:
            flt["session_date"] = {**({"$gte": date_from} if date_from else {}), **({"$lte": date_to} if date_to else {})}
        rows = await db[coll].find(flt, {"_id": 0, "document_path": 0}).sort("session_date", -1).to_list(limit)
        names = {u["id"]: u.get("name") or u.get("email") async for u in db.users.find(
            {"id": {"$in": list({x["staff_id"] for x in rows})}}, {"_id": 0, "id": 1, "name": 1, "email": 1})}
        return {"payouts": [{**x, "staff_name": names.get(x["staff_id"], "—")} for x in rows]}

    @r.get("/{pid}")
    async def get_payout(pid: str, user=Depends(get_user)):  # noqa: ARG001
        p = _view(await get_or_404(db, "session_payouts", pid, "Payout"))
        u = await db.users.find_one({"id": p["staff_id"]}, {"_id": 0, "name": 1, "email": 1}) or {}
        return {**p, "staff_name": u.get("name") or u.get("email") or "—"}

    @r.patch("/{pid}")
    async def edit_draft(pid: str, body: PayoutPatch, user=Depends(get_user)):
        p = await _require(pid, "draft")
        d = {k: v for k, v in body.model_dump().items() if v is not None}
        await _validate(d)
        hours, rate = d.get("hours", p["hours"]), d.get("rate_per_hour", p["rate_per_hour"])
        d["gross_amount"] = round(hours * rate, 2)
        await db[coll].update_one({"id": pid, "status": "draft"}, {
            "$set": d, "$push": {"history": history_entry(user, "draft", "draft", "edited")}})
        return _view(await get_or_404(db, "session_payouts", pid, "Payout"))

    @r.patch("/{pid}/approve")
    async def approve(pid: str, body: Optional[NoteIn] = None, user=Depends(get_user)):
        require_super(user, "approve payouts")
        p = await _require(pid, "draft")
        if p["gross_amount"] <= 0:
            raise HTTPException(status_code=422, detail="Gross amount must be above $0 to approve")
        return await _move(p, "approved", user, (body.note if body else "").strip(),
                           {"approved_by": actor(user), "approved_at": now()})

    @r.patch("/{pid}/pay")
    async def pay(pid: str, body: Optional[NoteIn] = None, user=Depends(get_user)):
        require_super(user, "pay payouts")
        p = await _require(pid, "approved")
        out = await _move(p, "paid", user, (body.note if body else "").strip(), {"paid_by": actor(user), "paid_at": now()})
        row = await post_row(db, user, resident_id=None, type="disbursement", bucket="payroll", amount=p["gross_amount"],
                             direction="debit", description=f"Session payout · {p['session_type'].replace('_', ' ')} · "
                                                            f"{p['session_date']}",
                             reference_id=pid, reference_type=REF, staff_id=p["staff_id"])
        await db[coll].update_one({"id": pid}, {"$set": {"ledger_txn_id": row["id"]}})
        return {**out, "ledger_txn_id": row["id"]}

    @r.patch("/{pid}/void")
    async def void(pid: str, body: NoteIn, user=Depends(get_user)):
        require_super(user, "void payouts")
        reason = require_note(body.note, "void a payout")
        p = await get_or_404(db, "session_payouts", pid, "Payout")
        if p["status"] == "voided":
            raise HTTPException(status_code=409, detail="Payout is already voided")
        out = await _move(p, "voided", user, reason, {"void_reason": reason, "voided_by": actor(user), "voided_at": now()})
        async for txn in db[C["transactions"]].find({"reference_type": REF, "reference_id": pid, "type": "disbursement",
                                                     "voided": {"$ne": True}}, {"_id": 0}):
            await reverse_row(db, user, txn, reason, "Session payout voided")
        if p.get("checkin_id"):
            await db["re_checkins"].update_one({"id": p["checkin_id"]}, {"$set": {"counted": False, "program_cost": 0, "payout_amount": 0, "in_kind_amount": 0,
                                                                              "not_counted_reason": f"Payout voided: {reason}"}})
        return out

    @r.post("/{pid}/document", status_code=201)
    async def upload(pid: str, file: UploadFile = File(...), user=Depends(get_user)):  # noqa: ARG001
        return await docs.attach(db, "session_payouts", pid, PREFIX, file, "Payout")

    @r.get("/{pid}/document")
    async def download(pid: str, user=Depends(get_user)):  # noqa: ARG001
        return await docs.download(db, "session_payouts", pid, "Payout")

    return r
