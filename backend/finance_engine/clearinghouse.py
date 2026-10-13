"""fin_clearinghouse — period reconciliation of received funds vs expected obligations.

open ⇄ flagged → reconciled (or voided). Expected = sum of line expected_amount. A line with ref_type+ref_id
derives received_amount from fin_transactions (net of reversing corrections) inside the period; other lines
keep a manual received_amount. Reconciled/voided records are frozen.
"""
from typing import List, Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from .common import C, history_entry, require_super
from .workflow import build_workflow_router, stamp, void_transition

STATUSES = ("open", "reconciled", "flagged", "voided")
EDITABLE = ("open", "flagged")
REF = "clearinghouse"


class LineIn(BaseModel):
    source: str
    expected_amount: float = Field(ge=0)
    received_amount: float = Field(0, ge=0)
    ref_type: Optional[str] = None
    ref_id: Optional[str] = None
    notes: str = ""


class PeriodIn(BaseModel):
    period_start: str
    period_end: str
    label: str
    notes: str = ""
    line_items: List[LineIn] = []


class PeriodPatch(BaseModel):
    period_start: Optional[str] = None
    period_end: Optional[str] = None
    label: Optional[str] = None
    notes: Optional[str] = None
    line_items: Optional[List[LineIn]] = None


def _signed(row: dict) -> float:
    return row["amount"] if row["direction"] == "credit" else -row["amount"]


async def ref_received(db, ref_type: str, ref_id: str, start: str, end: str) -> float:
    rng = {"$gte": start, "$lte": end}
    orig = await db[C["transactions"]].find({
        "reference_type": ref_type, "reference_id": ref_id, "type": {"$ne": "correction"},
        "$or": [{"effective_date": rng},
                {"effective_date": None, "created_at": {"$gte": start, "$lte": f"{end}T23:59:59.999999+00:00"}}]},
        {"_id": 0, "id": 1, "amount": 1, "direction": 1}).to_list(5000)
    corr = await db[C["transactions"]].find({"void_of": {"$in": [x["id"] for x in orig]}},
                                            {"_id": 0, "amount": 1, "direction": 1}).to_list(5000)
    return round(abs(sum(_signed(x) for x in orig + corr)), 2)


async def derive(db, start: str, end: str, lines: list) -> dict:
    out = []
    for li in lines:
        li = dict(li)
        li["derived"] = bool(li.get("ref_type") and li.get("ref_id"))
        if li["derived"]:
            li["received_amount"] = await ref_received(db, li["ref_type"], li["ref_id"], start, end)
        out.append(li)
    exp = round(sum(x["expected_amount"] for x in out), 2)
    rec = round(sum(x["received_amount"] for x in out), 2)
    return {"line_items": out, "total_expected": exp, "total_received": rec, "total_variance": round(rec - exp, 2)}


async def _clean_lines(db, items: List[LineIn]) -> list:
    out = []
    for x in items:
        if not x.source.strip():
            raise HTTPException(status_code=422, detail="Each line item needs a source")
        if bool(x.ref_type) != bool(x.ref_id):
            raise HTTPException(status_code=422, detail="ref_type and ref_id must be given together")
        if x.ref_type and not await db[C["transactions"]].count_documents(
                {"reference_type": x.ref_type, "reference_id": x.ref_id}):
            raise HTTPException(status_code=422, detail=f"No ledger rows found for {x.ref_type} {x.ref_id}")
        out.append({"source": x.source.strip(), "expected_amount": round(x.expected_amount, 2),
                    "received_amount": round(x.received_amount, 2), "ref_type": x.ref_type or None,
                    "ref_id": x.ref_id or None, "notes": x.notes.strip()})
    return out


def _check_period(start: str, end: str) -> None:
    if start > end:
        raise HTTPException(status_code=422, detail="Period start must be on or before the end")


async def _create(db, body: PeriodIn, user: dict) -> dict:
    _check_period(body.period_start, body.period_end)
    if not body.label.strip():
        raise HTTPException(status_code=422, detail="A label is required")
    lines = await _clean_lines(db, body.line_items)
    return {"period_start": body.period_start, "period_end": body.period_end, "label": body.label.strip(),
            "notes": body.notes.strip(), **await derive(db, body.period_start, body.period_end, lines),
            "reconciled_by": None, "reconciled_at": None, "flag_reason": None}


