"""Iter333 temp staff users: plain staff (no bank, no pmc) and bank-card staff (bank view, no pmc). Usage: make|rm"""
import os
import sys

import bcrypt
import pymongo
from dotenv import load_dotenv

load_dotenv("/app/backend/.env")
db = pymongo.MongoClient(os.environ["MONGO_URL"])[os.environ["DB_NAME"]]
PIN = "975310"
USERS = [
    {"id": "test-iter333-plain", "email": "test.iter333.plain@theexchangealliance.org", "name": "TEST Iter333 Plain", "card_access": {"cap_00": "view"}},
    {"id": "test-iter333-bank", "email": "test.iter333.bank@theexchangealliance.org", "name": "TEST Iter333 Bank",
     "card_access": {"cap_00": "view", "sys_admin_finance_bank": "edit", "sys_admin_finance_debt": "edit"}},
]
if sys.argv[1] == "make":
    h = bcrypt.hashpw(PIN.encode(), bcrypt.gensalt()).decode()
    for u in USERS:
        db.users.delete_many({"id": u["id"]})
        db.users.insert_one({**u, "role": "staff", "status": "active", "staff_permissions": [], "pin_hash": h, "must_change_password": False,
                             "created_at": "2026-11-09T00:00:00+00:00"})
    print("made")
else:
    print("removed", db.users.delete_many({"id": {"$in": [u["id"] for u in USERS]}}).deleted_count)
