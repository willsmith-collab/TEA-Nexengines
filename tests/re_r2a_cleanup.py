"""Cleanup TESTRE2UI data created during Resident Engine R2A UI testing."""
import asyncio, os, re
from motor.motor_asyncio import AsyncIOMotorClient

MONGO_URL = os.environ["MONGO_URL"]
DB_NAME = os.environ["DB_NAME"]

async def main():
    cli = AsyncIOMotorClient(MONGO_URL)
    db = cli[DB_NAME]
    rx = re.compile(r"^TESTRE2UI", re.IGNORECASE)
    # Find test residents
    res = [r async for r in db["re_residents"].find({"first_name": {"$regex": rx}})]
    ids = [r["id"] for r in res]
    print(f"Residents found: {len(ids)}")
    for col in ("re_checkins","re_documents","re_intake","re_phase_history","re_portal_tokens","re_participant_state"):
        r = await db[col].delete_many({"resident_id": {"$in": ids}}) if ids else None
        print(f"{col}: deleted {r.deleted_count if r else 0}")
    r = await db["re_residents"].delete_many({"id": {"$in": ids}}) if ids else None
    print(f"re_residents: deleted {r.deleted_count if r else 0}")
    # Delete test users
    r = await db["users"].delete_many({"email": {"$regex": re.compile(r"TESTRE2UI", re.IGNORECASE)}})
    print(f"users: deleted {r.deleted_count}")

if __name__ == "__main__":
    asyncio.run(main())
