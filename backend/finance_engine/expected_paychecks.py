"""Expected paychecks from resident labor invoices. Not money: never touches the ledger until staff confirm it in Log
Paycheck (which runs the normal waterfall). Status is derived on read so void / archive / restore and line edits
flow through automatically: posted stays posted; otherwise the invoice decides (voided/archived/line gone → cancelled)."""
from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel

from resident_engine.access import has

from .common import C, actor, new_id, now

COLL = "fin_expected_paychecks"
LOCK_MIN = 10


def require_fin(user: dict) -> None:
    """Super admins and staff with Finance permission; never residents or partners."""
    if user.get("role") in ("partner_user", "resident") or not (user.get("role") == "super_admin" or has(user, "finance") or has(user, "ledger_corrections")):
        raise HTTPException(status_code=403, detail="Finance access needed")


async def create_for_invoice(db, inv: dict, lines: list, skip_existing: bool = False) -> dict:
    """One Expected entry per resident line with pay > 0 (archived residents too — their last check). Returns {created, skipped}."""
    if inv.get("kind") != "resident_labor" or inv.get("status") == "draft":
        return {"created": 0, "skipped": []}
    v = await db[C["vendors"]].find_one({"id": inv.get("vendor_id")}, {"_id": 0, "name": 1}) or {}
    active = {r["id"] async for r in db.re_residents.find({"id": {"$in": [ln["resident_id"] for ln in lines]}}, {"_id": 0, "id": 1})}
    created, skipped = 0, []
    for ln in lines:
        nm, rid, amt = ln.get("resident_name"), ln.get("resident_id"), round(ln.get("line_pay") or 0, 2)
        if amt <= 0:
            continue
        if rid not in active:
            skipped.append({"resident_id": rid, "resident_name": nm, "reason": "Not created: resident record not found"})
            continue
        if await db[COLL].find_one({"invoice_id": inv["id"], "resident_id": rid}):
            continue
        if skip_existing and await db[C["paychecks"]].find_one({"resident_id": rid, "pay_period_end": inv["period_end"], "status": {"$ne": "voided"}}):
            skipped.append({"resident_id": rid, "resident_name": nm, "reason": "Not created: a paycheck for this period already exists"})
            continue
        await db[COLL].insert_one({"id": new_id(), "resident_id": rid, "resident_name": nm, "invoice_id": inv["id"], "invoice_number": inv.get("invoice_number"),
                                   "vendor_id": inv.get("vendor_id"), "vendor_name": v.get("name") or "", "period_start": inv.get("period_start"),
                                   "period_end": inv.get("period_end"), "amount": amt, "pay_date": inv.get("pay_date"), "status": "expected", "created_at": now()})
        created += 1
    if skipped:
        await db[C["invoices"]].update_one({"id": inv["id"]}, {"$set": {"expected_skipped": skipped}})
    return {"created": created, "skipped": skipped}


async def _view(db, entries: list) -> list:
    """Fill in live status / amount / pay date from the invoice and its lines."""
    iids = list({e["invoice_id"] for e in entries})
    invs = {i["id"]: i async for i in db[C["invoices"]].find({"id": {"$in": iids}}, {"_id": 0, "id": 1, "status": 1, "voided": 1, "archived": 1, "pay_date": 1})}
    pays = {(ln["invoice_id"], ln["resident_id"]): ln.get("line_pay") async for ln in db[C["invoice_lines"]].find({"invoice_id": {"$in": iids}}, {"_id": 0, "invoice_id": 1, "resident_id": 1, "line_pay": 1})}
    logged = {(p["invoice_id"], p["resident_id"]): p["id"] async for p in db[C["paychecks"]].find(
        {"invoice_id": {"$in": iids}, "status": {"$ne": "voided"}}, {"_id": 0, "id": 1, "invoice_id": 1, "resident_id": 1})}
    out = []
    for e in entries:
        inv, pay = invs.get(e["invoice_id"]) or {}, pays.get((e["invoice_id"], e["resident_id"]))
        x = dict(e)
        if e["status"] != "posted" and (e["invoice_id"], e["resident_id"]) in logged:  # logged another way (Paycheck Intake / auto-log)
            x.update(status="posted", paycheck_id=logged[(e["invoice_id"], e["resident_id"])])
        elif e["status"] != "posted":
            dead = not inv or inv.get("voided") or inv.get("status") == "voided" or inv.get("archived") or not pay or pay <= 0
            x["status"] = "cancelled" if dead else "expected"
            if not dead:
                x["amount"], x["pay_date"] = round(pay, 2), inv.get("pay_date") or e.get("pay_date")
        elif inv and (inv.get("voided") or inv.get("archived") or round(pay or 0, 2) != round(e.get("posted_amount") or e["amount"], 2)):
            x["warning"] = f"This resident was already paid ${e.get('posted_amount') or e['amount']:,.2f}. Adjust manually."
        out.append(x)
    return out


