# Helper: per-bucket sum of locked-statement lines that name a test (Z-) resident, the way bucket_balances counts them.
# Used by test_test_accounts_retest.py to prove the Recap 'all' column now leaves those lines out.
import asyncio
import json
import sys
from collections import defaultdict

sys.path.insert(0, "/app/backend")


def _env():
    out = {}
    for ln in open("/app/backend/.env"):
        if "=" in ln:
            k, v = ln.strip().split("=", 1)
            out[k] = v.strip('"')
    return out


async def main():
    from motor.motor_asyncio import AsyncIOMotorClient
    import finance_engine.statements as S
    E = _env()
    db = AsyncIOMotorClient(E["MONGO_URL"])[E["DB_NAME"]]
    stmts = await S.locked(db)
    real = await S.statement_rows(db, stmts, "0000-01-01", "9999-12-31")
    orig = S._residents

    async def no_test(d):
        r = await orig(d)
        return {k: {**v, "is_test": False} for k, v in r.items()}
    S._residents = no_test
    withz = await S.statement_rows(db, stmts, "0000-01-01", "9999-12-31")
    S._residents = orig
    ids = {x["id"] for x in real}
    extra = [x for x in withz if x["id"] not in ids]
    delta = defaultdict(float)
    for x in extra:
        delta[x["ledger_bucket"]] += x["amount"] if x["direction"] == "credit" else -x["amount"]
    print(json.dumps({"z_lines": len(extra), "names": sorted({x["resident_name"] for x in extra}), "delta": {k: round(v, 2) for k, v in delta.items()},
                      "real_rows_with_z_name": sum(1 for x in real if (x["resident_name"] or "").upper().startswith("Z-"))}))


asyncio.run(main())
