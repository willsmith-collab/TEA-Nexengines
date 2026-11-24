"""TEA Stipend (owner, Nov 2026): TEA pays a resident directly for one week. It runs through the standard waterfall (PACT Fee →
Rent → Line of Credit → Cash in Hand). Rent and PACT Fee are covered internally — never owed to the landlord, never on the
admin fee board. Staff place every dollar themselves and pick Bank or Petty Cash; the Cash in Hand is paid out when the stipend is created."""
from datetime import date, timedelta

from fastapi import APIRouter, Depends, HTTPException
from typing import Literal

from pydantic import BaseModel, Field

from .common import C, ENGINE, RESIDENTS, actor, history_entry, new_id, now, post_row
from .dues import friday
from .paychecks import SOURCES, SPLIT_BUCKET

TEA_NAME = "The Exchange Alliance (TEA)"
NOTE = {"rent": "covered by TEA", "case_management": "covered by TEA", "loan": "Line of Credit payback", "checking": "paid out by TEA"}
LABEL = {"rent": "Rent", "case_management": "PACT Fee", "loan": "Line of Credit", "checking": "Cash in Hand", "savings": "Savings", "tithe": "Tithe"}


class StipendIn(BaseModel):
    resident_id: str
    week_ending: str  # the Friday the stipend covers
    amount: float = Field(gt=0)
    note: str = ""
    split: dict[Literal["rent", "case_management", "loan", "savings", "checking"], float]  # staff place every dollar themselves
    from_account: Literal["petty", "bank"]  # where the Cash in Hand is paid out from


async def tea_vendor(db) -> dict:
    v = await db[C["vendors"]].find_one({"tea_internal": True}, {"_id": 0})
    if v:
        return v
    ts = now()
    v = {"id": new_id(), "name": TEA_NAME, "type": "internal", "tea_internal": True, "archived": False, "created_at": ts, "updated_at": ts}
    await db[C["vendors"]].update_one({"tea_internal": True}, {"$setOnInsert": dict(v)}, upsert=True)
    return await db[C["vendors"]].find_one({"tea_internal": True}, {"_id": 0})


async def _split(db, rid: str, pe: str, g: float) -> dict:
    from .waterfall import allocate, needs  # noqa: PLC0415
    s = allocate(g, await needs(db, rid, pe))
    return {k: round(s.get(k) or 0, 2) for k in ("tithe", "rent", "case_management", "savings", "loan", "checking")}


def _week(v: str) -> date:
    try:
        return friday(date.fromisoformat(v))
    except ValueError:
        raise HTTPException(status_code=422, detail="Pick the week the stipend covers")


