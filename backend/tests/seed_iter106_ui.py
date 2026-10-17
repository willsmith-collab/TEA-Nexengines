# Seed / cleanup TEST_ data for guided-fix UI tests (iteration 106). Usage: python seed_iter106_ui.py [seed|clean]
import json
import os
import sys
import uuid
from datetime import datetime, timedelta, timezone

from dotenv import load_dotenv
from pymongo import MongoClient

sys.path.insert(0, "/app/backend")
from resident_engine.lifepass import TZ  # noqa: E402

load_dotenv("/app/backend/.env")
db = MongoClient(os.environ["MONGO_URL"])[os.environ["DB_NAME"]]
F = "/tmp/seed106.json"
NOW = datetime.now(timezone.utc)

if sys.argv[1] == "seed":
    rid, cid, hid = f"TEST106-{uuid.uuid4()}", str(uuid.uuid4()), str(uuid.uuid4())
    db.re_residents.insert_one({"id": rid, "first_name": "TEST_Guided", "last_name": "Wizard", "status": "active", "created_at": NOW.isoformat()})
    left = NOW - timedelta(hours=5)
    db.re_campus_checkouts.insert_one({"id": cid, "resident_id": rid, "destination": "TEST_store", "expected_return": (left + timedelta(hours=1)).astimezone(TZ).strftime("%I:%M %p"),
                                       "left_at": left.isoformat(), "returned_at": None, "created_at": left.isoformat()})
    db.re_homework_tasks.insert_one({"id": hid, "resident_id": rid, "title": "TEST_HW", "pillar_id": "PILLAR_1", "status": "overdue",
                                     "due_at": (NOW - timedelta(days=2)).isoformat(), "assigned_at": (NOW - timedelta(days=7)).isoformat(), "description": "Do it"})
    json.dump({"rid": rid, "cid": cid, "hid": hid}, open(F, "w"))
    print(json.dumps({"rid": rid, "cid": cid, "hid": hid}))
else:
    d = json.load(open(F))
    db.re_residents.delete_one({"id": d["rid"]})
    db.re_campus_checkouts.delete_one({"id": d["cid"]})
    db.re_homework_tasks.delete_one({"id": d["hid"]})
    print("notes", db.re_case_notes.delete_many({"resident_id": d["rid"]}).deleted_count)
    for c in db.list_collection_names():
        if "note" in c:
            db[c].delete_many({"resident_id": d["rid"]})
    print("cleaned")
