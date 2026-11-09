"""Recurring Operating Overhead / Fleet & Facilities: 12 approved monthly charges paid from TEA-First Reliance ...1403 from Nov 2026.
Kept apart from Exhibit A/B debt service and Kingston Hilton rent escrow. Each month's bill auto-drafts from ...1403 on its due date (Eastern).
A legacy draft that still hit Citizens during the cutover is recorded as an Operating Reimbursement: the draft out of Citizens plus an exact
matching transfer ...1403 → Citizens, so the cost lands on ...1403 only once."""
import calendar
import uuid
from datetime import date, datetime, timezone

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from cutover import ACCOUNT_ID, START, _months, today_et

REG = "fin_recurring_overhead"
VERSION = 1
LABEL = "Operating Overhead / Fleet & Facilities"
# key, vendor, amount, due day, purpose
OVERHEAD = [
    ("google-workspace", "Google Workspace (HOH2)", 230.21, 1, "Enterprise email, drive, user licenses"),
    ("quickbooks", "Intuit QuickBooks Online", 28.73, 2, "General ledger and corporate accounting"),
    ("t-mobile", "T-Mobile (PCS SVC)", 300.00, 8, "Organization and fleet mobile lines"),
    ("hp-instant-ink", "HP Instant Ink", 15.00, 10, "Office printer ink replenishment"),
    ("usaa", "USAA Insurance", 266.59, 14, "General / commercial vehicle insurance"),
    ("cloudflare", "Cloudflare", 52.30, 14, "Web DNS, security, and hosting infrastructure"),
    ("loan-3335-draft", "Loan Acct Ending ...3335 Draft", 733.81, 15, "Monthly recurring loan auto-transfer"),
    ("domain-com", "Domain.com / Network Solutions", 30.00, 18, "Core domain and web hosting services"),
    ("resend", "Resend", 20.00, 18, "Transactional system email service"),
    ("emergent", "Emergent Platform Build & Maintenance", 750.00, 20, "Software development and maintenance"),
    ("elevenlabs", "ElevenLabs.io", 23.76, 25, "Voice AI and operational tools subscription"),
    ("dominion-energy", "Dominion Energy (DOMENERGYSC)", 223.36, 29, "Campus natural gas utility service"),
]
EXCLUDED = ["Santee Cooper", "The Mini Storage C", "Monday.com", "Walmart+ Membership", "Grand Strand Water & Sewer", "Netflix"]


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def due_on(y: int, m: int, day: int) -> str:
    return f"{y:04d}-{m:02d}-{min(day, calendar.monthrange(y, m)[1]):02d}"


def _next_month() -> str:
    t = date.fromisoformat(today_et())
    return f"{t.year + (t.month == 12):04d}-{t.month % 12 + 1:02d}"


def _bill_fields(o: dict, y: int, m: int) -> dict:
    return {"vendor_name": o["vendor"], "amount": o["amount"], "due_date": due_on(y, m, o["due_day"]), "memo": f"{LABEL} · {o['purpose']} · paid from ...1403",
            "category": "operating_overhead", "classification_label": LABEL, "autopay": False, "default_account_id": ACCOUNT_ID,
            "recurring": {"frequency": "monthly", "due_day": o["due_day"], "period": f"{y:04d}-{m:02d}"}}


async def sync_overhead(db, by: str) -> dict:
    ts, keys = _now(), [x[0] for x in OVERHEAD]
    for i, (key, vendor, amt, day, purpose) in enumerate(OVERHEAD):
        await db[REG].update_one({"key": key}, {"$set": {"vendor": vendor, "amount": amt, "due_day": day, "purpose": purpose, "category": "operating_overhead",
                                                         "classification_label": LABEL, "pay_from_account_id": ACCOUNT_ID, "autopay": False, "active": True, "order": i,
                                                         "updated_at": ts, "updated_by": by},
                                                "$setOnInsert": {"id": str(uuid.uuid4()), "key": key, "starts": START, "created_at": ts, "created_by": by}}, upsert=True)
    await db[REG].update_many({"key": {"$nin": keys}, "active": True}, {"$set": {"active": False, "removed_at": ts, "removed_by": by}})
    reg = {o["key"]: o async for o in db[REG].find({"active": True}, {"_id": 0})}
    async for b in db.bills.find({"category": "operating_overhead", "status": "pending", "archived": {"$ne": True}}, {"_id": 0, "id": 1, "overhead_key": 1, "recurring": 1}):
        if b["overhead_key"] in reg:
            y, m = (int(x) for x in b["recurring"]["period"].split("-"))
            await db.bills.update_one({"id": b["id"]}, {"$set": {**_bill_fields(reg[b["overhead_key"]], y, m), "updated_at": ts}})
        else:
            await db.bills.update_one({"id": b["id"]}, {"$set": {"archived": True, "status": "cancelled", "archived_at": ts, "archive_reason": "Not on the approved overhead schedule"}})
    await db.fin_settings.update_one({"key": "overhead_schedule"}, {"$set": {"key": "overhead_schedule", "version": VERSION, "excluded": EXCLUDED, "synced_at": ts, "synced_by": by,
                                                                             "monthly_total": round(sum(x[2] for x in OVERHEAD), 2)}}, upsert=True)
    return {"overhead_items": len(OVERHEAD), "excluded": EXCLUDED}


