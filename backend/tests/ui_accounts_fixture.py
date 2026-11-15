# UI fixture for Accounts docs/archive tests: TEST_ partner, vendor, resident (make) and full cleanup incl. UI-created TEST staff (rm)
import os
import sys
from datetime import datetime, timezone

from dotenv import load_dotenv
from pymongo import MongoClient

load_dotenv("/app/backend/.env")
db = MongoClient(os.environ["MONGO_URL"])[os.environ["DB_NAME"]]
NOW = datetime.now(timezone.utc).isoformat()
PID, VID, RID = "test-uiacct-partner-0001", "test-uiacct-vendor-0001", "test-uiacct-res-0001"
STAFF_EMAIL = "test.uiacct.staff@theexchangealliance.org"


def make():
    db.par_partners.update_one({"id": PID}, {"$set": {"id": PID, "first_name": "TEST_UiAcct", "last_name": "Partner", "email": "test.uiacct.partner@example.com",
                                                      "organization": "TEST Org", "type": "community_partner", "status": "active", "created_at": NOW}}, upsert=True)
    db.cv_vendors.update_one({"id": VID}, {"$set": {"id": VID, "name": "TEST_UiAcct Vendor", "company": "TEST Co", "email": "", "status": "active",
                                                    "resident_ids": [], "created_at": NOW, "updated_at": NOW}}, upsert=True)
    db.re_residents.update_one({"id": RID}, {"$set": {"id": RID, "first_name": "TEST_UiAcct", "last_name": "Resident", "status": "active", "created_at": NOW}}, upsert=True)
    print("made")


def rm():
    sids = [u["id"] for u in db.users.find({"email": STAFF_EMAIL}, {"id": 1})]
    ids = [*sids, PID, VID, RID]
    db.users.delete_many({"id": {"$in": [*sids, f"cv-{VID}"]}})
    db.par_partners.delete_one({"id": PID})
    db.cv_vendors.delete_one({"id": VID})
    db.re_residents.delete_one({"id": RID})
    for c in ("people_log", "people_notes", "doc_requests", "doc_profiles", "user_cards"):
        db[c].delete_many({"person_id": {"$in": ids}})
    print("removed", ids)


def show():
    print(list(db.users.find({"email": STAFF_EMAIL}, {"_id": 0, "id": 1, "status": 1})), db.par_partners.find_one({"id": PID}, {"_id": 0, "status": 1}),
          db.cv_vendors.find_one({"id": VID}, {"_id": 0, "status": 1}), db.re_residents.find_one({"id": RID}, {"_id": 0, "status": 1}))


if __name__ == "__main__":
    {"make": make, "rm": rm, "show": show}[sys.argv[1]]()
