# NEX Credits Module

Reusable per-engine credit metering system for client engines built by NEX.

## The Model
Client pays `$X/mo` subscription → receives `3X` credits monthly:
- **Service pool** (`2X`) — auto-drawn daily, does NOT roll over
- **AI pool** (`X`) — deducted on AI feature use at 3× raw provider cost, DOES roll over
- **Manual adjust** — owner can deduct extra credits for out-of-scope training/support

When AI pool hits 0 → AI features return HTTP 402 (Payment Required).

## Files
```
credits_module/
├── backend/
│   ├── credits.py       # Core service + models + routes (all-in-one module)
│   └── cron.py          # Daily service draw job (APScheduler)
├── frontend/
│   ├── ClientBalance.jsx    # Client dashboard widget (dual gauges + refill date)
│   ├── LedgerTable.jsx      # Transaction history
│   └── OwnerAdjust.jsx      # Owner-only manual adjust panel
└── README.md
```

## Wiring Steps (per new client engine)
1. **Copy `backend/credits.py`** into your engine's backend directory
2. **In your `server.py`**, after app init:
   ```python
   from credits import credits_router, ensure_indexes
   app.include_router(credits_router)
   @app.on_event("startup")
   async def _setup(): await ensure_indexes(db)
   ```
3. **Wrap AI feature routes** with the middleware:
   ```python
   from credits import require_ai_credits
   @api.post("/ai/summarize", dependencies=[Depends(require_ai_credits(estimated_cost=5))])
   async def summarize(...): ...
   ```
4. **Start the daily cron** (in `cron.py`) via supervisor or a scheduler
5. **Copy the 3 React components** into your engine's frontend and wire routes

## Env Vars
```
STRIPE_WEBHOOK_SECRET=...    # for subscription refill webhook
DEFAULT_HOURLY_RATE=150      # $/hr for hours-based manual adjust
CREDIT_MULTIPLIER=3          # markup on raw provider cost
SERVICE_RATIO=2              # 2 credits/$ auto-drawn
AI_RATIO=1                   # 1 credit/$ for AI usage
```

## Data Model (Mongo collections)
- `clients` — { id, business_name, stripe_customer_id, subscription_amount, hourly_rate, status }
- `credit_balances` — { client_id, service_pool, ai_pool, service_daily_rate, billing_period_start/end, last_daily_draw }
- `credit_transactions` — { id, client_id, timestamp, type, pool, amount, reason, metadata }

## Testing Scenarios
- New client at $499/mo → gets service_pool=998, ai_pool=499, service_daily_rate=33.27
- 30 days pass with no AI use → service_pool=0, ai_pool=499 (rolled over)
- AI call at raw cost=5 → deducts 15 from ai_pool
- Manual adjust: 2hr × $150 × 2 = 600 credits deducted from AI first, overflow to service
- AI pool 0 → next AI call returns 402
- Stripe `invoice.payment_succeeded` webhook → service_pool refilled to full, ai_pool += X