async def ensure_overhead_bills(db) -> int:
    items = await db[REG].find({"active": True}, {"_id": 0}).to_list(100)
    made = 0
    for y, m in _months(_next_month()):
        for o in items:
            bid = f"opx-{o['key']}-{y:04d}-{m:02d}"
            doc = {"id": bid, **_bill_fields(o, y, m), "overhead_key": o["key"], "overhead_id": o["id"], "document_id": None, "contact_id": None, "status": "pending",
                   "created_at": _now(), "created_by": "recurring-overhead", "updated_at": _now()}
            r = await db.bills.update_one({"id": bid}, {"$setOnInsert": doc}, upsert=True)
            made += 1 if r.upserted_id else 0
    return made


R_AUTO = "Auto-draft removed — not confirmed as physically paid"
R_CLEAN = "Bill is unpaid — payment taken off the bank"


async def restore_auto_drafts(db) -> int:
    """Put back every bill and bank row the Nov 8 'undo auto-draft' change touched — money stays exactly as it was."""
    from pymongo.errors import DuplicateKeyError  # noqa: PLC0415

    from finance_engine.cash_ledger import REG as CASH  # noqa: PLC0415
    if await db.fin_settings.find_one({"key": "auto_draft_restore_v1"}, {"_id": 1}):
        return 0
    ts, n = _now(), 0
    async for x in db[CASH].find({"archived": True, "archive_reason": {"$in": [R_AUTO, R_CLEAN, "Not physically paid"]}}, {"_id": 0}):
        try:
            await db[CASH].update_one({"id": x["id"]}, {"$set": {"archived": False, "key": x["key"].split("|removed|")[0]},
                                                        "$unset": {"archived_at": "", "archive_reason": ""}})
        except DuplicateKeyError:
            continue
        await db.bank_accounts.update_one({"id": x["account_id"]}, {"$inc": {"balance": x["amount"]}})
    async for x in db[CASH].find({"kind": "bill_payment_reversal", "by": "system", "memo": f"Reversed · {R_AUTO}", "archived": {"$ne": True}}, {"_id": 0}):
        await db[CASH].update_one({"id": x["id"]}, {"$set": {"archived": True, "archived_at": ts, "archive_reason": "Reversal undone — auto-draft payment restored",
                                                             "key": f"{x['key']}|undone|{x['id']}"}})
        await db.bank_accounts.update_one({"id": x["account_id"]}, {"$inc": {"balance": -x["amount"]}})
    await db.fin_bank_transactions.update_many({"removed": True, "removed_reason": {"$in": [R_AUTO, R_CLEAN]}},
                                               {"$set": {"removed": False}, "$unset": {"removed_reason": "", "removed_at": ""}})
    async for b in db.bills.find({"status": "pending", "unpaid_reason": R_AUTO, "unpaid_by": "system"}, {"_id": 0}):
        au = await db.sys_console_audit.find_one({"action": "bill_marked_unpaid", "target_id": b["id"], "actor": "system"}, {"_id": 0, "changes": 1}, sort=[("at", 1)])
        tx = await db.fin_bank_transactions.find_one({"bill_id": b["id"], "removed": {"$ne": True}}, {"_id": 0, "id": 1})
        await db.bills.update_one({"id": b["id"]}, {"$set": {"status": "paid", "paid_at": ((au or {}).get("changes") or {}).get("was_paid_at") or b["due_date"], "paid_by": "auto-draft",
                                                            "paid_from_account_id": ACCOUNT_ID, "reference": "Auto-draft", "auto_paid": True, "updated_at": ts,
                                                            "transaction_id": (tx or {}).get("id")},
                                                   "$unset": {"unpaid_at": "", "unpaid_by": "", "unpaid_reason": ""}})
        if b.get("document_id"):
            await db.documents.update_one({"id": b["document_id"]}, {"$set": {"invoice_status": "paid"}})
        n += 1
    await db.fin_settings.insert_one({"key": "auto_draft_restore_v1", "at": ts, "bills_restored": n})
    return n


