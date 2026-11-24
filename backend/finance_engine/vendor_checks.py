"""Vendor checks: paychecks wait on the employer's check before they count as Money in on the Finance Report.
Recording a check flips its paychecks to Received (dated by the check); nothing is posted to resident ledgers, so balances,
the waterfall and payouts never move. A reversal is its own record — nothing is deleted."""
import re
from datetime import date, datetime
from typing import List, Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from .common import C, actor, new_id, now
from .flow import BUCKET_CAT, ET, LIVE
from resident_engine.access import has

CHECKS = "fin_vendor_checks"
PAY_BUCKETS = [b for b, c in BUCKET_CAT.items() if c == "paychecks"]


class CheckIn(BaseModel):
    amount: float = Field(gt=0)
    check_date: str = Field(pattern=r"^\d{4}-\d{2}-\d{2}$")
    employer: str = Field(min_length=1, max_length=160)
    check_number: str = Field(default="", max_length=60)
    paycheck_ids: List[str] = Field(min_length=1, max_length=500)
    note: str = Field(default="", max_length=500)
    with_difference: bool = False


class ReasonIn(BaseModel):
    reason: str


def letters(s: str) -> int:
    return len(re.findall(r"[A-Za-z]", s or ""))


async def migrate(db) -> int:
    """One time: every paycheck recorded before this feature counts as Received on the date it came in, so past months don't change."""
    from .flow import received_on  # noqa: PLC0415
    n = 0
    async for p in db[C["paychecks"]].find({"vendor_status": {"$exists": False}}, {"_id": 0, "id": 1, "self_reported_at": 1, "created_at": 1, "legacy_import": 1, "pay_period_end": 1}):
        await db[C["paychecks"]].update_one({"id": p["id"], "vendor_status": {"$exists": False}}, {"$set": {
            "vendor_status": "received", "vendor_received_at": received_on(p).isoformat(), "vendor_check_id": None, "vendor_recorded_by": "migration"}})
        n += 1
    return n


async def amounts(db, ids: list) -> dict:
    """What each paycheck adds to Money in: its employer-pay rows (old portal) or its gross amount (new portal)."""
    out = {}
    async for g in db[C["transactions"]].aggregate([{"$match": {**LIVE, "reference_id": {"$in": ids}, "bucket": {"$in": PAY_BUCKETS}, "voided": {"$ne": True}, "void_of": None}},
                                                    {"$group": {"_id": "$reference_id", "v": {"$sum": {"$cond": [{"$eq": ["$direction", "credit"]}, "$amount", {"$multiply": ["$amount", -1]}]}}}}]):
        out[g["_id"]] = round(g["v"], 2)
    return out


WAITING_Q = {"vendor_status": "waiting", "status": "verified", "archived": {"$ne": True}}


def _norm(s: str) -> str:
    return re.sub(r"[^a-z0-9]", "", (s or "").lower())


async def billed_ids(db, pcs: list) -> set:
    """Paychecks whose employer bills through TEA invoicing (an active invoice covers this resident with this employer, or the
    paycheck is tied to an invoice line). Their money arrives as an invoice payment, so they never go on a vendor check."""
    from .cash_ledger import is_invoiced  # noqa: PLC0415
    if not pcs:
        return set()
    vend = {v["id"]: _norm(v.get("name")) async for v in db.fin_vendors.find({}, {"_id": 0, "id": 1, "name": 1})}
    pairs = set()
    async for i in db.fin_invoices.find({"flow": {"$ne": "payable"}, "status": {"$in": ["draft", "approved", "paid", "submitted", "sent"]}, "voided": {"$ne": True},
                                         "archived": {"$ne": True}, "resident_ids": {"$in": list({p["resident_id"] for p in pcs})}},
                                        {"_id": 0, "vendor_id": 1, "resident_ids": 1}):
        for rid in i.get("resident_ids") or []:
            pairs.add((rid, vend.get(i.get("vendor_id"), "")))
    out = set()
    for p in pcs:
        e = _norm(p.get("employer"))
        if (e and any(rid == p["resident_id"] and v and (v == e or v.startswith(e) or e.startswith(v)) for rid, v in pairs)) or await is_invoiced(db, p):
            out.add(p["id"])
    return out


