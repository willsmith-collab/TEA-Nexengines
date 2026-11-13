"""Iter337 temp staff users for Financial Admin tests: plain staff (no role) and staff holding the Financial Admin role. Usage: make|rm"""
import os
import sys

import bcrypt
import pymongo
from dotenv import load_dotenv

load_dotenv("/app/backend/.env")
db = pymongo.MongoClient(os.environ["MONGO_URL"])[os.environ["DB_NAME"]]
PIN = "975310"
IDS = ["test-iter337-plain", "test-iter337-finadmin"]
if sys.argv[1] == "make":
    role = db.sys_roles.find_one({"title": "Financial Admin", "audience": "staff"}, {"_id": 0, "id": 1})
    h = bcrypt.hashpw(PIN.encode(), bcrypt.gensalt()).decode()
    users = [{"id": IDS[0], "email": "test.iter337.plain@theexchangealliance.org", "name": "TEST Iter337 Plain"},
             {"id": IDS[1], "email": "test.iter337.finadmin@theexchangealliance.org", "name": "TEST Iter337 FinAdmin", "role_id": role and role["id"]}]
    for u in users:
        db.users.delete_many({"id": u["id"]})
        db.users.insert_one({**u, "role": "staff", "status": "active", "staff_permissions": [], "pin_hash": h, "must_change_password": False,
                             "created_at": "2026-11-09T00:00:00+00:00"})
    print("made", role)
else:
    print("removed", db.users.delete_many({"id": {"$in": IDS}}).deleted_count)
