"""Pay landlord (super admin): records a real payment to the landlord as a fin_landlord_escrow debit, the same collection the
Rent & case management board, the Finance Report (unlocked months) and the landlord history already read. The screen shows
what our records say is owed (rent collected since tracking started − landlord payments − deductions) so it can be cleared."""
from datetime import date, datetime
from zoneinfo import ZoneInfo
from typing import List, Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from .common import C, actor, new_id, now, require_super
from .dues import DUES, RESIDENTS
from .flow import FLOW

COLL = "fin_landlord_escrow"


def _today() -> date:
    return datetime.now(ZoneInfo("America/New_York")).date()  # months turn over at Eastern midnight
METHODS = ("check", "ach", "cash", "money_order", "card", "other")


class PayIn(BaseModel):
    date: str
    amount: float = Field(gt=0)
    method: str = "check"
    check_number: Optional[str] = None
    vendor_id: Optional[str] = None
    payee: Optional[str] = None
    covers_from: Optional[str] = None
    covers_to: Optional[str] = None
    resident_ids: List[str] = []
    memo: Optional[str] = None


class VoidIn(BaseModel):
    reason: str


def _view(e: dict) -> dict:
    keys = ("id", "amount", "method", "check_number", "vendor_id", "payee", "covers_from", "covers_to", "resident_ids", "resident_names", "memo", "notes",
            "source", "created_by", "created_at", "voided", "void_reason", "voided_by", "voided_at")
    return {**{k: e.get(k) for k in keys}, "date": (e.get("occurred_at") or "")[:10]}


async def rent_waiting(f: str, t: str) -> dict:
    """Rent lines in the Rent escrow tab whose invoice / vendor check isn't paid yet (same rule as the tab total)."""
    rows = await FLOW["category_rows"]("accounts", f, t)
    w = [x for x in rows if x.get("part") == "rent" and x["direction"] == "credit" and x.get("pay_status") == "waiting" and not x.get("voided") and not x.get("void_of")]
    return {"waiting": round(sum(x["amount"] for x in w), 2), "count": len(w)}


async def claim_outstanding_check(db, amount: float, payment_id: str, by: str) -> dict | None:
    """A payment matching a check already taken out of an account's locked opening balance is that check — never deduct it twice."""
    acct = await db.bank_accounts.find_one({"opening_balance.detail.outstanding_checks": {"$elemMatch": {"amount": round(amount, 2), "recorded": None}}}, {"_id": 0, "id": 1, "nickname": 1, "last4": 1, "opening_balance": 1})
    if not acct:
        return None
    checks = acct["opening_balance"]["detail"]["outstanding_checks"]
    i = next(i for i, c in enumerate(checks) if c["amount"] == round(amount, 2) and not c.get("recorded"))
    r = await db.bank_accounts.update_one({"id": acct["id"], f"opening_balance.detail.outstanding_checks.{i}.recorded": None},
                                          {"$set": {f"opening_balance.detail.outstanding_checks.{i}.recorded": {"payment_id": payment_id, "by": by, "at": now()}}})
    return {"account_id": acct["id"], "account": f"{acct['nickname']} ...{acct.get('last4')}", "index": i, "memo": checks[i].get("memo")} if r.modified_count else None