async def waiting_summary(db) -> dict:
    pcs = await db[C["paychecks"]].find(WAITING_Q, {"_id": 0}).to_list(20000)
    skip = await billed_ids(db, pcs)
    pcs = [p for p in pcs if p["id"] not in skip]
    amt = await amounts(db, [p["id"] for p in pcs]) if pcs else {}
    return {"amount": round(sum(amt.get(p["id"], p.get("gross_amount") or 0) for p in pcs), 2), "count": len(pcs)}


def build(db, get_user) -> APIRouter:
    r = APIRouter(prefix="/fin/vendor-checks", tags=["finance-vendor-checks"])
    P, T = db[C["paychecks"]], db[C["transactions"]]

    def can(user):
        from resident_engine.access import has  # noqa: PLC0415
        if user.get("role") in ("partner_user", "resident") or not (user.get("role") == "super_admin" or has(user, "move_money")):
            raise HTTPException(status_code=403, detail="You don't have access to vendor checks")

    async def amts(ids: list) -> dict:
        return await amounts(db, ids)

    async def waiting_rows(employer: Optional[str] = None) -> list:
        q = dict(WAITING_Q)
        if employer:
            q["employer"] = {"$regex": f"^{re.escape(employer.strip())}$", "$options": "i"}
        pcs = await P.find(q, {"_id": 0}).to_list(5000)
        skip = await billed_ids(db, pcs)  # invoiced employers are paid through TEA invoicing, never by vendor check
        pcs = [{k: p.get(k) for k in ("id", "resident_id", "employer", "pay_period_start", "pay_period_end", "gross_amount", "created_at", "status")} for p in pcs if p["id"] not in skip]
        amt = await amts([p["id"] for p in pcs])
        res = {x["id"]: f"{x.get('first_name', '')} {x.get('last_name', '')}".strip() async for x in db.re_residents.find({"id": {"$in": list({p["resident_id"] for p in pcs})}}, {"_id": 0, "id": 1, "first_name": 1, "last_name": 1})}
        today = datetime.now(ET).date()
        return sorted([{**p, "resident_name": res.get(p["resident_id"], "—"), "amount": amt.get(p["id"], round(p.get("gross_amount") or 0, 2)),
                        "days_waiting": (today - date.fromisoformat(p["created_at"][:10])).days} for p in pcs], key=lambda x: x["created_at"])

    @r.get("/waiting")
    async def waiting(employer: Optional[str] = None, user=Depends(get_user)):
        can(user)
        rows = await waiting_rows(employer)
        return {"rows": rows, "total": round(sum(x["amount"] for x in rows), 2), "count": len(rows), "employers": sorted({x["employer"] for x in rows if x.get("employer")})}

    @r.get("")
    async def list_checks(user=Depends(get_user)):
        can(user)
        return {"checks": await db[CHECKS].find({}, {"_id": 0}).sort("created_at", -1).to_list(100)}

    @r.post("")
    async def record(body: CheckIn, user=Depends(get_user)):
        can(user)
        if date.fromisoformat(body.check_date) > datetime.now(ET).date():
            raise HTTPException(status_code=422, detail="The check date can't be in the future")
        ids = list(dict.fromkeys(body.paycheck_ids))
        amt = await amts(ids)
        pcs = {p["id"]: p async for p in P.find({"id": {"$in": ids}}, {"_id": 0, "id": 1, "gross_amount": 1, "vendor_status": 1, "status": 1})}
        bad = [i for i in ids if i not in pcs or pcs[i].get("vendor_status") != "waiting" or pcs[i].get("status") != "verified"]
        if bad:
            raise HTTPException(status_code=409, detail=f"{len(bad)} of these paychecks are no longer waiting (already on a check, voided or removed). Refresh and try again.")
        billed = await billed_ids(db, await P.find({"id": {"$in": ids}}, {"_id": 0}).to_list(500))
        if billed:
            raise HTTPException(status_code=409, detail=f"{len(billed)} of these paychecks are billed through TEA invoicing — record that money as the invoice payment, not a vendor check")
        total = round(sum(amt.get(i, round(pcs[i].get("gross_amount") or 0, 2)) for i in ids), 2)
        diff = round(body.amount - total, 2)
        if abs(diff) >= 0.005 and not body.with_difference:
            raise HTTPException(status_code=422, detail=f"Selected ${total:,.2f} doesn't match the check ${body.amount:,.2f}")
        if abs(diff) >= 0.005 and letters(body.note) < 5:
            raise HTTPException(status_code=422, detail="Add a note (5+ letters) explaining the difference")
        cid, who, ts = new_id(), actor(user), now()
        # Claim atomically: only paychecks still waiting and on no other check (double tap / second tab can't double-record).
        res = await P.update_many({"id": {"$in": ids}, "vendor_status": "waiting", "vendor_check_id": None, "status": "verified"},
                                  {"$set": {"vendor_status": "received", "vendor_received_at": body.check_date, "vendor_check_id": cid, "vendor_recorded_by": who, "vendor_recorded_at": ts}})
        if res.modified_count != len(ids):
            await P.update_many({"vendor_check_id": cid}, {"$set": {"vendor_status": "waiting", "vendor_received_at": None, "vendor_check_id": None}})
            raise HTTPException(status_code=409, detail="Some of these paychecks were just recorded on another check. Refresh and try again.")
        doc = {"id": cid, "amount": round(body.amount, 2), "check_date": body.check_date, "employer": body.employer.strip(), "check_number": body.check_number.strip() or None,
               "paycheck_ids": ids, "selected_total": total, "variance": diff if abs(diff) >= 0.005 else 0.0, "note": body.note.strip() or None,
               "status": "recorded", "created_at": ts, "created_by": who}
        await db[CHECKS].insert_one(dict(doc))
        await db.fin_audit_log.insert_one({"id": new_id(), "action": "vendor_check_recorded", "check_id": cid, "amount": doc["amount"], "paychecks": len(ids), "by": who, "at": ts})
        from .funding import evaluate  # noqa: PLC0415
        for rid in await db[C["paychecks"]].distinct("resident_id", {"id": {"$in": ids}}):
            await evaluate(db, user, rid, "vendor check recorded")
        return doc

    @r.post("/{cid}/reverse")
    async def reverse(cid: str, body: ReasonIn, user=Depends(get_user)):
        if not has(user, "reverse_vendor_check"):
            raise HTTPException(status_code=403, detail="You need the Reverse vendor checks permission")
        if letters(body.reason) < 5:
            raise HTTPException(status_code=422, detail="Add a reason (5+ letters)")
        who, ts = actor(user), now()
        chk = await db[CHECKS].find_one_and_update({"id": cid, "status": "recorded"}, {"$set": {"status": "reversed", "reversed_at": ts, "reversed_by": who, "reverse_reason": body.reason.strip()}})
        if not chk:
            raise HTTPException(status_code=409, detail="This check isn't recorded (already reversed or not found)")
        await P.update_many({"vendor_check_id": cid}, {"$set": {"vendor_status": "waiting", "vendor_received_at": None, "vendor_check_id": None, "vendor_reversed_from": cid}})
        await db[CHECKS].insert_one({"id": new_id(), "kind": "reversal", "reverses": cid, "amount": -chk["amount"], "check_date": chk["check_date"], "employer": chk["employer"],
                                     "paycheck_ids": chk["paycheck_ids"], "status": "reversal", "note": body.reason.strip(), "created_at": ts, "created_by": who})
        await db.fin_audit_log.insert_one({"id": new_id(), "action": "vendor_check_reversed", "check_id": cid, "reason": body.reason.strip(), "by": who, "at": ts})
        from .funding import evaluate  # noqa: PLC0415
        for rid in await db[C["paychecks"]].distinct("resident_id", {"id": {"$in": chk["paycheck_ids"]}}):
            await evaluate(db, user, rid, "vendor check reversed", protect_received=False)
        return {"ok": True, "returned_to_waiting": len(chk["paycheck_ids"])}

    return r