class PostedIn(BaseModel):
    paycheck_id: str
    amount: float


def build(db, get_user) -> APIRouter:
    r = APIRouter(prefix="/fin", tags=["finance-engine"])

    def staff(user):
        require_fin(user)

    @r.get("/expected-paychecks")
    async def list_(resident_id: str, status: str = "expected", user=Depends(get_user)):
        staff(user)
        rows = await _view(db, await db[COLL].find({"resident_id": resident_id}, {"_id": 0}).sort("pay_date", 1).to_list(500))
        return {"entries": [x for x in rows if status == "all" or x["status"] == status]}

    @r.post("/expected-paychecks/{eid}/lock")
    async def lock(eid: str, user=Depends(get_user)):
        """Claim the entry before posting so two clicks / two staff can't post it twice."""
        staff(user)
        raw = await db[COLL].find_one({"id": eid}, {"_id": 0})
        e = (await _view(db, [raw]))[0] if raw else None
        if not e or e["status"] != "expected":
            raise HTTPException(status_code=409, detail="This expected paycheck is already posted or cancelled")
        stale = (datetime.now(timezone.utc) - timedelta(minutes=LOCK_MIN)).isoformat()
        res = await db[COLL].update_one({"id": eid, "status": "expected", "$or": [{"locked_at": None}, {"locked_at": {"$lt": stale}}]},
                                        {"$set": {"locked_at": now(), "locked_by": actor(user)}})
        if res.modified_count != 1:
            raise HTTPException(status_code=409, detail="Someone is already posting this paycheck")
        return {"ok": True, "entry": e}

    @r.post("/expected-paychecks/{eid}/unlock")
    async def unlock(eid: str, user=Depends(get_user)):
        staff(user)
        await db[COLL].update_one({"id": eid, "status": "expected"}, {"$set": {"locked_at": None, "locked_by": None}})
        return {"ok": True}

    @r.post("/expected-paychecks/{eid}/posted")
    async def posted(eid: str, body: PostedIn, user=Depends(get_user)):
        staff(user)
        pc = await db[C["paychecks"]].find_one({"id": body.paycheck_id}, {"_id": 0, "id": 1, "resident_id": 1, "ledger_txn_ids": 1, "transaction_ids": 1})
        e = await db[COLL].find_one({"id": eid}, {"_id": 0})
        if not pc or not e or pc["resident_id"] != e["resident_id"]:
            raise HTTPException(status_code=404, detail="Paycheck not found for this resident")
        txns = [t["id"] async for t in db[C["transactions"]].find({"reference_id": pc["id"]}, {"_id": 0, "id": 1})]
        res = await db[COLL].update_one({"id": eid, "status": "expected"}, {"$set": {"status": "posted", "paycheck_id": pc["id"], "ledger_txn_ids": txns,
                                        "posted_amount": round(body.amount, 2), "amount_changed": round(body.amount, 2) != round(e["amount"], 2),
                                        "posted_by": actor(user), "posted_at": now(), "locked_at": None}})
        if res.modified_count != 1:
            raise HTTPException(status_code=409, detail="Already posted")
        await db[C["paychecks"]].update_one({"id": pc["id"]}, {"$set": {"expected_paycheck_id": eid, "invoice_id": e["invoice_id"]}})
        return {"ok": True}

    @r.get("/invoices/{iid}/expected-paychecks")
    async def for_invoice(iid: str, user=Depends(get_user)):
        staff(user)
        inv = await db[C["invoices"]].find_one({"id": iid}, {"_id": 0, "expected_skipped": 1, "kind": 1})
        rows = await _view(db, await db[COLL].find({"invoice_id": iid}, {"_id": 0}).to_list(500))
        return {"entries": rows, "skipped": (inv or {}).get("expected_skipped") or [], "posted": sum(1 for x in rows if x["status"] == "posted"), "total": len(rows)}

    @r.post("/invoices/{iid}/expected-paychecks")
    async def create_existing(iid: str, user=Depends(get_user)):
        if user.get("role") != "super_admin":
            raise HTTPException(status_code=403, detail="Super admins only")
        inv = await db[C["invoices"]].find_one({"id": iid}, {"_id": 0})
        if not inv or inv.get("kind") != "resident_labor":
            raise HTTPException(status_code=404, detail="Labor invoice not found")
        if inv.get("status") in ("paid", "voided", "draft") or inv.get("archived"):
            raise HTTPException(status_code=409, detail="Only awaiting-payment invoices can get expected paychecks")
        lines = await db[C["invoice_lines"]].find({"invoice_id": iid}, {"_id": 0}).to_list(500)
        return await create_for_invoice(db, inv, lines, skip_existing=True)

    return r
