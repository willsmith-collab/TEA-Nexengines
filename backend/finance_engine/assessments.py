"""Weekly fixed assessments: every Monday 12:01 AM (Eastern) post $125 Case Management and $175 Rent charges on each active
resident's ledger. Last week's unpaid charges roll onto the Line of Credit first; paychecks that later pay those weeks settle
the rolled amount back off the Line of Credit. Charges are non-cash, so the Finance Report's money flow ignores them."""
import asyncio
import hmac
import logging
import os
from datetime import date, timedelta
from typing import Optional

from fastapi import APIRouter, Depends, Header, HTTPException, Request
from pydantic import BaseModel

from .common import C, derive_balances, now, post_row, require_super
from .dues import CM, DEFER, RENT, _residents, friday, weeks_for

log = logging.getLogger("assessments")
COLL = "fin_assessments"
SYSTEM = {"id": "system", "name": "Weekly assessment", "email": None}
KINDS = (("cm", "program_fee", CM, "Case Management"), ("rent", "escrow", RENT, "Rent"))
NONCASH = ("assessment", "assessment_roll")


def monday(d: date) -> date:
    return d - timedelta(days=d.weekday())


async def _arrears_left(db, rid: str, kind: str) -> float:
    """Rolled-but-not-yet-repaid arrears of one kind on the Line of Credit."""
    s = 0.0
    async for t in db[C["transactions"]].find({"resident_id": rid, "bucket": "loan", "type": "assessment_roll", "arrears_kind": kind, "voided": {"$ne": True}},
                                              {"_id": 0, "amount": 1, "direction": 1}):
        s += t["amount"] if t["direction"] == "debit" else -t["amount"]
    return round(s, 2)


async def settle(db, user: dict, rid: str) -> int:
    """After a paycheck pays Rent / Case Management: anything above zero in those buckets repays the rolled arrears."""
    if not await db[COLL].find_one({"resident_id": rid}):
        return 0
    bal, n = await derive_balances(rid, db), 0
    for kind, bucket, _, label in KINDS:
        x = round(min(bal[bucket], await _arrears_left(db, rid, kind)), 2)
        if x > 0.004:
            for b, d in ((bucket, "debit"), ("loan", "credit")):
                await post_row(db, user, resident_id=rid, type="assessment_roll", bucket=b, amount=x, direction=d, arrears_kind=kind,
                               description=f"Accrued weekly arrears repaid · {label} paid off the Line of Credit", reference_type="weekly_assessment")
            n += 1
    return n


async def _opening(db, rid: str, wk: date, charged: dict) -> None:
    """First charge for a resident: clear what's already in Rent / Case Management, swap any old arrears lines on the Line of Credit
    for the dues board's per-kind shortfall up to last week, so the ledger Line of Credit matches the dues board."""
    bal, line = await derive_balances(rid, db), await weeks_for(db, rid, friday(wk))
    for _, bucket, _, label in KINDS:
        if abs(bal[bucket]) > 0.004:
            await post_row(db, SYSTEM, resident_id=rid, type="assessment", bucket=bucket, amount=abs(bal[bucket]), direction="debit" if bal[bucket] > 0 else "credit",
                           description=f"Opening balance applied to earlier {label} weeks (weekly charges start)", reference_type="weekly_assessment")
    old = round(-bal["loan"] - line["other_credit"], 2)
    if abs(old) > 0.004:
        await post_row(db, SYSTEM, resident_id=rid, type="assessment_roll", bucket="loan", amount=abs(old), direction="credit" if old > 0 else "debit", arrears_kind=None,
                       description="Accrued weekly arrears · old arrears lines replaced by the per-week Rent / Case Management shortfall", reference_type="weekly_assessment")
    for kind, bucket, _, label in KINDS:
        owed = round(line["cm_behind" if kind == "cm" else "rent_behind"] - charged[kind], 2)
        if owed < -0.004:
            await post_row(db, SYSTEM, resident_id=rid, type="assessment", bucket=bucket, amount=-owed, direction="credit",
                           description=f"Already paid toward this week's {label}", reference_type="weekly_assessment")
        elif owed > 0.004:
            await post_row(db, SYSTEM, resident_id=rid, type="assessment_roll", bucket="loan", amount=owed, direction="debit", arrears_kind=kind,
                           description=f"Accrued weekly arrears · {label} unpaid before weekly charges started", reference_type="weekly_assessment")


