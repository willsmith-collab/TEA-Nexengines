import uuid
from datetime import datetime, timezone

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
    "correction": "Super admin override with reason and original_txn_id reference",
    "loan_taken": "Loan issued to resident",
    "loan_repaid": "Loan repayment",
    "savings_deposit": "Into custody savings",
    "savings_withdrawal": "Out of custody savings",
    "penalty": "Demerit restitution, portal breach charge, forfeiture",
    "paycheck_split": "Gross paycheck intake, splits into bucket rows",
    "outside_income": "Self-reported outside income",
    "recoupment": "Agency or foundation recoupment",
}
BUCKETS = ("checking", "savings", "loan", "escrow", "program_fee", "payout", "penalty", "payroll", "overhead")
DIRECTIONS = {"debit", "credit"}
REASON_REQUIRED = {"adjustment", "correction"}

C = {name: f"fin_{name}" for name in ("transactions",)}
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
    return {"id": user.get("id"), "name": user.get("name") or user.get("email"), "email": user.get("email")}


def empty_balances() -> dict:
    return {b: 0.0 for b in BUCKETS}


async def derive_balances(resident_id: str, db) -> dict:
    """The ONLY balance computation: fold fin_transactions (credits − debits) per bucket in created_at order.
    Voided rows still count — their reversing correction/adjustment row offsets them."""
    out = empty_balances()
    async for row in db[C["transactions"]].find({"resident_id": resident_id}, {"_id": 0, "bucket": 1, "amount": 1,
                                                                               "direction": 1}).sort("created_at", 1):
        out[row["bucket"]] = out.get(row["bucket"], 0.0) + (row["amount"] if row["direction"] == "credit"
                                                             else -row["amount"])
    return {b: round(v, 2) for b, v in out.items()}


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