def build(db, get_user) -> APIRouter:
    r = APIRouter(prefix="/fin/landlord/pay", tags=["finance-landlord"])

    async def owed(user) -> dict:
        """Owed out of money actually received — rent counts when it lands: the employer's invoice payment date or a logged
        self-pay paycheck's pay date (same rule as the Org Ledger and the Finance Report month card)."""
        from .org_ledger import rent_escrow_received  # noqa: PLC0415
        b = (await DUES["board"](month=_today().strftime("%Y-%m"), week=None, user=user))["to_date"]
        out = {k: b[k] for k in ("landlord_paid", "deducted", "since")}
        got = await rent_escrow_received(db, b["since"], _today().isoformat())
        w = await rent_waiting(b["since"], _today().isoformat())
        owe = round(got - b["landlord_paid"] - b["deducted"], 2)
        out.update({"rent_collected": got, "rent_received": got, "rent_waiting": w["waiting"], "rent_waiting_count": w["count"],
                    "owed_received": owe, "owed_to_landlord": round(owe + w["waiting"], 2)})
        return out

    @r.get("/by-month")
    async def by_month(user=Depends(get_user)):
        """Owed to the landlord month by month by when the rent money arrived, newest first, with a running total."""
        require_super(user, "see what's owed to the landlord")
        b0 = await DUES["board"](month=_today().strftime("%Y-%m"), week=None, user=user)
        y, m = map(int, b0["to_date"]["since"][:7].split("-"))
        months, rows, run = [], [], 0.0
        while (y, m) <= (_today().year, _today().month):
            months.append(f"{y:04d}-{m:02d}")
            y, m = (y + 1, 1) if m == 12 else (y, m + 1)
        for mo in months:
            b = b0 if mo == months[-1] else await DUES["board"](month=mo, week=None, user=user)
            p = b["period"]
            w = await rent_waiting(p["date_from"], p["date_to"])
            owe = round(p["rent_escrow_received"] - p["landlord_paid"] - p["deducted"], 2)
            run = round(run + owe, 2)
            rows.append({"month": mo, "rent_collected": p["rent_escrow_received"], "rent_waiting": w["waiting"], "landlord_paid": p["landlord_paid"],
                         "deducted": p["deducted"], "owed": owe, "running": run, "checks": p["checks"]})
        return {"months": rows[::-1], "total_owed": run, "since": b0["to_date"]["since"]}

    @r.get("")
    async def screen(user=Depends(get_user)):
        require_super(user, "pay the landlord")
        lls = [v async for v in db[C["vendors"]].find({"type": "landlord", "archived": {"$ne": True}}, {"_id": 0, "id": 1, "name": 1})]
        res = [x async for x in db[RESIDENTS].find({"status": {"$ne": "archived"}}, {"_id": 0, "id": 1, "name": 1, "first_name": 1, "last_name": 1}).sort("name", 1)]
        recent = [_view(e) async for e in db[COLL].find({"kind": "debit", "source": "pay_landlord"}, {"_id": 0}).sort("occurred_at", -1).limit(25)]
        return {"owed": await owed(user), "landlords": lls, "methods": list(METHODS), "recent": recent,
                "residents": [{"id": x["id"], "name": x.get("name") or f"{x.get('first_name') or ''} {x.get('last_name') or ''}".strip()} for x in res]}

    @r.post("")
    async def pay(body: PayIn, user=Depends(get_user)):
        require_super(user, "pay the landlord")
        if body.method not in METHODS:
            raise HTTPException(status_code=422, detail="Pick how it was paid")
        if body.method == "check" and not (body.check_number or "").strip():
            raise HTTPException(status_code=422, detail="Enter the check number")
        if len(body.date) != 10:
            raise HTTPException(status_code=422, detail="Enter the date paid")
        vendor = await db[C["vendors"]].find_one({"id": body.vendor_id}, {"_id": 0, "id": 1, "name": 1}) if body.vendor_id else None
        payee = (vendor or {}).get("name") or (body.payee or "").strip()
        if not payee:
            raise HTTPException(status_code=422, detail="Pick or type who was paid")
        names = {x["id"]: x.get("name") or f"{x.get('first_name') or ''} {x.get('last_name') or ''}".strip()
                 async for x in db[RESIDENTS].find({"id": {"$in": body.resident_ids}}, {"_id": 0, "id": 1, "name": 1, "first_name": 1, "last_name": 1})}
        covers = f"{body.covers_from or '?'} → {body.covers_to or '?'}" if body.covers_from or body.covers_to else ""
        notes = " · ".join(x for x in ("Landlord rent payment", payee, f"{body.method.replace('_', ' ')}{' #' + body.check_number.strip() if body.check_number else ''}",
                                       f"covers {covers}" if covers else "", (body.memo or "").strip()) if x)
        doc = {"id": new_id(), "kind": "debit", "amount": round(body.amount, 2), "occurred_at": f"{body.date}T12:00:00-04:00", "cycle": body.date[:7], "source": "pay_landlord",
               "notes": notes, "method": body.method, "check_number": (body.check_number or "").strip() or None, "vendor_id": (vendor or {}).get("id"), "payee": payee,
               "covers_from": body.covers_from, "covers_to": body.covers_to, "resident_ids": body.resident_ids, "resident_names": [names.get(i, "") for i in body.resident_ids],
               "memo": (body.memo or "").strip() or None, "resident_id": None, "created_at": now(), "created_by": actor(user)}
        await db[COLL].insert_one(doc)
        await db.fin_audit_log.insert_one({"id": new_id(), "action": "landlord_payment", "by": actor(user), "at": now(), "payment_id": doc["id"], "amount": doc["amount"]})
        match = await claim_outstanding_check(db, doc["amount"], doc["id"], user.get("email"))
        if match:
            await db[COLL].update_one({"id": doc["id"]}, {"$set": {"outstanding_check": match}})
            return {"ok": True, "payment": _view(doc), "owed": await owed(user),
                    "notice": f"Matched the outstanding {match['memo'] or 'check'} already taken out of {match['account']}'s opening balance — not deducted again"}
        from .cash_ledger import OPERATING, post as cash_post  # noqa: PLC0415
        await cash_post(db, OPERATING, -doc["amount"], "landlord_escrow", doc["id"], f"Landlord escrow remittance · {payee}", user.get("email"), body.date)
        return {"ok": True, "payment": _view(doc), "owed": await owed(user)}

    @r.post("/{pid}/void")
    async def void(pid: str, body: VoidIn, user=Depends(get_user)):
        require_super(user, "void a landlord payment")
        if len((body.reason or "").strip()) < 3:
            raise HTTPException(status_code=422, detail="Write a short reason")
        res = await db[COLL].update_one({"id": pid, "source": "pay_landlord", "voided": {"$ne": True}},
                                        {"$set": {"voided": True, "void_reason": body.reason.strip(), "voided_by": actor(user), "voided_at": now()}})
        if not res.matched_count:
            raise HTTPException(status_code=404, detail="Payment not found or already voided")
        await db.fin_audit_log.insert_one({"id": new_id(), "action": "landlord_payment_void", "by": actor(user), "at": now(), "payment_id": pid, "reason": body.reason.strip()})
        pay_doc = await db[COLL].find_one({"id": pid}, {"_id": 0, "outstanding_check": 1})
        if (pay_doc or {}).get("outstanding_check"):
            m = pay_doc["outstanding_check"]
            await db.bank_accounts.update_one({"id": m["account_id"]}, {"$set": {f"opening_balance.detail.outstanding_checks.{m['index']}.recorded": None}})
        from .cash_ledger import reverse as cash_reverse  # noqa: PLC0415
        await cash_reverse(db, "landlord_escrow", pid, user.get("email"), f"landlord payment voided · {body.reason.strip()}")
        return {"ok": True, "owed": await owed(user)}

    return r