async def match_bank(db) -> None:
    """A bill the unpaid change touched whose payment is on the bank again reads as paid (bank and bill always agree)."""
    from finance_engine.cash_ledger import REG as CASH  # noqa: PLC0415
    async for b in db.bills.find({"status": "pending", "unpaid_reason": {"$exists": True}}, {"_id": 0, "id": 1, "due_date": 1}):
        row = await db[CASH].find_one({"ref": b["id"], "kind": "bill_payment", "archived": {"$ne": True}}, {"_id": 0})
        if not row:
            continue
        await db.fin_bank_transactions.update_many({"bill_id": b["id"], "removed": True, "removed_reason": {"$in": [R_AUTO, R_CLEAN, "Not physically paid"]}},
                                                   {"$set": {"removed": False}, "$unset": {"removed_reason": "", "removed_at": ""}})
        tx = await db.fin_bank_transactions.find_one({"bill_id": b["id"], "removed": {"$ne": True}}, {"_id": 0, "id": 1})
        auto = row.get("by") == "auto-draft"
        await db.bills.update_one({"id": b["id"]}, {"$set": {"status": "paid", "paid_at": row.get("date") or b["due_date"], "paid_by": row.get("by"), "paid_from_account_id": row["account_id"],
                                                            "reference": "Auto-draft" if auto else "", "auto_paid": auto, "transaction_id": (tx or {}).get("id"), "updated_at": _now()},
                                                   "$unset": {"unpaid_at": "", "unpaid_by": "", "unpaid_reason": ""}})


async def remove_auto_drafts(db) -> None:
    """No auto-drafts going forward: nothing is paid by the system and no bill is labelled auto-draft. Past payments are untouched."""
    await db.bills.update_many({"category": {"$in": ["debt_service", "operating_overhead"]}, "autopay": True}, {"$set": {"autopay": False}})
    await db[REG].update_many({"autopay": True}, {"$set": {"autopay": False}})
    await db.fin_debts.update_many({"autopay": True}, {"$set": {"autopay": False}})
    for tail in (" · auto-pay on", " · manual pay", " · auto-draft from ...1403"):
        async for b in db.bills.find({"memo": {"$regex": tail.replace(".", "\\.") + "$"}}, {"_id": 0, "id": 1, "memo": 1}):
            await db.bills.update_one({"id": b["id"]}, {"$set": {"memo": b["memo"][: -len(tail)]}})


async def backfill_bill_txns(db) -> None:
    """Bill payments all shared one Transactions row (external id None, overwritten each time): give every paid bill its own row."""
    if await db.fin_settings.find_one({"key": "bill_txn_backfill_v1"}, {"_id": 1}):
        return
    from finance import _upsert_transaction  # noqa: PLC0415
    n = 0
    await db.fin_bank_transactions.update_many({"external_id": None, "source": "bill_pay"}, [{"$set": {"external_id": {"$concat": ["bill:", "$bill_id"]}}}])
    async for b in db.bills.find({"status": "paid", "paid_from_account_id": {"$nin": [None, ""]}, "reimbursement": None}, {"_id": 0}):
        if await db.fin_bank_transactions.find_one({"external_id": f"bill:{b['id']}"}, {"_id": 1}):
            continue
        acct = await db.bank_accounts.find_one({"id": b["paid_from_account_id"]}, {"_id": 0, "id": 1, "nickname": 1}) or {"id": b["paid_from_account_id"], "nickname": ""}
        tx = await _upsert_transaction(db, {"external_id": f"bill:{b['id']}", "source": "bill_pay", "amount": b["amount"], "direction": "out", "date": b.get("paid_at") or b["due_date"],
                                            "name": f"Bill · {b['vendor_name']}", "category": b.get("category") or "other_expense", "account": acct["nickname"], "bank_account_id": acct["id"],
                                            "bill_id": b["id"], "pending": False, "removed": False, "raw": None})
        await db.bills.update_one({"id": b["id"]}, {"$set": {"transaction_id": tx["id"]}})
        n += 1
    await db.fin_settings.insert_one({"key": "bill_txn_backfill_v1", "at": _now(), "created": n})


async def refresh(db) -> None:
    if await db[REG].find_one({"active": True}, {"_id": 1}):
        await ensure_overhead_bills(db)
    await remove_auto_drafts(db)
    await restore_auto_drafts(db)
    await match_bank(db)
    await backfill_bill_txns(db)


class ReimburseIn(BaseModel):
    bill_id: str | None = None
    amount: float | None = Field(default=None, gt=0)
    date: str | None = None
    payee: str | None = None
    note: str | None = ""


