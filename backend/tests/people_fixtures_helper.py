# Helper: create/remove throwaway TEST users for People card tests (non-PMC staff, TEST partner, TEST staff, TEST vendor)
import sys
import bcrypt
from datetime import datetime, timezone
from pymongo import MongoClient
import os
from dotenv import load_dotenv

load_dotenv("/app/backend/.env")
db = MongoClient(os.environ["MONGO_URL"])[os.environ["DB_NAME"]]
NOW = datetime.now(timezone.utc).isoformat()
PIN = "975310"
H = bcrypt.hashpw(PIN.encode(), bcrypt.gensalt()).decode()

STAFF_NONPMC = {"id": "test-people-nonpmc-0001", "email": "test.people.nonpmc@theexchangealliance.org", "name": "TEST_People NonPMC",
                "role": "staff", "status": "active", "staff_permissions": [], "pin_hash": H, "created_at": NOW, "must_change_password": False}
STAFF_ARCH = {"id": "test-people-staffarch-0001", "email": "test.people.staffarch@theexchangealliance.org", "name": "TEST_People StaffArch",
              "role": "staff", "status": "active", "staff_permissions": [], "created_at": NOW, "must_change_password": False}
PARTNER = {"id": "test-people-partner-0001", "first_name": "TEST_People", "last_name": "Partner", "email": "test.people.partner@example.com",
           "organization": "TEST Partner Org", "type": "community_partner", "status": "active", "created_at": NOW}


def make():
    for u in (STAFF_NONPMC, STAFF_ARCH):
        db.users.update_one({"id": u["id"]}, {"$set": u}, upsert=True)
    db.par_partners.update_one({"id": PARTNER["id"]}, {"$set": PARTNER}, upsert=True)
    print("made")


def rm():
    ids = [STAFF_NONPMC["id"], STAFF_ARCH["id"], PARTNER["id"]]
    db.users.delete_many({"id": {"$in": ids[:2]}})
    db.par_partners.delete_one({"id": PARTNER["id"]})
    db.people_notes.delete_many({"person_id": {"$in": ids}})
    db.people_log.delete_many({"person_id": {"$in": ids}})
    db.doc_requests.delete_many({"person_id": {"$in": ids}})
    db.doc_profiles.delete_many({"person_id": {"$in": ids}})
    db.user_cards.delete_many({"user_id": {"$in": ids}})
    print("removed")


if __name__ == "__main__":
    {"make": make, "rm": rm}[sys.argv[1]]()
