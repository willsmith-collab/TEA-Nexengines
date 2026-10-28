import asyncio, os
import dotenv
dotenv.load_dotenv("/app/backend/.env")
from motor.motor_asyncio import AsyncIOMotorClient
import sys
sys.path.insert(0, "/app/backend")
from finance_engine.week_loc import sync_all

db = AsyncIOMotorClient(os.environ["MONGO_URL"])[os.environ["DB_NAME"]]


async def main():
    for i in range(2):
        a = await db.fin_transactions.count_documents({})
        await sync_all(db)
        b = await db.fin_transactions.count_documents({})
        print("run", i, a, "->", b)

asyncio.run(main())
