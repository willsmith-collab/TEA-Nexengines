"""
NEX Credits Module — self-contained.

Drop this file into any NEX client engine's backend.
Then in server.py:
    from credits import credits_router, ensure_indexes, require_ai_credits
    app.include_router(credits_router)
    @app.on_event("startup")
    async def _s(): await ensure_indexes(db)

Assumes: motor async Mongo `db` handle importable via `.database import db`
(edit the import below if your engine uses a different pattern).
"""
from __future__ import annotations
import os, uuid, math
from datetime import datetime, timezone, date, timedelta
from typing import Optional, List, Literal
from fastapi import APIRouter, HTTPException, Depends, Request, Header
from pydantic import BaseModel, Field, ConfigDict

# --- EDIT THIS IMPORT to your engine's Mongo handle ---
try:
    from database import db  # your engine's Mongo motor handle
except Exception:
    from motor.motor_asyncio import AsyncIOMotorClient
    _client = AsyncIOMotorClient(os.environ["MONGO_URL"])
    db = _client[os.environ["DB_NAME"]]

CREDIT_MULTIPLIER = int(os.environ.get("CREDIT_MULTIPLIER", "3"))
SERVICE_RATIO = int(os.environ.get("SERVICE_RATIO", "2"))
AI_RATIO = int(os.environ.get("AI_RATIO", "1"))
DEFAULT_HOURLY_RATE = float(os.environ.get("DEFAULT_HOURLY_RATE", "150"))

# ============ MODELS ============
class Client(BaseModel):
    model_config = ConfigDict(extra="ignore")
    id: str = Field(default_factory=lambda: str(uuid.uuid4()))
    business_name: str
    email: str
    stripe_customer_id: Optional[str] = None
    stripe_subscription_id: Optional[str] = None
    subscription_amount: int  # dollars per month
    hourly_rate: float = DEFAULT_HOURLY_RATE
    status: Literal["active", "past_due", "canceled"] = "active"
    created_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))

class Balance(BaseModel):
    model_config = ConfigDict(extra="ignore")
    client_id: str
    service_pool: float = 0
    ai_pool: float = 0
    service_pool_monthly: float = 0
    service_daily_rate: float = 0
    billing_period_start: str  # ISO date
    billing_period_end: str
    last_daily_draw: Optional[str] = None
    updated_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))

class Transaction(BaseModel):
    model_config = ConfigDict(extra="ignore")
    id: str = Field(default_factory=lambda: str(uuid.uuid4()))
    client_id: str
    timestamp: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    type: Literal["service_draw", "ai_usage", "manual_adjust", "refill", "topup"]
    pool: Literal["service", "ai", "both"]
    amount: float  # negative = deducted, positive = added
    reason: str = ""
    metadata: dict = Field(default_factory=dict)

class AdjustIn(BaseModel):
    client_id: str
    mode: Literal["hours", "credits"]
    hours: Optional[float] = None
    credits: Optional[float] = None
    reason: str

# ============ HELPERS ============
def _iso_date(d: date) -> str: return d.isoformat()
def _days_in_month(d: date) -> int:
    nxt = (d.replace(day=28) + timedelta(days=4)).replace(day=1)
    return (nxt - d.replace(day=1)).days

def _period_bounds(start: date):
    end = (start.replace(day=28) + timedelta(days=4)).replace(day=1) - timedelta(days=1)
    return _iso_date(start), _iso_date(end)

def _monthly_credits(sub_amount: int):
    return sub_amount * SERVICE_RATIO, sub_amount * AI_RATIO  # (service, ai)

async def _log(tx: Transaction):
    doc = tx.model_dump()
    doc["timestamp"] = doc["timestamp"].isoformat()
    await db.credit_transactions.insert_one(doc)

async def _get_client(client_id: str) -> dict:
    c = await db.clients.find_one({"id": client_id}, {"_id": 0})
    if not c: raise HTTPException(404, "Client not found")
    return c

async def _get_balance(client_id: str) -> dict:
    b = await db.credit_balances.find_one({"client_id": client_id}, {"_id": 0})
    if not b: raise HTTPException(404, "Balance not found")
    return b

