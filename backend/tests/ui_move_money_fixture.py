"""Iter197: temp non-SA staff (PIN 135790) + temp partner assignment to James Shaw for Move money UI visibility. Usage: setup <perms csv>|perms <csv>|teardown"""
import hashlib
import os
import sys
import uuid
from datetime import datetime, timedelta, timezone

import pymongo
import requests

API = os.environ["REACT_APP_BACKEND_URL"].rstrip("/") + "/api"
mdb = pymongo.MongoClient(os.environ["MONGO_URL"])[os.environ["DB_NAME"]]
EMAIL = "test_move_money_ui_staff@example.com"
RID = "ab858666-bdfe-4aba-bad9-601994d201ba"
PID = "327abddd-b35e-4ee8-b520-c01962ff7bc4"
AID = "test-mm-ui-assign"

if sys.argv[1] == "setup":
    tok = requests.post(f"{API}/auth/sign-in", json={"identifier": "qa.sa@theexchangealliance.org", "pin": "246810"}).json()["token"]
    mdb.users.delete_many({"email": EMAIL})
    r = requests.post(f"{API}/console/users", headers={"Authorization": f"Bearer {tok}"}, json={"name": "TEST MoveUIStaff", "email": EMAIL, "role": "staff",
                      "staff_permissions": sys.argv[2].split(","), "send_email": False})
    print("create", r.status_code)
    ts = datetime.now(timezone.utc)
    mdb.auth_pin_codes.update_one({"email": EMAIL}, {"$set": {"code_hash": hashlib.sha256(b"123456").hexdigest(), "tries": 0, "sent_at": (ts - timedelta(minutes=5)).isoformat(),
                                                               "expires_at": (ts + timedelta(minutes=10)).isoformat()}}, upsert=True)
    print("pin", requests.post(f"{API}/auth/pin-code/verify", json={"email": EMAIL, "code": "123456", "pin": "135790"}).status_code)
    mdb.par_assignments.delete_many({"id": AID})
    mdb.par_assignments.insert_one({"id": AID, "partner_id": PID, "resident_id": RID, "status": "active", "assigned_at": ts.isoformat(), "created_at": ts.isoformat(),
                                    "end_date": None, "history": [], "notes": "TEST"})
elif sys.argv[1] == "perms":
    print(mdb.users.update_one({"email": EMAIL}, {"$set": {"staff_permissions": sys.argv[2].split(",")}}).modified_count)
else:
    print("users", mdb.users.delete_many({"email": EMAIL}).deleted_count, "assign", mdb.par_assignments.delete_many({"id": AID}).deleted_count)
