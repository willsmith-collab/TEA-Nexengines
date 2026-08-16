"""One-off cleanup of TEST_QA18 seed data (iteration 18)."""
import asyncio
import os

from dotenv import dotenv_values
from motor.motor_asyncio import AsyncIOMotorClient

env = dotenv_values("/app/backend/.env")
MONGO_URL = os.environ.get("MONGO_URL") or env["MONGO_URL"]
DB_NAME = os.environ.get("DB_NAME") or env["DB_NAME"]


async def main():
    db = AsyncIOMotorClient(MONGO_URL)[DB_NAME]
    tx_ids = [d["id"] async for d in db.finance_transactions.find({"name": {"$regex": "TEST_QA18"}}, {"id": 1})]
    r1 = await db.finance_transactions.delete_many({"name": {"$regex": "TEST_QA18"}})
    r2 = await db.finance_reserve_movements.delete_many({"source_tx_id": {"$in": tx_ids}})
    r3 = await db.finance_expenses.delete_many({"vendor": {"$regex": "TEST_QA18"}})
    r4 = await db.finance_distributions.delete_many({"note": {"$regex": "TEST_QA18"}})
    r5 = await db.users.delete_many({"email": {"$regex": "^qa18\\.staff\\."}})
    r6 = await db.friction_audits.delete_many({"business_name": "QA18 Co"})
    print("tx", r1.deleted_count, "reserve", r2.deleted_count, "expenses", r3.deleted_count,
          "dist", r4.deleted_count, "staff", r5.deleted_count, "briefs", r6.deleted_count)


asyncio.run(main())
