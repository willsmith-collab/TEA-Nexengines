import asyncio, os
from motor.motor_asyncio import AsyncIOMotorClient
from dotenv import load_dotenv
load_dotenv("/app/backend/.env")


async def main():
    db = AsyncIOMotorClient(os.environ["MONGO_URL"])[os.environ["DB_NAME"]]
    print("migration:", await db.sys_migrations.find_one({"key": "legacy_pillars_reset_v1"}, {"_id": 0}))
    print("mig count:", await db.sys_migrations.count_documents({"key": "legacy_pillars_reset_v1"}))
    for c in ("re_pillar_assignments", "re_homework_tasks"):
        tot = await db[c].count_documents({})
        leg = await db[c].count_documents({"legacy": True, "archived": True, "archive_reason": "legacy_pillars"})
        live = await db[c].find({"archived": {"$ne": True}}, {"_id": 0, "resident_id": 1, "pillar_id": 1, "program_week": 1, "status": 1}).to_list(100)
        print(c, "total", tot, "legacy", leg, "non-archived", len(live))
        for x in live:
            r = await db.re_residents.find_one({"id": x["resident_id"]}, {"_id": 0, "first_name": 1, "last_name": 1})
            print("   ", r, x)
    hw_nopillar = await db.re_homework_tasks.count_documents({"pillar_id": {"$exists": False}})
    print("hw without pillar_id:", hw_nopillar)
    act = await db.re_residents.distinct("id", {"status": "active"})
    bad = 0
    async for s in db.re_participant_state.find({"resident_id": {"$in": act}}, {"_id": 0}):
        pp = s.get("pillar_progress") or {}
        if any((v or {}).get("last_week", 0) != 0 for v in pp.values()):
            bad += 1
            print("   nonzero:", s["resident_id"], {k: v.get("last_week") for k, v in pp.items()})
    print("active", len(act), "states with nonzero last_week:", bad)
    z = await db.re_residents.find({"last_name": {"$regex": "^Z-|^Z "}}, {"_id": 0, "id": 1, "first_name": 1, "last_name": 1, "status": 1}).to_list(50)
    z += await db.re_residents.find({"first_name": {"$regex": "^Z-"}}, {"_id": 0, "id": 1, "first_name": 1, "last_name": 1, "status": 1}).to_list(50)
    print("Z residents:", z)

asyncio.run(main())
