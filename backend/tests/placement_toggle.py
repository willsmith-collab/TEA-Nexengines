"""QA helper: python placement_toggle.py off|on — temporarily hide/restore Amber's placements (status placed <-> placed_qa_off)."""
import asyncio
import os
import sys

from dotenv import load_dotenv
from motor.motor_asyncio import AsyncIOMotorClient

load_dotenv("/app/backend/.env")
db = AsyncIOMotorClient(os.environ["MONGO_URL"])[os.environ["DB_NAME"]]
RID = "1cfca123-2931-4e58-aa8c-b5077754e48f"


async def main():
    a, b = ("placed", "placed_qa_off") if sys.argv[1] == "off" else ("placed_qa_off", "placed")
    r = await db.fin_pc_placement.update_many({"resident_id": RID, "status": a}, {"$set": {"status": b}})
    print(sys.argv[1], r.modified_count, await db.fin_pc_placement.count_documents({"resident_id": RID, "status": "placed"}))

asyncio.run(main())