def build(db, get_user) -> APIRouter:
    r = APIRouter(prefix="/fin/recurring", tags=["finance-recurring"])

    @r.get("/calendar")
    async def outflow_calendar(month: str = "2026-11", user=Depends(get_user)):
        await refresh(db)
        bills = await db.bills.find({"category": {"$in": ["debt_service", "operating_overhead"]}, "recurring.period": month, "archived": {"$ne": True}},
                                    {"_id": 0, "id": 1, "vendor_name": 1, "amount": 1, "due_date": 1, "category": 1, "exhibit": 1, "exhibit_label": 1, "status": 1,
                                     "autopay": 1, "paid_from_account_id": 1, "reimbursement": 1}).sort([("due_date", 1), ("category", 1), ("vendor_name", 1)]).to_list(200)
        days, run = {}, 0.0
        for b in bills:
            days.setdefault(b["due_date"], []).append(b)
        out = []
        for d, items in days.items():
            tot = round(sum(x["amount"] for x in items), 2)
            run = round(run + tot, 2)
            out.append({"date": d, "items": items, "total": tot, "cumulative": run})
        tot = lambda cat, ex=None: round(sum(b["amount"] for b in bills if b["category"] == cat and (ex is None or b.get("exhibit") == ex)), 2)  # noqa: E731
        acct = await db.bank_accounts.find_one({"id": ACCOUNT_ID}, {"_id": 0, "balance": 1})
        return {"month": month, "account_id": ACCOUNT_ID, "days": out, "totals": {"debt_service": tot("debt_service"), "exhibit_a": tot("debt_service", "A"), "exhibit_b": tot("debt_service", "B"),
                                                         "operating_overhead": tot("operating_overhead"), "all": round(run, 2)},
                "account_balance": (acct or {}).get("balance"), "excluded": EXCLUDED}

    @r.post("/reimburse")
    async def reimburse(body: ReimburseIn, user=Depends(get_user)):
        """A legacy draft hit Citizens: record it there, then move the exact amount ...1403 → Citizens."""
        from finance import settle_bill  # noqa: PLC0415
        from finance_engine.cash_ledger import et_day, post, reverse, transfer  # noqa: PLC0415
        by, day = user.get("email"), body.date or et_day()
        cz = await db.bank_accounts.find_one({"retained_for": {"$exists": True}}, {"_id": 0})
        if not cz:
            raise HTTPException(status_code=409, detail="No legacy Citizens account is set up for reconciliation")
        ref = body.bill_id or str(uuid.uuid4())
        if body.bill_id:
            b = await db.bills.find_one({"id": body.bill_id}, {"_id": 0})
            if not b or b.get("category") not in ("debt_service", "operating_overhead"):
                raise HTTPException(status_code=404, detail="Recurring bill not found")
            if b.get("reimbursement"):
                raise HTTPException(status_code=409, detail="This bill is already recorded as an operating reimbursement")
            amount = b["amount"]
            if b.get("status") == "paid":
                if b.get("paid_from_account_id") == ACCOUNT_ID:  # it was auto-drafted from ...1403 — undo that first so ...1403 is charged once
                    await reverse(db, "bill_payment", b["id"], by, "draft actually hit Citizens")
                await post(db, cz["id"], -amount, "legacy_draft", b["id"], f"Legacy draft hit {cz['nickname']} · {b['vendor_name']}", by, day, auto=False)
                await db.bills.update_one({"id": b["id"]}, {"$set": {"paid_from_account_id": cz["id"], "paid_at": day}})
                if b.get("transaction_id"):
                    await db.fin_bank_transactions.update_one({"id": b["transaction_id"]}, {"$set": {"bank_account_id": cz["id"], "account": cz["nickname"], "date": day}})
            else:
                await settle_bill(db, b, cz, by, day, "Legacy draft · Citizens")
            payee = b["vendor_name"]
        else:
            if not body.amount or not (body.payee or "").strip():
                raise HTTPException(status_code=422, detail="Enter the amount and who the draft paid")
            amount, payee = round(body.amount, 2), body.payee.strip()
            await post(db, cz["id"], -amount, "legacy_draft", ref, f"Legacy draft hit {cz['nickname']} · {payee}", by, day, auto=False)
        rows = await transfer(db, ACCOUNT_ID, cz["id"], amount, "operating_reimbursement", ref,
                              f"Operating reimbursement · {payee} draft on {cz['nickname']} covered by TEA-First Reliance ...1403", by)
        info = {"amount": amount, "payee": payee, "date": day, "by": by, "at": _now(), "note": (body.note or "").strip(), "from": ACCOUNT_ID, "to": cz["id"]}
        if body.bill_id:
            await db.bills.update_one({"id": body.bill_id}, {"$set": {"reimbursement": info}})
        await db.sys_console_audit.insert_one({"id": str(uuid.uuid4()), "action": "operating_reimbursement", "actor": by, "at": info["at"], "target_kind": "finance",
                                               "target_id": ref, "target_label": payee, "changes": info})
        return {**info, "rows": rows}

    return r
