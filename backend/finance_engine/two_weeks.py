"""A 2-week check on one invoice line: split the line in half — first half counts in the previous pay week, second half in the invoice's week.
The line's old paycheck is voided (ledger reversed) and the sync logs one half-paycheck per week. Invoice total unchanged."""
from datetime import timedelta

from fastapi import APIRouter, Depends, HTTPException

from .common import C, actor, history_entry, new_id, now, post_row

HALVE = ("line_pay", "line_total", "line_bill", "unit_amount", "reg_hours", "ot_hours", "agency_overhead")
MOVED = ("payroll_float", "cash_back", "cash_receipt", "ministry_payout", "check_deposit", "digital_payment")


async def _void(db, pc: dict, user: dict, note: str):
    if not (await db[C["paychecks"]].update_one({"id": pc["id"], "status": {"$ne": "voided"}}, {"$set": {"status": "voided", "voided_by": actor(user), "voided_at": now(), "updated_at": now()},
                                                                                            "$push": {"history": history_entry(user, pc["status"], "voided", note)}})).modified_count:
        return
    async for t in db[C["transactions"]].find({"reference_id": pc["id"], "voided": {"$ne": True}, "void_of": {"$exists": False}}, {"_id": 0}):
        row = await post_row(db, user, resident_id=t["resident_id"], type="correction", bucket=t["bucket"], amount=t["amount"], direction="credit" if t["direction"] == "debit" else "debit",
                             description=f"Paycheck split into 2 weeks · {pc.get('pay_period_end')}", reference_id=pc["id"], reference_type="paycheck_correction", reason=note,
                             original_txn_id=t["id"], void_of=t["id"])
        await db[C["transactions"]].update_one({"id": t["id"]}, {"$set": {"voided": True, "voided_by_txn": row["id"]}})


async def split_line(db, lid: str, user: dict) -> dict:
    from .cash_ledger import REG  # noqa: PLC0415
    from .invoice_pc_sync import sync  # noqa: PLC0415
    from .selflog_undo import pay_week  # noqa: PLC0415
    ln = await db[C["invoice_lines"]].find_one({"id": lid}, {"_id": 0})
    if not ln or not ln.get("resident_id") or not (ln.get("line_pay") or 0) > 0:
        raise HTTPException(status_code=404, detail="Resident invoice line not found")
    if ln.get("covers_week"):
        raise HTTPException(status_code=409, detail="This line is already split into 2 weeks")
    inv = await db[C["invoices"]].find_one({"id": ln["invoice_id"]}, {"_id": 0})
    if not inv or inv.get("status") == "voided" or inv.get("voided"):
        raise HTTPException(status_code=409, detail="Invoice is voided")
    wk2 = pay_week(inv)
    wk1 = wk2 - timedelta(days=7)
    pc = await db[C["paychecks"]].find_one({"id": ln.get("paycheck_id")}, {"_id": 0}) if ln.get("paycheck_id") else None
    moved = bool(pc and (pc.get("cash_cleared") or pc.get("received_at") or pc.get("cash_handed_at")
                         or await db[REG].find_one({"ref": pc["id"], "kind": {"$in": list(MOVED)}, "archived": {"$ne": True}}, {"_id": 1})))
    a = {k: round((ln.get(k) or 0) / 2, 2) for k in HALVE if isinstance(ln.get(k), (int, float))}
    b = {k: round((ln.get(k) or 0) - a[k], 2) for k in a}
    ts, who = now(), actor(user)
    tag = {"split_two_weeks": {"by": who, "at": ts, "from_line_pay": ln["line_pay"], "pair": None}}
    nid = new_id()
    await db[C["invoice_lines"]].insert_one({**ln, **b, "id": nid, "covers_week": wk2.isoformat(), "paycheck_id": None, "created_at": ts,
                                             "description": f"{ln.get('description') or ln.get('resident_name') or ''} · week 2 of 2", "split_two_weeks": {**tag["split_two_weeks"], "pair": lid}})
    await db[C["invoice_lines"]].update_one({"id": lid}, {"$set": {**a, "covers_week": wk1.isoformat(), "paycheck_id": None,
                                                                   "description": f"{ln.get('description') or ln.get('resident_name') or ''} · week 1 of 2", "split_two_weeks": {**tag["split_two_weeks"], "pair": nid}}})
    if pc:
        await _void(db, pc, user, f"2-week check split in half: ${a['line_pay']:,.2f} week of {wk1} + ${b['line_pay']:,.2f} week of {wk2}")
    await sync(db, ln["resident_id"])
    new = [p async for p in db[C["paychecks"]].find({"invoice_line_id": {"$in": [lid, nid]}, "status": {"$ne": "voided"}}, {"_id": 0, "id": 1, "gross_amount": 1, "invoice_week": 1})]
    if moved:  # cash was already handled on the whole check — the halves don't ask for it again
        await db[C["paychecks"]].update_many({"id": {"$in": [p["id"] for p in new]}}, {"$set": {"cash_cleared": {"by": who, "at": ts, "note": "Cash handled on the original 2-week paycheck"}}})
    await db.fin_audit_log.insert_one({"id": new_id(), "action": "invoice_line_split_two_weeks", "at": ts, "by": who, "line_id": lid, "new_line_id": nid,
                                       "invoice_id": inv["id"], "old_paycheck_id": (pc or {}).get("id"), "new_paychecks": new, "cash_already_moved": moved})
    return {"weeks": [wk1.isoformat(), wk2.isoformat()], "halves": [a["line_pay"], b["line_pay"]], "paychecks": new, "cash_already_moved": moved}


def build(db, get_user) -> APIRouter:
    r = APIRouter(tags=["finance-two-weeks"])

    @r.post("/fin/invoice-lines/{lid}/split-two-weeks")
    async def split(lid: str, user=Depends(get_user)):
        return await split_line(db, lid, user)

    return r
