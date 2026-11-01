"""Paycheck allocation waterfall: PACT Fee (past due, then this week) → Rent (past due, then this week) → Line of Credit
→ Cash in Hand. Used to auto-fill the split; a split that breaks the order is saved with `waterfall.breaks` for the Problems Inbox."""
from datetime import datetime

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel

from .common import C, actor, now, require_note
from .dues import ET, friday, weeks_for

STEPS = (("case_management", "PACT Fee (this week)"), ("rent", "Rent (this week)"), ("loan", "Line of Credit (older weeks, fees)"))


async def needs(db, rid: str, week: str | None = None) -> dict:
    """Current week first: that week's PACT Fee, then its Rent, then the Line of Credit (older weeks already sit there)."""
    b = await weeks_for(db, rid)
    wk = week or friday(datetime.now(ET).date()).isoformat()
    row = next((x for x in b["weeks_detail"] if x["week_ending"] == wk), None)
    cm, rent = (round(row["week_cm_owed"], 2), round(row["week_rent_owed"], 2)) if row else (0.0, 0.0)
    return {"case_management": cm, "rent": rent, "loan": round(max(b["line_of_credit"] - cm - rent, 0), 2), "week": wk}


def allocate(amount: float, need: dict) -> dict:
    """Safety floor first (short week: Rent & CM 35% each, resident keeps 30%); otherwise CM → Rent → Line of Credit → Cash in Hand."""
    from .cash_ledger import floor_split  # noqa: PLC0415
    left, split = round(amount, 2), {"tithe": 0.0, "savings": 0.0}
    f = floor_split(amount, need["case_management"], need["rent"], need.get("floor", False))
    if f["rule"] == "safety_floor":
        return {**split, "case_management": f["case_management"], "rent": f["rent"], "loan": 0.0, "checking": f["net"]}
    for k, _ in STEPS:
        split[k] = round(min(left, need[k]), 2)
        left = round(left - split[k], 2)
    split["checking"] = left
    return split


def breaks(split: dict, need: dict) -> list:
    from .cash_ledger import floor_split  # noqa: PLC0415
    f = floor_split(sum(split.values()), need["case_management"], need["rent"], need.get("floor", False))
    if f["rule"] == "safety_floor" and split.get("case_management", 0) >= f["case_management"] - 0.005 and split.get("rent", 0) >= f["rent"] - 0.005:
        return []
    cm_short = split.get("case_management", 0) < need["case_management"] - 0.005
    rent_short = split.get("rent", 0) < need["rent"] - 0.005
    out = []
    if split.get("rent", 0) > 0.005 and cm_short:
        out.append({"code": "rent_before_cm", "text": f"${split['rent']:,.2f} went to Rent while ${need['case_management'] - split.get('case_management', 0):,.2f} of PACT Fee was still due"})
    if split.get("loan", 0) > 0.005 and (cm_short or rent_short):
        out.append({"code": "loc_before_dues", "text": f"${split['loan']:,.2f} went to Line of Credit while {'PACT Fee' if cm_short else ''}{' and ' if cm_short and rent_short else ''}{'Rent' if rent_short else ''} still had a deficit"})
    released = round(sum(split.get(k, 0) for k in ("checking", "savings", "tithe")), 2)
    if released > 0.005 and (cm_short or rent_short):
        out.append({"code": "released_with_deficit", "text": f"${released:,.2f} went to Cash / Savings while {'PACT Fee' if cm_short else ''}{' and ' if cm_short and rent_short else ''}{'Rent' if rent_short else ''} still had a deficit"})
    return out


async def check(db, rid: str, split: dict, week: str | None = None) -> dict:
    from .cash_ledger import floor_on  # noqa: PLC0415
    from .common import derive_balances  # noqa: PLC0415
    need = {**await needs(db, rid, week), "floor": floor_on(rid)}
    need["loan"] = round(min(need["loan"], max(-(await derive_balances(rid, db))["loan"], 0)), 2)  # same cap the Log paycheck window uses
    return {"needs": need, "expected": allocate(sum(split.values()), need), "breaks": breaks(split, need), "at": now()}


def letters(s: str | None) -> int:
    return sum(c.isalpha() for c in (s or ""))


async def record_skip(db, user: dict, pc: dict, note: str | None, at_log: bool = False) -> None:
    """Out-of-order split: note + flag on the paycheck, fin_pc_placement (week record) and fin_audit_log. Never touches ledger rows."""
    from .common import new_id  # noqa: PLC0415
    from .pc_place import pc_week  # noqa: PLC0415
    w = pc["waterfall"]
    wk = pc.get("for_week") or (pc_week(pc) or friday(datetime.fromisoformat(pc["pay_period_end"]).date())).isoformat()
    who, ts = actor(user), now()
    reviewed = {"by": who, "at": ts, "note": note, "at_log": at_log} if note else None  # no note (super admin) stays a real problem until someone adds the reason
    await db[C["paychecks"]].update_one({"id": pc["id"]}, {"$set": {"waterfall.reviewed": reviewed, "waterfall.order_skipped": True, "waterfall.note": note, "waterfall.skipped_by": who}})
    await db.fin_pc_placement.update_one({"row_id": f"order:{pc['id']}"}, {"$set": {"row_id": f"order:{pc['id']}", "kind": "order_note", "status": "order_note", "resident_id": pc["resident_id"],
                                                                                   "paycheck_id": pc["id"], "to_week": wk, "order_skipped": True, "note": note, "by": who, "at": ts}}, upsert=True)
    await db.fin_audit_log.insert_one({"id": new_id(), "action": "paycheck_logged_out_of_order", "resident_id": pc["resident_id"], "paycheck_id": pc["id"], "week_ending": wk,
                                       "staff_user": who, "by": who, "at": ts, "placement": pc["split"], "normal_order": w.get("expected"), "breaks": w.get("breaks"),
                                       "order_skipped": True, "note": note, "at_log": at_log})
    from problems import _count  # noqa: PLC0415
    _count.clear()


class ReviewIn(BaseModel):
    note: str


def build(db, get_user) -> APIRouter:
    r = APIRouter(prefix="/fin", tags=["finance-engine"])

    @r.get("/waterfall/{rid}")
    async def plan(rid: str, amount: float = 0, week: str | None = None, user=Depends(get_user)):
        if user.get("role") in ("partner_user", "resident"):
            raise HTTPException(status_code=403, detail="Staff only")
        from .cash_ledger import floor_on  # noqa: PLC0415
        need = {**await needs(db, rid, week), "floor": floor_on(rid)}
        return {"needs": need, "split": allocate(max(amount, 0), need), "order": [{"key": k, "label": label} for k, label in STEPS]}

    @r.post("/paychecks/{pid}/waterfall-review")
    async def review(pid: str, body: ReviewIn, user=Depends(get_user)):
        if user.get("role") in ("partner_user", "resident"):
            raise HTTPException(status_code=403, detail="Staff only")
        note = require_note(body.note, "mark the split reviewed")
        if letters(note) < 5:
            raise HTTPException(status_code=422, detail="The reason needs at least 5 letters")
        pc = await db[C["paychecks"]].find_one({"id": pid, "waterfall.breaks.0": {"$exists": True}}, {"_id": 0})
        if not pc:
            raise HTTPException(status_code=404, detail="No waterfall alert on this paycheck")
        await record_skip(db, user, pc, note)
        from problems import _count  # noqa: PLC0415
        _count.clear()
        return {"ok": True}

    return r
