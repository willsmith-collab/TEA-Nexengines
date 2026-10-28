import asyncio, os, sys
import dotenv
dotenv.load_dotenv("/app/backend/.env")
sys.path.insert(0, "/app/backend")
from motor.motor_asyncio import AsyncIOMotorClient
from finance_engine import dues, week_loc
from finance_engine.statements import statement_paid

db = AsyncIOMotorClient(os.environ["MONGO_URL"])[os.environ["DB_NAME"]]


async def plan(x, ledger):
    rid = x["id"]
    allp = await dues._paid(db, rid)
    await statement_paid(db, allp, rid)
    await dues.apply_moves(db, allp, rid, ledger=ledger)
    paid, dfr = allp.get(rid, {}), (await dues._deferred(db, rid)).get(rid, set())
    weeks_all = sorted(set(x["weeks"]) | {w for w, v in paid.items() if v["source"]})
    lp = week_loc.plan([{"week": w, "charge": {k: (0 if (w, k) in dfr or w not in x["weeks"] else rate) for k, rate in (("rent", dues.RENT), ("cm", dues.CM))},
                         "paid": {k: (paid.get(w) or dues._blank())[k] + (paid.get(w) or dues._blank())[f"{k}_pending"] + ((paid.get(w) or {}).get(f"hold_{k}") or 0) for k in ("rent", "cm")}} for w in weeks_all])
    return week_loc.wanted(lp)


async def main():
    bad = 0
    res = [x for x in await dues._residents(db) if x["status"] == "active"]
    for x in res:
        a, b = await plan(x, False), await plan(x, True)
        keys = set(a) | set(b)
        diff = {k: (a.get(k, 0), b.get(k, 0)) for k in keys if abs(a.get(k, 0) - b.get(k, 0)) > 0.004}
        if diff:
            bad += 1
            print(x["name"], sorted(diff.items())[:4])
    print("residents", len(res), "with LOC plan change", bad)

asyncio.run(main())
