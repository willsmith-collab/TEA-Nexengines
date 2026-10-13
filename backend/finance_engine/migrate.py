"""Move legacy finance_* collections to fin_* (copy every document, then drop the old one); drop retired ones.

Idempotent — runs on startup and can be run by hand: `python -m finance_engine.migrate`.
"""
import asyncio
import os

from .common import DROPPED, LEGACY_RENAMES


async def migrate_legacy_collections(db) -> dict:
    existing = set(await db.list_collection_names())
    report = {}
    for old, new in LEGACY_RENAMES.items():
        if old not in existing:
            continue
        moved = 0
        async for doc in db[old].find({}):
            await db[new].replace_one({"_id": doc["_id"]}, doc, upsert=True)
            moved += 1
        if await db[new].count_documents({}) >= await db[old].count_documents({}):
            await db[old].drop()
        report[old] = {"to": new, "moved": moved}
    for name in DROPPED:
        if name in existing:
            await db[name].drop()
            report[name] = "dropped"
    return report


if __name__ == "__main__":
    from dotenv import load_dotenv
    from motor.motor_asyncio import AsyncIOMotorClient

    load_dotenv(os.path.join(os.path.dirname(__file__), "..", ".env"))
    _db = AsyncIOMotorClient(os.environ["MONGO_URL"])[os.environ["DB_NAME"]]
    print(asyncio.run(migrate_legacy_collections(_db)))
