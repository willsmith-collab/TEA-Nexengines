# helper: create/remove a temporary plain staff user for Ministry Card 403 tests (python _mc_tmp_staff.py up|down)
import sys
import bcrypt
from pymongo import MongoClient
import os
from dotenv import load_dotenv

load_dotenv("/app/backend/.env")
db = MongoClient(os.environ["MONGO_URL"])[os.environ["DB_NAME"]]
UID = "test-mc-staff-iter316"
if sys.argv[1] == "up":
    db.users.update_one({"id": UID}, {"$set": {"id": UID, "email": "test.mcstaff316@theexchangealliance.org", "name": "TEST_MC Staff", "role": "staff",
                                               "status": "active", "staff_permissions": [], "pin_hash": bcrypt.hashpw(b"975310", bcrypt.gensalt()).decode()}}, upsert=True)
    print("created")
else:
    print(db.users.delete_one({"id": UID}).deleted_count)
