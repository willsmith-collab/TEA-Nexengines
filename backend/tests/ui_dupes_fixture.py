# UI fixture for Duplicate Records: `python ui_dupes_fixture.py seed|clean` (synthetic TEST_Dupe residents only)
import sys
from datetime import datetime, timedelta, timezone
from dotenv import dotenv_values
from pymongo import MongoClient

BE = dotenv_values("/app/backend/.env")
db = MongoClient(BE["MONGO_URL"])[BE["DB_NAME"]]
A, B = "TEST_dupe_ui_res_a", "TEST_dupe_ui_res_b"
now = datetime.now(timezone.utc)
if sys.argv[1] == "seed":
    for rid, dt in ((A, now), (B, now + timedelta(seconds=3))):
        db.re_residents.update_one({"id": rid}, {"$set": {"id": rid, "first_name": "TEST_Dupe", "last_name": "Uiresident", "status": "active", "is_test": True, "created_at": dt.isoformat()}}, upsert=True)
    db.fin_transactions.update_one({"id": "TEST_dupe_ui_tx"}, {"$set": {"id": "TEST_dupe_ui_tx", "resident_id": B, "amount": 7, "created_at": now.isoformat()}}, upsert=True)
    print("seeded")
else:
    for c in db.list_collection_names():
        if c != "sys_console_audit":
            db[c].delete_many({"resident_id": {"$in": [A, B]}})
    db.re_residents.delete_many({"id": {"$in": [A, B]}})
    db.fin_transactions.delete_many({"id": "TEST_dupe_ui_tx"})
    db.sys_console_audit.delete_many({"action": "duplicate_hard_delete", "target_id": {"$in": [A, B]}})
    print("cleaned", db.re_residents.count_documents({"id": {"$in": [A, B]}}))
