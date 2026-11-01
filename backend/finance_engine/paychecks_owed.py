"""Paychecks owed: every resident pay line on a vendor labor invoice that has no paycheck yet. One tap (or Create all) makes the paycheck."""
from datetime import date
from typing import List, Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel

from .common import C, ENGINE, RESIDENTS, actor, history_entry, new_id, now, require_note
from .paychecks import Split, _balanced

RENT, CM = 175.0, 125.0


class CreateIn(BaseModel):
    split: Optional[Split] = None


class AllIn(BaseModel):
    line_ids: List[str]


class DismissIn(BaseModel):
    note: str


def default_split(gross: float, rid: str | None = None) -> dict:
    from .cash_ledger import floor_on, floor_split  # noqa: PLC0415
    f = floor_split(gross, CM, RENT, floor_on(rid))
    return {"tithe": 0.0, "rent": f["rent"], "case_management": f["case_management"], "savings": 0.0, "checking": f["net"]}


def _days(a: str, b: str) -> int:
    return abs((date.fromisoformat(a[:10]) - date.fromisoformat(b[:10])).days)


def _overlap(a1: str, a2: str, b1: str, b2: str) -> int:
    return (min(date.fromisoformat(a2), date.fromisoformat(b2)) - max(date.fromisoformat(a1), date.fromisoformat(b1))).days + 1


async def owed_rows(db, resident_ids: Optional[List[str]] = None) -> List[dict]:
    lines_c, inv_c, pc_c = C["invoice_lines"], C["invoices"], C["paychecks"]
    rq = {"status": "active", **({"id": {"$in": resident_ids}} if resident_ids is not None else {})}
    active = {x["id"]: x async for x in db[RESIDENTS].find(rq, {"_id": 0, "id": 1, "first_name": 1, "last_name": 1, "preferred_name": 1})}
    lines = await db[lines_c].find({"line_pay": {"$gt": 0}, "resident_id": {"$in": list(active)}, "paycheck_dismissed": {"$ne": True}},
                                   {"_id": 0}).to_list(5000)
    linked = [ln["paycheck_id"] for ln in lines if ln.get("paycheck_id")]
    voided = set(await db[pc_c].distinct("id", {"id": {"$in": linked}, "status": "voided"})) if linked else set()
    lines = [ln for ln in lines if not ln.get("paycheck_id") or ln["paycheck_id"] in voided]
    invs = {i["id"]: i async for i in db[inv_c].find({"id": {"$in": list({ln["invoice_id"] for ln in lines})}, "status": {"$ne": "voided"}},
                                                      {"_id": 0, "id": 1, "invoice_number": 1, "period_start": 1, "period_end": 1, "vendor_id": 1, "legacy_import": 1})}
    vendors = {v["id"]: v["name"] async for v in db[C["vendors"]].find({}, {"_id": 0, "id": 1, "name": 1})}
    pcs = {}
    async for p in db[pc_c].find({"resident_id": {"$in": list({ln["resident_id"] for ln in lines})}, "status": {"$ne": "voided"}},
                                 {"_id": 0, "id": 1, "resident_id": 1, "pay_period_start": 1, "pay_period_end": 1, "gross_amount": 1, "source_info": 1}):
        if not (p.get("source_info") or {}).get("line_id"):  # line-linked paychecks belong to their own line only
            pcs.setdefault(p["resident_id"], []).append(p)
    used, out = set(), []
    for ln in sorted(lines, key=lambda x: x["created_at"]):
        inv = invs.get(ln["invoice_id"])
        if not inv:
            continue
        if inv.get("legacy_import"):  # old platform: match an existing paycheck by invoice #, amount near the week, or overlapping week
            hit = next((p for p in pcs.get(ln["resident_id"], []) if p["id"] not in used and (
                (p.get("source_info") or {}).get("invoice_short_id") == inv["invoice_number"]
                or (abs(p["gross_amount"] - ln["line_pay"]) < 0.01 and _days(p["pay_period_start"], inv["period_start"]) <= 30)
                or _overlap(p["pay_period_start"], p["pay_period_end"], inv["period_start"], inv["period_end"]) >= 4)), None)
            if hit:
                used.add(hit["id"])
                continue
        res = active[ln["resident_id"]]
        out.append({"line_id": ln["id"], "prev_paycheck_id": ln.get("paycheck_id"), "invoice_id": inv["id"], "invoice_number": inv["invoice_number"], "vendor_name": vendors.get(inv["vendor_id"], "—"),
                    "resident_id": ln["resident_id"], "resident_name": f"{res.get('preferred_name') or res.get('first_name', '')} {res.get('last_name', '')}".strip(),
                    "period_start": inv["period_start"], "period_end": inv["period_end"], "reg_hours": ln.get("reg_hours"), "ot_hours": ln.get("ot_hours"),
                    "pay_rate": ln.get("pay_rate"), "line_pay": ln["line_pay"], "legacy": bool(inv.get("legacy_import")), "split": default_split(ln["line_pay"], ln.get("resident_id"))})
    return sorted(out, key=lambda x: (x["period_start"], x["resident_name"]), reverse=True)