# ============ CORE SERVICE ============
async def initialize_client_balance(client_id: str, sub_amount: int, period_start: date):
    svc, ai = _monthly_credits(sub_amount)
    daily = svc / _days_in_month(period_start)
    start, end = _period_bounds(period_start)
    bal = Balance(
        client_id=client_id, service_pool=svc, ai_pool=ai,
        service_pool_monthly=svc, service_daily_rate=daily,
        billing_period_start=start, billing_period_end=end,
    ).model_dump()
    bal["updated_at"] = bal["updated_at"].isoformat()
    await db.credit_balances.replace_one({"client_id": client_id}, bal, upsert=True)
    await _log(Transaction(client_id=client_id, type="refill", pool="both",
                           amount=svc + ai, reason=f"Initial: ${sub_amount}/mo",
                           metadata={"service": svc, "ai": ai}))

async def daily_service_draw(client_id: str, today: Optional[date] = None):
    """Call once per client per day. Idempotent — safe to re-run same day."""
    today = today or datetime.now(timezone.utc).date()
    bal = await _get_balance(client_id)
    if bal.get("last_daily_draw") == _iso_date(today): return  # already drawn today
    if bal["service_pool"] <= 0: return
    rate = min(bal["service_daily_rate"], bal["service_pool"])
    await db.credit_balances.update_one(
        {"client_id": client_id},
        {"$inc": {"service_pool": -rate}, "$set": {"last_daily_draw": _iso_date(today),
         "updated_at": datetime.now(timezone.utc).isoformat()}},
    )
    await _log(Transaction(client_id=client_id, type="service_draw", pool="service",
                           amount=-rate, reason=f"Daily service draw {today.isoformat()}"))

async def deduct_ai_credits(client_id: str, raw_provider_cost: float, feature: str = "ai_feature"):
    """Called from AI feature routes. Raw cost × 3 deducted from AI pool. Raises 402 if insufficient."""
    bal = await _get_balance(client_id)
    cost = raw_provider_cost * CREDIT_MULTIPLIER
    if bal["ai_pool"] < cost:
        raise HTTPException(402, f"AI pool depleted. Need {cost}, have {bal['ai_pool']}")
    await db.credit_balances.update_one(
        {"client_id": client_id, "ai_pool": {"$gte": cost}},
        {"$inc": {"ai_pool": -cost}, "$set": {"updated_at": datetime.now(timezone.utc).isoformat()}},
    )
    await _log(Transaction(client_id=client_id, type="ai_usage", pool="ai",
                           amount=-cost, reason=f"AI: {feature}",
                           metadata={"raw": raw_provider_cost, "multiplier": CREDIT_MULTIPLIER}))
    return {"deducted": cost, "raw": raw_provider_cost}

async def manual_adjust(payload: AdjustIn):
    """Deduct credits for extra training/support. AI pool first, overflow to service."""
    client = await _get_client(payload.client_id)
    bal = await _get_balance(payload.client_id)
    if payload.mode == "hours":
        if not payload.hours: raise HTTPException(400, "hours required")
        credits = payload.hours * client["hourly_rate"] * SERVICE_RATIO
        meta = {"hours": payload.hours, "rate": client["hourly_rate"]}
    else:
        if not payload.credits: raise HTTPException(400, "credits required")
        credits = float(payload.credits)
        meta = {}
    from_ai = min(bal["ai_pool"], credits)
    from_svc = credits - from_ai
    await db.credit_balances.update_one(
        {"client_id": payload.client_id},
        {"$inc": {"ai_pool": -from_ai, "service_pool": -from_svc},
         "$set": {"updated_at": datetime.now(timezone.utc).isoformat()}},
    )
    await _log(Transaction(client_id=payload.client_id, type="manual_adjust", pool="both",
                           amount=-credits, reason=payload.reason,
                           metadata={**meta, "from_ai": from_ai, "from_service": from_svc}))
    return {"deducted": credits, "from_ai": from_ai, "from_service": from_svc}

