# Fixture for Life Pass resident ID upload tests: python3 lp_id_fixture.py make|rm  (TEST_ resident + TEST_ staff without PHI)
import os
import sys
from datetime import datetime, timezone

import bcrypt
from dotenv import load_dotenv
from pymongo import MongoClient

load_dotenv("/app/backend/.env")
db = MongoClient(os.environ["MONGO_URL"])[os.environ["DB_NAME"]]
RID = "test-lpid-res-0001"
SID = "test-lpid-staff-0001"
EMAIL = "test.lpidstaff@theexchangealliance.org"

if sys.argv[1] == "make":
    t = datetime.now(timezone.utc).isoformat()
    db.re_residents.update_one({"id": RID}, {"$set": {"id": RID, "first_name": "TEST_LpId", "last_name": "Resident", "status": "active",
                                                      "created_at": t, "updated_at": t}}, upsert=True)
    db.users.update_one({"id": SID}, {"$set": {"id": SID, "email": EMAIL, "name": "TEST_LpId Staff", "role": "staff", "status": "active",
                                               "staff_permissions": [], "pin_hash": bcrypt.hashpw(b"975310", bcrypt.gensalt()).decode()}}, upsert=True)
    print("made")
else:
    print("docs", db.re_documents.delete_many({"resident_id": RID}).deleted_count)
    print("tokens", db.re_portal_tokens.delete_many({"resident_id": RID}).deleted_count)
    print("baseline", db.c2c_baseline_records.delete_many({"resident_id": RID}).deleted_count)
    print("doc_requests", db.doc_requests.delete_many({"person_id": RID}).deleted_count)
    print("res", db.re_residents.delete_one({"id": RID}).deleted_count)
    print("staff_doc_requests", db.doc_requests.delete_many({"person_id": SID}).deleted_count)
    print("user", db.users.delete_one({"id": SID}).deleted_count)
