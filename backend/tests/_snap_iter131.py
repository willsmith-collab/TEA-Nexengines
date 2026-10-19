"""Snapshot / restore Z-WILL records touched by iter131 UI tests. Usage: python _snap_iter131.py snap|restore|review_add|review_del"""
import os, sys, pickle, asyncio
from dotenv import load_dotenv
from motor.motor_asyncio import AsyncIOMotorClient
load_dotenv("/app/backend/.env")
RID = "a142a15d-3913-4c9c-820c-ed389613c8d9"
DOC = "09eb1ecc-1dfe-4d58-8db1-b8f9af7dc8fd"
F = "/tmp/zwill_snap.pkl"
REV = "TEST_UIREVIEW_iter131"


async def main(cmd):
    db = AsyncIOMotorClient(os.environ["MONGO_URL"])[os.environ["DB_NAME"]]
    if cmd == "snap":
        snap = {"res": await db.re_residents.find_one({"id": RID}), "doc": await db.re_documents.find_one({"id": DOC}),
                "c2c": await db.c2c_baseline_records.find({"resident_id": RID}).to_list(50),
                "ph": [x["id"] for x in await db.re_phase_history.find({"resident_id": RID}).to_list(100)],
                "ci": [x["id"] for x in await db.re_check_ins.find({"resident_id": RID}).to_list(1000)]}
        pickle.dump(snap, open(F, "wb"))
        print("snap ok", len(snap["c2c"]), len(snap["ph"]), len(snap["ci"]))
    elif cmd == "restore":
        snap = pickle.load(open(F, "rb"))
        await db.re_residents.replace_one({"_id": snap["res"]["_id"]}, snap["res"])
        await db.re_documents.replace_one({"_id": snap["doc"]["_id"]}, snap["doc"])
        for c in snap["c2c"]:
            await db.c2c_baseline_records.replace_one({"_id": c["_id"]}, c)
        d1 = await db.re_phase_history.delete_many({"resident_id": RID, "id": {"$nin": snap["ph"]}})
        d2 = await db.re_check_ins.delete_many({"resident_id": RID, "id": {"$nin": snap["ci"]}})
        await db.re_resident_reviews.delete_many({"id": REV})
        print("restored; removed phase rows", d1.deleted_count, "checkins", d2.deleted_count)
        tmp = await db.re_case_notes.find({"resident_id": RID, "body": {"$regex": "TEMP"}, "archived": {"$ne": True}}, {"_id": 0, "id": 1}).to_list(50)
        print("unarchived TEMP notes:", tmp)
    elif cmd == "review_add":
        await db.re_resident_reviews.insert_one({"id": REV, "resident_id": RID, "resident_name": "Z-WILL SMITH", "days": 7, "summary": "TEST UI review summary",
                                                 "counts": {}, "answer_scores": [], "note": None, "reviewed_by": {"name": "QA"}, "reviewed_at": "2026-01-01T00:00:00+00:00", "model": "test"})
        print("review added")
    elif cmd == "show":
        r = await db.re_resident_reviews.find_one({"id": REV}, {"_id": 0, "summary": 1, "note": 1, "history": 1})
        print(r)

asyncio.run(main(sys.argv[1]))
