# UI fixture: TEST_ staff + TEST_ partner sharing an email (for keep-one dialog save test). make | rm
import os
import sys
from datetime import datetime, timezone
from dotenv import load_dotenv
from pymongo import MongoClient

load_dotenv("/app/backend/.env")
db = MongoClient(os.environ["MONGO_URL"])[os.environ["DB_NAME"]]
ST, PA, EM = "test-ui-op-staff-0001", "test-ui-op-partner-0001", "test_ui_op_clash@example.com"


def make():
    now = datetime.now(timezone.utc).isoformat()
    db.users.update_one({"id": ST}, {"$set": {"id": ST, "email": EM, "name": "TEST_UIOP Clash", "role": "staff", "status": "active", "staff_permissions": [], "created_at": now}}, upsert=True)
    db.par_partners.update_one({"id": PA}, {"$set": {"id": PA, "first_name": "TEST_UIOP", "last_name": "Clash", "email": EM, "type": "volunteer_mentor", "organization": "TEST Org", "status": "active", "created_at": now}}, upsert=True)
    print("made")


def rm():
    db.users.delete_one({"id": ST})
    db.par_partners.delete_one({"id": PA})
    db.people_log.delete_many({"person_id": {"$in": [ST, PA]}})
    db.doc_requests.delete_many({"person_id": {"$in": [ST, PA]}})
    print("removed")


if __name__ == "__main__":
    {"make": make, "rm": rm}[sys.argv[1]]()
