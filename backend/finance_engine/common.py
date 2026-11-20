import uuid
from datetime import date, datetime, timedelta, timezone

from fastapi import HTTPException

# POLICY: no PDF or image bytes are stored in any fin_ collection.
# All document uploads store a file_url string only, pointing to object storage.
# Any module that attempts to store pdf_b64, pdf_bytes, image_data, or content as
# binary in a fin_ collection must be rejected at review.

ENGINE = "Finance Engine"

TYPES = {
    "deposit": "Income received",
    "withdrawal": "Money out to resident",
    "transfer": "Between buckets for the same resident",
    "fee": "Program, roadmap, homework fees",
    "payment": "Rent, escrow, landlord payment",
    "disbursement": "Case session payout, agency distribution",
    "adjustment": "Staff correction with reason",
    "correction": "Correction / reversal",
    "loan_taken": "Line of credit extended to resident",
    "loan_repaid": "Line of credit repayment",
    "savings_deposit": "Into custody savings",
    "savings_withdrawal": "Out of custody savings",
    "penalty": "NCN restitution, portal breach charge, forfeiture",
    "paycheck_split": "Gross paycheck intake, splits into bucket rows",
    "outside_income": "Self-reported outside income",
    "ministry_work": "Ministry Work (rent & PACT covered by ministry)",
    "recoupment": "Agency or foundation recoupment",
    "archive_sweep": "Resident archived: balance moved to Archived Funds",
    "archive_return": "Resident unarchived: balance returned from Archived Funds",
    "assessment": "Weekly Rent / PACT Fee charge (non-cash)",
    "assessment_roll": "Unpaid weekly charge moved to / repaid off the Line of Credit (non-cash)",
    "archive_redirect": "Archived Funds redirected to program fees or administrative cost",
}
BUCKETS = ("checking", "savings", "loan", "escrow", "program_fee", "payout", "penalty", "payroll", "overhead", "life_llc")
TRACKING_BUCKETS = ("program_fee", "payroll", "overhead")
DIRECTIONS = {"debit", "credit"}
REASON_REQUIRED = {"adjustment", "correction"}

C = {name: f"fin_{name}" for name in ("transactions", "paychecks", "savings_requests", "penalties", "invoices", "invoice_lines", "vendors",
                                          "session_payouts", "rent_roll", "program_fees", "staff_expenses",
                                          "director_credits", "fund_requests", "payroll", "clearinghouse",
                                          "agency_distributions", "bank_ledger")}
RESIDENTS = "re_residents"
LEGACY_RENAMES = {
    "finance_transactions": "fin_bank_transactions",
    "finance_expenses": "fin_expenses",
    "finance_reserve_movements": "fin_reserve_movements",
    "finance_distributions": "fin_distributions",
}
DROPPED = ("plaid_items",)


def now() -> str:
    return datetime.now(timezone.utc).isoformat()


def new_id() -> str:
    return str(uuid.uuid4())


def actor(user: dict) -> dict:
    out = {"id": user.get("id"), "name": user.get("name") or user.get("email"), "email": user.get("email")}
    return {**out, "kind": user["kind"], "on_behalf_of": user["on_behalf_of"]} if user.get("on_behalf_of") else out


def pay_friday(period_end: str, self_reported: bool) -> str:
    """The ONLY Friday-snapping rule. Self-reported: first Friday on/after period_end.
    Otherwise: first Friday on/after period_end + 3 business days."""
    d = date.fromisoformat(period_end[:10])
    if not self_reported:
        added = 0
        while added < 3:
            d += timedelta(days=1)
            if d.weekday() < 5:
                added += 1
    return (d + timedelta(days=(4 - d.weekday()) % 7)).isoformat()


def require_super(user: dict, what: str) -> None:
    if user.get("role") != "super_admin" and not user.get("card_grant"):  # the Access Matrix grant on this route's card wins
        raise HTTPException(status_code=403, detail=f"Only a super admin can {what}")


def empty_balances() -> dict:
    return {b: 0.0 for b in BUCKETS}


async def derive_balances(resident_id: str, db) -> dict:
    """The ONLY balance computation: fold fin_transactions (credits − debits) per bucket in created_at order.
    Voided rows still count — their reversing correction/adjustment row offsets them."""
    out = empty_balances()
    async for row in db[C["transactions"]].find({"resident_id": resident_id, "excluded_from_balance": {"$ne": True}}, {"_id": 0, "bucket": 1, "amount": 1,
                                                                               "direction": 1}).sort("created_at", 1):
        out[row["bucket"]] = out.get(row["bucket"], 0.0) + (row["amount"] if row["direction"] == "credit"
                                                             else -row["amount"])
    return {b: round(v, 2) for b, v in out.items()}