async def refill_on_subscription_renewal(stripe_customer_id: str):
    """Called from Stripe webhook on invoice.payment_succeeded."""
    client = await db.clients.find_one({"stripe_customer_id": stripe_customer_id}, {"_id": 0})
    if not client: return
    today = datetime.now(timezone.utc).date()
    svc, ai_add = _monthly_credits(client["subscription_amount"])
    daily = svc / _days_in_month(today)
    start, end = _period_bounds(today.replace(day=1))
    await db.credit_balances.update_one(
        {"client_id": client["id"]},
        {"$set": {"service_pool": svc, "service_pool_monthly": svc, "service_daily_rate": daily,
                  "billing_period_start": start, "billing_period_end": end,
                  "last_daily_draw": None,
                  "updated_at": datetime.now(timezone.utc).isoformat()},
         "$inc": {"ai_pool": ai_add}},  # AI pool ROLLS OVER via $inc
        upsert=True,
    )
    await _log(Transaction(client_id=client["id"], type="refill", pool="both",
                           amount=svc + ai_add, reason=f"Monthly renewal ${client['subscription_amount']}",
                           metadata={"service_reset": svc, "ai_added": ai_add}))

# ============ MIDDLEWARE ============
def require_ai_credits(estimated_cost: float):
    """
    Wrap AI routes:
      @api.post("/ai/x", dependencies=[Depends(require_ai_credits(5))])
    Client ID must be resolvable from the request (edit `_client_from_req` for your auth scheme).
    """
    async def _dep(request: Request):
        client_id = request.headers.get("X-Client-Id") or getattr(request.state, "client_id", None)
        if not client_id: raise HTTPException(401, "Client context required")
        bal = await _get_balance(client_id)
        needed = estimated_cost * CREDIT_MULTIPLIER
        if bal["ai_pool"] < needed:
            raise HTTPException(402, {"error": "insufficient_ai_credits", "have": bal["ai_pool"], "need": needed})
        request.state.client_id = client_id
        request.state.estimated_ai_cost = estimated_cost
        return client_id
    return _dep

# ============ ROUTES ============
credits_router = APIRouter(prefix="/api/credits", tags=["credits"])

@credits_router.get("/balance/{client_id}")
async def get_balance(client_id: str):
    b = await _get_balance(client_id)
    b["_computed"] = {"total": b["service_pool"] + b["ai_pool"], "credit_multiplier": CREDIT_MULTIPLIER}
    return b

@credits_router.get("/ledger/{client_id}")
async def get_ledger(client_id: str, limit: int = 100):
    docs = await db.credit_transactions.find({"client_id": client_id}, {"_id": 0})\
        .sort("timestamp", -1).limit(limit).to_list(limit)
    return {"count": len(docs), "items": docs}

@credits_router.post("/adjust")
async def post_adjust(payload: AdjustIn):
    # NOTE: wire your admin auth guard here (Depends(require_admin))
    return await manual_adjust(payload)

@credits_router.post("/clients")
async def create_client(client: Client):
    doc = client.model_dump()
    doc["created_at"] = doc["created_at"].isoformat()
    await db.clients.insert_one(doc)
    await initialize_client_balance(client.id, client.subscription_amount,
                                     datetime.now(timezone.utc).date().replace(day=1))
    return client

@credits_router.get("/clients")
async def list_clients():
    docs = await db.clients.find({}, {"_id": 0}).to_list(500)
    return {"count": len(docs), "items": docs}

@credits_router.post("/webhook/stripe")
async def stripe_webhook(request: Request):
    # NOTE: verify signature in production (see NEX server.py pattern)
    payload = await request.json()
    if payload.get("type") == "invoice.payment_succeeded":
        customer_id = payload["data"]["object"].get("customer")
        if customer_id: await refill_on_subscription_renewal(customer_id)
    return {"ok": True}

# ============ INDEXES ============
async def ensure_indexes(db_handle=None):
    d = db_handle or db
    await d.clients.create_index("id", unique=True)
    await d.clients.create_index("stripe_customer_id")
    await d.credit_balances.create_index("client_id", unique=True)
    await d.credit_transactions.create_index([("client_id", 1), ("timestamp", -1)])
