"""Paycheck allocation waterfall: Case Management (past due, then this week) → Rent (past due, then this week) → Line of Credit
→ Cash in Hand. Used to auto-fill the split; a split that breaks the order is saved with `waterfall.breaks` for the Problems Inbox."""
from datetime import datetime

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel

from .common import C, actor, now, require_note
from .dues import ET, friday, weeks_for

STEPS = (("case_management", "Case Management (this week)"), ("rent", "Rent (this week)"), ("loan", "Line of Credit (older weeks, fees)"))


async def needs(db, rid: str, week: str | None = None) -> dict:
    """Current week first: that week's Case Management, then its Rent, then the Line of Credit (older weeks already sit there)."""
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
        out.append({"code": "rent_before_cm", "text": f"${split['rent']:,.2f} went to Rent while ${need['case_management'] - split.get('case_management', 0):,.2f} of Case Management was still due"})
    released = round(sum(split.get(k, 0) for k in ("checking", "savings", "tithe")), 2)
    if released > 0.005 and (cm_short or rent_short):
        out.append({"code": "released_with_deficit", "text": f"${released:,.2f} went to Cash / Savings while {'Case Management' if cm_short else ''}{' and ' if cm_short and rent_short else ''}{'Rent' if rent_short else ''} still had a deficit"})
    return out


async def check(db, rid: str, split: dict, week: str | None = None) -> dict:
    from .cash_ledger import floor_on  # noqa: PLC0415
    need = {**await needs(db, rid, week), "floor": floor_on(rid)}
    return {"needs": need, "expected": allocate(sum(split.values()), need), "breaks": breaks(split, need), "at": now()}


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
        res = await db[C["paychecks"]].update_one({"id": pid, "waterfall.breaks.0": {"$exists": True}},
                                                  {"$set": {"waterfall.reviewed": {"by": actor(user), "at": now(), "note": note}}})
        if not res.matched_count:
            raise HTTPException(status_code=404, detail="No waterfall alert on this paycheck")
        from problems import _count  # noqa: PLC0415
        _count.clear()
        return {"ok": True}

    return r
