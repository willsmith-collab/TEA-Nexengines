"""Before / after of counting statement Rent / CM in the paycheck's pay-period week. --apply turns it on and re-syncs."""
import asyncio
import json
import os
import sys

from dotenv import load_dotenv

sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))
load_dotenv(os.path.join(os.path.dirname(os.path.dirname(__file__)), ".env"))
from motor.motor_asyncio import AsyncIOMotorClient  # noqa: E402

from finance_engine import dues, statements  # noqa: E402


async def snap(db, rid, on):
    orig = statements.by_period_on

    async def fixed(_db):
        return on
    statements.by_period_on = fixed
    try:
        w = await dues.weeks_for(db, rid)
    finally:
        statements.by_period_on = orig
    return w


async def main():
    db = AsyncIOMotorClient(os.environ["MONGO_URL"])[os.environ["DB_NAME"]]
    out = []
    for r in await db.re_residents.find({"status": "active"}, {"_id": 0, "id": 1, "first_name": 1, "last_name": 1}).to_list(5000):
        a, b = await snap(db, r["id"], False), await snap(db, r["id"], True)
        ka = {x["week_ending"]: x for x in a["weeks_detail"]}
        kb = {x["week_ending"]: x for x in b["weeks_detail"]}
        ch = []
        for wk in sorted(set(ka) | set(kb)):
            x, y = ka.get(wk, {}), kb.get(wk, {})
            f = [k for k in ("rent_paid", "cm_paid", "week_rent_repaid", "week_cm_repaid", "week_rent_owed", "week_cm_owed") if round(x.get(k) or 0, 2) != round(y.get(k) or 0, 2)]
            if f:
                ch.append({"week": wk, **{k: [x.get(k), y.get(k)] for k in f}})
        if ch or a.get("line_of_credit") != b.get("line_of_credit"):
            out.append({"name": f"{r.get('first_name')} {r.get('last_name')}", "id": r["id"], "loc": [a.get("line_of_credit"), b.get("line_of_credit")], "rent_behind": [a.get("rent_behind"), b.get("rent_behind")], "cm_behind": [a.get("cm_behind"), b.get("cm_behind")], "weeks": ch})
    print(json.dumps(out, indent=1, default=str))
    if "--apply" in sys.argv:
        from datetime import datetime, timezone
        await db.fin_settings.update_one({"key": statements.BY_PERIOD_KEY}, {"$set": {"on": True, "at": datetime.now(timezone.utc).isoformat()}}, upsert=True)
        await db.fin_audit_log.insert_one({"action": "statement_by_pay_period_on", "at": datetime.now(timezone.utc).isoformat(), "residents": len(out),
                                           "reason": "Statement rent / CM counted in the paycheck's pay-period week, capped at one week's charge"})
        from finance_engine.week_loc import sync_all
        print(await sync_all(db))

asyncio.run(main())