def build(db, get_user) -> APIRouter:
    r = APIRouter(prefix="/fin/tea-stipend", tags=["finance-engine"])

    @r.get("/preview")
    async def preview(resident_id: str, week_ending: str, amount: float, user=Depends(get_user)):  # noqa: ARG001
        if amount <= 0:
            raise HTTPException(status_code=422, detail="Enter the stipend amount")
        wk = _week(week_ending).isoformat()
        return {"week_ending": wk, "split": await _split(db, resident_id, wk, round(amount, 2))}

    @r.post("", status_code=201)
    async def create(body: StipendIn, user=Depends(get_user)):
        from resident_engine.access import has  # noqa: PLC0415
        if not has(user, "tea_stipend"):
            raise HTTPException(status_code=403, detail="You need the TEA Stipend permission")
        wk = _week(body.week_ending)
        res = await db[RESIDENTS].find_one({"id": body.resident_id}, {"_id": 0, "id": 1, "first_name": 1, "last_name": 1, "preferred_name": 1})
        if not res:
            raise HTTPException(status_code=404, detail="Resident not found")
        nm = f"{res.get('preferred_name') or res.get('first_name') or ''} {res.get('last_name') or ''}".strip()
        g, ps, pe = round(body.amount, 2), (wk - timedelta(days=6)).isoformat(), wk.isoformat()
        split = {k: round(max(body.split.get(k) or 0, 0), 2) for k in ("tithe", "rent", "case_management", "savings", "loan", "checking")}
        if any((v or 0) < 0 for v in body.split.values()):
            raise HTTPException(status_code=422, detail="Amounts can't be negative")
        if abs(sum(split.values()) - g) > 0.005:
            raise HTTPException(status_code=422, detail=f"Rent + PACT Fee + Line of Credit + Savings + Cash in Hand (${sum(split.values()):,.2f}) must add up to the stipend ${g:,.2f}")
        v, ts, iid, lid, pid = await tea_vendor(db), now(), new_id(), new_id(), new_id()
        num = "STP-" + iid.replace("-", "")[:6].upper()
        pay = {"amount": g, "txn_ids": [], "paid_by": actor(user), "paid_at": ts, "received_on": ts[:10], "method": "tea_stipend",
               "memo": "TEA Stipend · Rent & PACT Fee covered by TEA · no money in"}
        inv = {"id": iid, "vendor_id": v["id"], "flow": "receivable", "kind": "tea_stipend", "stipend": True, "ministry": True, "resident_ids": [body.resident_id],
               "invoice_number": num, "invoice_date": ts[:10], "period_start": ps, "period_end": pe, "pay_date": pe, "board_week": pe, "pay_week_override": pe,
               "self_reported": False, "status": "paid", "voided": False, "total_amount": g, "total_pay": g, "agency_margin": 0.0, "paid_amount": g, "payments": [pay],
               "memo": body.note.strip(), "stipend_split": split, "submitted_by": actor(user), "submitted_at": ts, "approved_by": actor(user), "approved_at": ts,
               "paid_by": actor(user), "paid_at": ts, "void_reason": None, "document_url": None, "created_by": actor(user), "engine_recommendation": ENGINE, "created_at": ts, "updated_at": ts}
        line = {"id": lid, "invoice_id": iid, "resident_id": body.resident_id, "resident_name": nm, "description": f"{nm} · TEA Stipend · week ending {pe}",
                "quantity": 1, "unit_amount": g, "line_total": g, "bucket": "payroll", "line_bill": g, "line_pay": g, "exact_pay": True, "agency_overhead": 0.0,
                "paycheck_id": pid, "paycheck_linked_by": "tea_stipend", "engine_recommendation": ENGINE, "created_at": ts}
        what = f"TEA Stipend {num} · Rent & PACT Fee covered by TEA (no money moves) · Cash in Hand is paid out by TEA"
        pc = {"id": pid, "resident_id": body.resident_id, "pay_period_start": ps, "pay_period_end": pe, "employer": TEA_NAME, "gross_amount": g, "source": "ministry_work",
              "stipend": True, "split": split, "notes": what, "invoice_id": iid, "invoice_line_id": lid, "invoice_week": pe, "status": "verified", "no_cash": True,
              "source_info": {"kind": "invoice", "invoice_id": iid, "invoice_short_id": num, "line_id": lid, "label": f"TEA Stipend {num} · week ending {pe}", "work_start": ps, "work_end": pe},
              "self_reported_at": ts, "self_reported_by": actor(user), "verified_by": actor(user), "verified_at": ts, "split_edited_at": ts, "rest_to_cash_at": ts,
              "engine_recommendation": ENGINE, "created_at": ts, "history": [history_entry(user, None, "verified", what)]}
        await db[C["invoices"]].insert_one(dict(inv))
        await db[C["invoice_lines"]].insert_one(dict(line))
        await db[C["paychecks"]].insert_one(dict(pc))
        ids = []
        for k, amt in split.items():
            if amt > 0 and k in SPLIT_BUCKET:
                t = await post_row(db, user, resident_id=body.resident_id, type=SOURCES["ministry_work"], bucket=SPLIT_BUCKET[k], amount=amt, direction="credit",
                                   description=f"TEA Stipend · {LABEL[k]} · {NOTE.get(k, '')} · week ending {pe}", reference_id=pid, reference_type="fin_paychecks")
                ids.append(t["id"])
        await db[C["paychecks"]].update_one({"id": pid}, {"$set": {"ledger_txn_ids": ids}})
        await db.fin_audit_log.insert_one({"id": new_id(), "action": "tea_stipend", "at": ts, "by": actor(user), "resident_id": body.resident_id, "invoice_id": iid, "paycheck_id": pid, "split": split})
        if split["checking"] > 0:
            from .paychecks import HandOutIn, hand_out  # noqa: PLC0415
            await hand_out(db, pid, HandOutIn(from_account=body.from_account), user)
        return {"invoice": {**inv, "vendor_name": v["name"]}, "paycheck_id": pid, "split": split, "paid_from": body.from_account if split["checking"] > 0 else None}

    return r
