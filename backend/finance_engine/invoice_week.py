"""Move an employer invoice to another pay week (e.g. two invoices whose work weeks overlap both land on one Friday).
The week board, the ledger weeks and the invoice's paycheck all follow the picked Friday; clearing it goes back to the rule."""
import re
from datetime import date, timedelta
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel

from .common import C, actor, new_id, now


class WeekIn(BaseModel):
    week: Optional[str] = None
    note: str


def build(db, get_user) -> APIRouter:
    r = APIRouter(prefix="/fin/invoice-week", tags=["finance-invoice-week"])

    @r.post("/{iid}")
    async def move(iid: str, body: WeekIn, user=Depends(get_user)):
        from .legacy_mirror import allowed  # noqa: PLC0415
        if not allowed(user):
            raise HTTPException(status_code=403, detail="Only a super admin or PMC can move an invoice to another week")
        if len(re.findall(r"[A-Za-z]", body.note or "")) < 5:
            raise HTTPException(status_code=422, detail="Write a note of at least 5 letters")
        wk = None
        if body.week:
            try:
                wk = date.fromisoformat(body.week[:10])
            except ValueError:
                raise HTTPException(status_code=422, detail="Pick a week-ending Friday") from None
            if wk.weekday() != 4:
                raise HTTPException(status_code=422, detail=f"{wk} isn't a Friday")
            from .ledger_weeks import CUTOVER  # noqa: PLC0415
            if wk < CUTOVER or wk > date.today() + timedelta(days=21):
                raise HTTPException(status_code=422, detail=f"Pick a Friday between {CUTOVER} and three weeks from today")
        inv = await db[C["invoices"]].find_one({"id": iid}, {"_id": 0, "id": 1, "invoice_number": 1, "pay_week_override": 1, "flow": 1})
        if not inv or inv.get("flow") not in (None, "receivable"):  # new employer invoices may not carry a flow yet
            raise HTTPException(status_code=404, detail="Employer invoice not found")
        who = actor(user)
        upd = {"$set": {"pay_week_override": wk.isoformat()}} if wk else {"$unset": {"pay_week_override": ""}}
        await db[C["invoices"]].update_one({"id": iid}, {**upd, "$push": {"history": {"at": now(), "by": who, "action": "pay_week_moved",
                                                                                      "from": inv.get("pay_week_override"), "to": wk.isoformat() if wk else None, "note": body.note}}})
        rids = await db[C["invoice_lines"]].distinct("resident_id", {"invoice_id": iid, "resident_id": {"$nin": [None, ""]}})
        from .dues import weeks_for  # noqa: PLC0415
        from .invoice_pc_sync import sync  # noqa: PLC0415
        for rid in rids:
            await sync(db, rid)  # the invoice's paycheck follows (invoice_week)
            await weeks_for(db, rid, sync=True)
        await db.fin_audit_log.insert_one({"id": new_id(), "action": "invoice_pay_week_moved", "by": who, "at": now(), "invoice_id": iid, "invoice_number": inv.get("invoice_number"),
                                           "from": inv.get("pay_week_override"), "to": wk.isoformat() if wk else None, "note": body.note, "residents": rids})
        return {"ok": True, "week": wk.isoformat() if wk else None, "residents": len(rids)}

    return r