async def run_week(db, wk: date, rid: Optional[str] = None) -> dict:
    """Post one Monday's charges (idempotent per resident, week and kind)."""
    week_end = friday(wk)
    dfr = {(d["resident_id"], d["kind"]) async for d in db[DEFER].find({"week": week_end.isoformat()}, {"_id": 0})}
    posted = rolled = 0
    for x in await _residents(db):
        if (rid and x["id"] != rid) or x["status"] != "active" or x["move_in"] > week_end:
            continue
        first = not await db[COLL].find_one({"resident_id": x["id"]})
        if first:
            await _opening(db, x["id"], wk, {k: 0 if (x["id"], k) in dfr else amt for k, _, amt, _ in KINDS})
        elif not await db[COLL].find_one({"resident_id": x["id"], "week": week_end.isoformat()}):
            bal = await derive_balances(x["id"], db)
            for kind, bucket, _, label in KINDS:
                if bal[bucket] < -0.004:
                    for b, d in ((bucket, "credit"), ("loan", "debit")):
                        await post_row(db, SYSTEM, resident_id=x["id"], type="assessment_roll", bucket=b, amount=-bal[bucket], direction=d, arrears_kind=kind,
                                       description=f"Accrued weekly arrears · {label} unpaid after last week's paychecks", reference_type="weekly_assessment")
                    rolled += 1
        for kind, bucket, amt, label in KINDS:
            key = {"resident_id": x["id"], "week": week_end.isoformat(), "kind": kind}
            if (x["id"], kind) in dfr or await db[COLL].find_one(key):
                continue
            row = await post_row(db, SYSTEM, resident_id=x["id"], type="assessment", bucket=bucket, amount=amt, direction="debit",
                                 description=f"Weekly {label} fee · week of {wk.isoformat()}", reference_type="weekly_assessment", due_order=1 if kind == "cm" else 2)
            await db[COLL].insert_one({**key, "monday": wk.isoformat(), "amount": amt, "txn_id": row["id"], "at": now()})
            posted += 1
    await db.app_config.update_one({"key": "assessments_last_run"}, {"$set": {"key": "assessments_last_run", "monday": wk.isoformat(), "at": now(), "posted": posted, "rolled": rolled}}, upsert=True)
    return {"monday": wk.isoformat(), "posted": posted, "rolled": rolled}


class RunIn(BaseModel):
    monday: Optional[str] = None
    resident_id: Optional[str] = None


def build(db, get_user) -> APIRouter:
    r = APIRouter(tags=["finance-engine"])

    @r.post("/cron/weekly-dues", status_code=202)
    async def cron(request: Request, authorization: str = Header(default=""), x_webhook_id: str = Header(default="")):
        # Cron endpoints must ack 2xx immediately; enqueue/background the actual work.
        secret = os.environ["WEBHOOK_CRON_SECRET"]
        if not authorization.startswith("Bearer ") or not hmac.compare_digest(authorization[7:], secret):
            raise HTTPException(status_code=401, detail="Unauthorized")
        try:
            body = await request.json()
        except Exception:  # noqa: BLE001
            body = {}
        if not isinstance(body, dict):
            raise HTTPException(status_code=400, detail="Invalid body")
        run_id = x_webhook_id or body.get("run_id") or now()
        res = await db.app_config.update_one({"key": f"cron_run:{run_id}"}, {"$setOnInsert": {"key": f"cron_run:{run_id}", "at": now()}}, upsert=True)
        if res.upserted_id is None:
            return {"accepted": True, "duplicate": True}

        async def work():
            try:
                from data_sync import mirror_on  # noqa: PLC0415
                if await mirror_on(db):
                    log.info("weekly dues skipped: this preview mirrors live nightly (charges come from live)")
                    return
                log.info("weekly dues posted: %s", await run_week(db, monday(date.today())))
            except Exception as e:  # noqa: BLE001
                log.error("weekly dues failed: %s", e)
        asyncio.create_task(work())
        return {"accepted": True}

    @r.post("/fin/assessments/run")
    async def run_now(body: RunIn, user=Depends(get_user)):
        require_super(user, "post weekly charges by hand")
        wk = monday(date.fromisoformat(body.monday)) if body.monday else monday(date.today())
        return await run_week(db, wk, body.resident_id)

    @r.get("/fin/assessments/last")
    async def last(user=Depends(get_user)):  # noqa: ARG001
        return await db.app_config.find_one({"key": "assessments_last_run"}, {"_id": 0}) or {}

    return r
