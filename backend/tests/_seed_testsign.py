"""Seed / cleanup TESTSIGN_ doc_requests for Z-WILL (usage: python tests/_seed_testsign.py seed|cleanup|show)."""
import asyncio, os, sys
from datetime import datetime, timezone
from motor.motor_asyncio import AsyncIOMotorClient
from dotenv import load_dotenv
load_dotenv("/app/backend/.env")
db = AsyncIOMotorClient(os.environ["MONGO_URL"])[os.environ["DB_NAME"]]
RID = "a142a15d-3913-4c9c-820c-ed389613c8d9"
LIBS = ["13d21f1d-bcaa-47fc-b803-f14d8cf96dbc", "28b4ccc5-d64f-4342-a416-6df05dd64440", "TESTSIGN_LIB"]
SRC_NOPMC = "7ef88b99-4077-454a-a54a-1dc5bf662d9c"


async def seed():
    src = await db.doc_library.find_one({"id": SRC_NOPMC}, {"_id": 0})
    tmp = {**src, "id": "TESTSIGN_LIB", "title": "TESTSIGN No-PMC Media Release",
           "fields": [f for f in src.get("fields", []) if not f["key"].startswith("pmc_")]}
    tmp.pop("required", None)
    # extra 'fill' blank sharing its label with Emergency Medical (tests shared-blank de-dupe across docs)
    em = await db.doc_library.find_one({"id": LIBS[0]}, {"_id": 0, "fields": 1})
    shared = next(f for f in em["fields"] if f["key"] == "fill")
    tmp["fields"].append({**shared, "id": "testsignfil", "label": "  known allergies /  MEDICAL conditions ", "page": 0})
    await db.doc_library.replace_one({"id": "TESTSIGN_LIB"}, tmp, upsert=True)
    for i, lid in enumerate(LIBS, 1):
        d = await db.doc_library.find_one({"id": lid}, {"_id": 0})
        await db.doc_requests.replace_one({"id": f"TESTSIGN_{i}"}, {
            "id": f"TESTSIGN_{i}", "library_id": lid, "title": d["title"], "kind": "sign", "version": d["version"], "min_version": 1,
            "person_type": "resident", "person_id": RID, "person_name": "Z-WILL SMITH", "person_email": None, "status": "pending",
            "sent_at": datetime.now(timezone.utc).isoformat(), "sent_by": {"name": "QA"}, "reminders": []}, upsert=True)
    print("seeded")


async def cleanup():
    r = await db.doc_requests.delete_many({"id": {"$regex": "^TESTSIGN_"}})
    l = await db.doc_library.delete_many({"id": {"$regex": "^TESTSIGN_"}})
    print("deleted requests", r.deleted_count, "libs", l.deleted_count)


async def show():
    async for q in db.doc_requests.find({"person_id": RID}, {"_id": 0, "reminders": 0, "fills_enc": 0}):
        print({k: q.get(k) for k in ("id", "title", "status", "typed_name", "signed_path")})

asyncio.run({"seed": seed, "cleanup": cleanup, "show": show}[sys.argv[1]]())