async def resident_or_404(db, rid: str) -> dict:
    res = await db[RESIDENTS].find_one({"id": rid}, {"_id": 0, "id": 1, "first_name": 1, "last_name": 1, "status": 1})
    if not res:
        raise HTTPException(status_code=404, detail="Resident not found")
    return res


async def get_or_404(db, coll: str, doc_id: str, label: str) -> dict:
    doc = await db[C[coll]].find_one({"id": doc_id}, {"_id": 0})
    if not doc:
        raise HTTPException(status_code=404, detail=f"{label} not found")
    return doc


async def post_row(db, user: dict, *, resident_id: str, type: str, bucket: str, amount: float,  # noqa: A002
                   direction: str, description: str = "", reference_id=None, reference_type=None,
                   reason=None, original_txn_id=None, void_of=None, **extra) -> dict:
    """The single insert path for fin_transactions; balance_after comes from derive_balances."""
    prior = (await derive_balances(resident_id, db))[bucket]
    amount = round(amount, 2)
    doc = {"id": new_id(), "resident_id": resident_id, "type": type, "bucket": bucket, "amount": amount,
           "direction": direction, "description": description, "reference_id": reference_id,
           "reference_type": reference_type, "reason": reason, "original_txn_id": original_txn_id,
           "void_of": void_of, "voided": False, "created_by": actor(user), "created_at": now(),
           "engine_recommendation": ENGINE, **extra}
    doc["balance_after"] = round(prior + (amount if direction == "credit" else -amount), 2)
    await db[C["transactions"]].insert_one(dict(doc))
    return doc


async def reverse_row(db, user: dict, txn: dict, reason: str, description: str) -> dict:
    """Post the opposite-direction correction for `txn` and label the original voided."""
    row = await post_row(db, user, resident_id=txn["resident_id"], type="correction", bucket=txn["bucket"],
                         amount=txn["amount"], direction="credit" if txn["direction"] == "debit" else "debit",
                         description=description, reference_id=txn.get("reference_id"),
                         reference_type=txn.get("reference_type"), reason=reason, original_txn_id=txn["id"],
                         void_of=txn["id"], **({"staff_id": txn["staff_id"]} if txn.get("staff_id") else {}))
    await db[C["transactions"]].update_one({"id": txn["id"]}, {"$set": {"voided": True, "voided_by_txn": row["id"]}})
    return row


def history_entry(user, from_status, to_status, note: str = "") -> dict:
    who = {"id": None, "name": "system", "email": None} if user is None else actor(user)
    return {"at": now(), "actor": who, "from_status": from_status, "to_status": to_status, "note": note}


def require_note(note: str, what: str) -> str:
    note = (note or "").strip()
    if not note:
        raise HTTPException(status_code=422, detail=f"A note is required to {what}")
    return note


async def ensure_indexes(db) -> None:
    t = db[C["transactions"]]
    await t.create_index("id", unique=True)
    await t.create_index([("resident_id", 1), ("created_at", -1)])
    await t.create_index([("resident_id", 1), ("bucket", 1), ("created_at", -1)])
    await t.create_index([("type", 1), ("created_at", -1)])
    await t.create_index([("reference_type", 1), ("reference_id", 1)])
    await t.create_index("created_at")
    if "resident_id_1_bucket_1" in await t.index_information():
        await t.drop_index("resident_id_1_bucket_1")
    await db[C["invoices"]].create_index([("vendor_id", 1), ("pay_date", 1)])
    await db[C["invoice_lines"]].create_index([("invoice_id", 1), ("created_at", 1)])
    for name in ("rent_roll", "program_fees"):
        await db[C[name]].create_index([("resident_id", 1), ("period_start", 1), ("period_end", 1)])
    await db[C["session_payouts"]].create_index([("staff_id", 1), ("session_date", -1)])
    for name in ("paychecks", "savings_requests", "penalties", "invoices", "vendors", "session_payouts", "rent_roll",
                 "program_fees", "staff_expenses", "director_credits", "fund_requests", "payroll", "clearinghouse",
                 "agency_distributions", "bank_ledger"):
        await db[C[name]].create_index("id", unique=True)
        await db[C[name]].create_index([("resident_id", 1), ("created_at", -1)])
        await db[C[name]].create_index("status")
    await db[C["paychecks"]].create_index("client_token", unique=True, partialFilterExpression={"client_token": {"$type": "string"}})