async def _enrich(db, rows: list) -> list:
    return [{**x, **await derive(db, x["period_start"], x["period_end"], x["line_items"])}
            if x["status"] in EDITABLE else x for x in rows]


async def _reconcile_fields(db, rec, body, user) -> dict:
    d = await derive(db, rec["period_start"], rec["period_end"], rec["line_items"])
    if not d["line_items"]:
        raise HTTPException(status_code=422, detail="Add at least one line item before reconciling")
    if d["total_variance"] != 0:
        raise HTTPException(status_code=409, detail=f"Variance is {d['total_variance']:+.2f} — resolve it or flag the period")
    return {**d, **await stamp("reconciled_by", "reconciled_at")(db, rec, body, user)}


async def _freeze(db, rec, body, user) -> dict:
    return await derive(db, rec["period_start"], rec["period_end"], rec["line_items"])


async def _summary(db, scope: dict) -> dict:
    return {s: await db[C["clearinghouse"]].count_documents({**scope, "status": s}) for s in ("open", "flagged")}


def build(db, get_user) -> APIRouter:
    r = build_workflow_router(
        db, get_user, coll="clearinghouse", prefix="/fin/clearinghouse", label="Clearinghouse period", ref_type=REF,
        create_model=PeriodIn, on_create=_create, initial="open", statuses=STATUSES, summary=_summary,
        sa_only=True, sort=("period_start", -1), enrich=_enrich,
        transitions={
            "flag": {"frm": ("open",), "to": "flagged", "note": True, "note_field": "flag_reason", "fields": _freeze},
            "reconcile": {"frm": EDITABLE, "to": "reconciled", "fields": _reconcile_fields},
            "void": {**void_transition(EDITABLE), "reverse": False},
        })

    @r.patch("/{rid}")
    async def edit_period(rid: str, body: PeriodPatch, user=Depends(get_user)):
        require_super(user, "edit clearinghouse periods")
        rec = await r.load(rid, user)
        if rec["status"] not in EDITABLE:
            raise HTTPException(status_code=409, detail=f"Clearinghouse period is {rec['status']} and read-only")
        upd = {k: v.strip() if isinstance(v, str) else v for k, v in
               {"period_start": body.period_start, "period_end": body.period_end, "label": body.label,
                "notes": body.notes}.items() if v is not None}
        if "label" in upd and not upd["label"]:
            raise HTTPException(status_code=422, detail="A label is required")
        start, end = upd.get("period_start", rec["period_start"]), upd.get("period_end", rec["period_end"])
        _check_period(start, end)
        lines = await _clean_lines(db, body.line_items) if body.line_items is not None else rec["line_items"]
        upd.update(await derive(db, start, end, lines))
        res = await db[C["clearinghouse"]].update_one({"id": rid, "status": rec["status"]}, {
            "$set": upd, "$push": {"history": history_entry(user, rec["status"], rec["status"], "edited")}})
        if not res.modified_count:
            raise HTTPException(status_code=409, detail="Clearinghouse period changed — reload and try again")
        return (await r.names([r.view(await r.load(rid, user))]))[0]

    @r.get("/{rid}/candidates")
    async def candidates(rid: str, user=Depends(get_user)):
        require_super(user, "view clearinghouse periods")
        rec = await r.load(rid, user)
        linked = {li.get("ref_id") for li in rec["line_items"] if li.get("ref_type") == "agency_distribution"}
        rows = await db[C["agency_distributions"]].find(
            {"status": "processed", "distribution_date": {"$gte": rec["period_start"], "$lte": rec["period_end"]},
             "id": {"$nin": [x for x in linked if x]}},
            {"_id": 0, "id": 1, "agency_name": 1, "direction": 1, "amount": 1, "distribution_date": 1, "purpose": 1,
             "ref_number": 1}).sort("distribution_date", 1).to_list(1000)
        return {"candidates": rows}

    return r
