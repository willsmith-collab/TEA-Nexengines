import uuid
from datetime import datetime, timezone

ENGINE = "Finance Engine"
BUCKETS = ("checking", "savings", "loan", "escrow", "program_fee", "payout")
TYPES = {"deposit", "withdrawal", "transfer", "fee", "payment", "disbursement", "adjustment", "correction"}
DIRECTIONS = {"debit", "credit"}

C = {name: f"fin_{name}" for name in ("transactions",)}
LEGACY_RENAMES = {
    "finance_transactions": "fin_bank_transactions",
    "finance_expenses": "fin_expenses",
    "finance_reserve_movements": "fin_reserve_movements",
    "finance_distributions": "fin_distributions",
}


def now() -> str:
    return datetime.now(timezone.utc).isoformat()


def new_id() -> str:
    return str(uuid.uuid4())


def actor(user: dict) -> dict:
    return {"id": user.get("id"), "name": user.get("name") or user.get("email"), "email": user.get("email")}


def signed(row: dict) -> float:
    return row["amount"] if row["direction"] == "credit" else -row["amount"]


async def fold_balances(db, resident_ids=None) -> dict:
    """{resident_id: {bucket: balance}} derived from fin_transactions only."""
    match = {"resident_id": {"$in": list(resident_ids)}} if resident_ids is not None else {}
    pipeline = [
        {"$match": match},
        {"$group": {"_id": {"r": "$resident_id", "b": "$bucket"}, "total": {"$sum": {
            "$cond": [{"$eq": ["$direction", "credit"]}, "$amount", {"$multiply": ["$amount", -1]}]}}}},
    ]
    out: dict = {}
    async for g in db[C["transactions"]].aggregate(pipeline):
        out.setdefault(g["_id"]["r"], {b: 0.0 for b in BUCKETS})[g["_id"]["b"]] = round(g["total"], 2)
    return out


def empty_balances() -> dict:
    return {b: 0.0 for b in BUCKETS}


async def ensure_indexes(db) -> None:
    t = db[C["transactions"]]
    await t.create_index("id", unique=True)
    await t.create_index([("resident_id", 1), ("created_at", -1)])
    await t.create_index([("resident_id", 1), ("bucket", 1)])
    await t.create_index("created_at")
