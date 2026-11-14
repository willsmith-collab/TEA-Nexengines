"""Iter338 sign-wall fixtures: temp plain staff + temp TEST_ resident (+ portal token). Usage: make|rm"""
import asyncio
import os
import sys

import bcrypt
import pymongo
from dotenv import load_dotenv

load_dotenv("/app/backend/.env")
db = pymongo.MongoClient(os.environ["MONGO_URL"])[os.environ["DB_NAME"]]
PIN = "975310"
SID, SEMAIL = "test-iter338-staff", "test.iter338.staff@theexchangealliance.org"
RID = "test-iter338-resident"
if sys.argv[1] == "make":
    h = bcrypt.hashpw(PIN.encode(), bcrypt.gensalt()).decode()
    db.users.delete_many({"id": SID})
    db.users.insert_one({"id": SID, "email": SEMAIL, "name": "TEST Iter338 Staff", "role": "staff", "status": "active", "staff_permissions": [],
                         "pin_hash": h, "must_change_password": False, "created_at": "2026-11-10T00:00:00+00:00"})
    db.re_residents.delete_many({"id": RID})
    db.re_residents.insert_one({"id": RID, "first_name": "TEST_Iter338", "last_name": "Resident", "status": "active", "is_test": True,
                                "created_at": "2026-11-10T00:00:00+00:00"})
    sys.path.insert(0, "/app/backend")
    from motor.motor_asyncio import AsyncIOMotorClient  # noqa: E402
    from resident_engine import portal  # noqa: E402

    async def tok():
        adb = AsyncIOMotorClient(os.environ["MONGO_URL"])[os.environ["DB_NAME"]]
        return await portal.issue_token(adb, RID, {"name": "test"})
    t = asyncio.run(tok())
    open("/tmp/iter338_token", "w").write(t["token"] if isinstance(t, dict) else str(t))
    print("made", t)
else:
    print("users", db.users.delete_many({"id": SID}).deleted_count)
    print("res", db.re_residents.delete_many({"id": RID}).deleted_count)
    print("reqs", db.doc_requests.delete_many({"person_id": {"$in": [SID, RID]}}).deleted_count)
    print("profiles", db.doc_profiles.delete_many({"person_id": {"$in": [SID, RID]}}).deleted_count)
    print("tokens", db.re_portal_tokens.delete_many({"resident_id": RID}).deleted_count)
    print("sessions", db.user_sessions.delete_many({"user_id": SID}).deleted_count if "user_sessions" in db.list_collection_names() else 0)