async def link_invoice_paychecks(db) -> int:
    """Paychecks made from an invoice line always carry its invoice id, so nothing treats them as hand-typed self-logs."""
    res = await db[C["paychecks"]].update_many({"source_info.kind": "invoice", "source_info.invoice_id": {"$nin": [None, ""]}, "invoice_id": {"$in": [None, ""]}},
                                               [{"$set": {"invoice_id": "$source_info.invoice_id", "invoice_line_id": "$source_info.line_id"}}])
    return res.modified_count


def build(db, get_user) -> APIRouter:
    r = APIRouter(prefix="/fin/paychecks-owed", tags=["finance-engine"])
    lines_c, inv_c, pc_c = C["invoice_lines"], C["invoices"], C["paychecks"]

    async def _owed() -> List[dict]:
        return await owed_rows(db)

    async def _make(line_id: str, split: Optional[dict], user) -> dict:
        row = next((x for x in await _owed() if x["line_id"] == line_id), None)
        if not row:
            raise HTTPException(status_code=409, detail="This invoice line already has a paycheck (or was cleared). Reload.")
        split = split or row["split"]
        _balanced(split, row["line_pay"])
        ts, pid = now(), new_id()
        claim = await db[lines_c].update_one({"id": line_id, "paycheck_id": row["prev_paycheck_id"]}, {"$set": {"paycheck_id": pid}})
        if not claim.modified_count:
            raise HTTPException(status_code=409, detail="This invoice line already has a paycheck. Reload.")
        hrs = f"{row['reg_hours']:g} hrs" + (f" + {row['ot_hours']:g} OT" if row.get("ot_hours") else "") if row.get("reg_hours") is not None else ""
        doc = {"id": pid, "resident_id": row["resident_id"], "pay_period_start": row["period_start"], "pay_period_end": row["period_end"],
               "employer": row["vendor_name"], "gross_amount": round(row["line_pay"], 2), "source": "employer_paycheck", "split": split,
               "notes": f"From labor invoice {row['invoice_number']}" + (f" · {hrs}" if hrs else ""),
               "source_info": {"kind": "invoice", "invoice_id": row["invoice_id"], "invoice_short_id": row["invoice_number"], "line_id": line_id,
                               "label": f"Labor invoice {row['invoice_number']} · work {row['period_start']} → {row['period_end']}",
                               "work_start": row["period_start"], "work_end": row["period_end"]},
               "invoice_id": row["invoice_id"], "invoice_line_id": line_id,
               "self_reported_at": ts, "self_reported_by": actor(user), "verified_by": None, "verified_at": None, "status": "pending_verification",
               "ledger_txn_ids": [], "engine_recommendation": ENGINE, "created_at": ts,
               "history": [history_entry(user, None, "pending_verification", f"Created from labor invoice {row['invoice_number']}")]}
        await db[pc_c].insert_one(dict(doc))
        return doc

    @r.get("")
    async def owed(user=Depends(get_user)):  # noqa: ARG001
        rows = await _owed()
        return {"owed": rows, "count": len(rows), "total": round(sum(x["line_pay"] for x in rows), 2)}

    @r.post("/{line_id}", status_code=201)
    async def create_one(line_id: str, body: Optional[CreateIn] = None, user=Depends(get_user)):
        split = {k: round(v, 2) for k, v in body.split.model_dump().items()} if body and body.split else None
        return await _make(line_id, split, user)

    @r.post("/bulk/create-all", status_code=201)
    async def create_all(body: AllIn, user=Depends(get_user)):
        made, skipped = [], []
        for lid in dict.fromkeys(body.line_ids):
            try:
                made.append((await _make(lid, None, user))["id"])
            except HTTPException:
                skipped.append(lid)
        return {"created": len(made), "paycheck_ids": made, "skipped": skipped}

    @r.post("/{line_id}/dismiss")
    async def dismiss(line_id: str, body: DismissIn, user=Depends(get_user)):
        note = require_note(body.note, "clear this line (e.g. paid on the old platform)")
        if not any(x["line_id"] == line_id for x in await _owed()):
            raise HTTPException(status_code=409, detail="This invoice line already has a paycheck")
        res = await db[lines_c].update_one({"id": line_id}, {"$set": {
            "paycheck_dismissed": True, "paycheck_dismissed_note": note, "paycheck_dismissed_by": actor(user), "paycheck_dismissed_at": now()}})
        if not res.matched_count:
            raise HTTPException(status_code=409, detail="This invoice line already has a paycheck")
        return {"ok": True}

    return r
