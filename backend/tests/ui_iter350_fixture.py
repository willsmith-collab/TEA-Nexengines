# Iter 350 UI fixture: `python3 ui_iter350_fixture.py make|rm` creates/removes TEST_NCN QA350 resident (555 phone), TEST vendor, presence row.
import sys
import time
sys.path.insert(0, "/app/backend")
from dotenv import load_dotenv
load_dotenv("/app/backend/.env")
from pymongo import MongoClient
from resident_engine.common import encrypt

env = dict(l.strip().split("=", 1) for l in open("/app/backend/.env") if "=" in l)
db = MongoClient(env["MONGO_URL"].strip('"'))[env["DB_NAME"].strip('"')]
R, V = "7e57ead0-0000-4000-8000-00000000a350", "7e57ead0-0000-4000-8000-0000000v0350"
ts = "2026-01-01T00:00:00+00:00"
if sys.argv[1] == "make":
    db.re_residents.update_one({"id": R}, {"$set": {"id": R, "first_name": "TEST_NCN", "last_name": "QA350", "status": "active", "current_phase": "I",
                               "intake_date": "2026-01-01", "intake_status": "not_started", "fin_employed": True, "government_ids": {}, "history": [],
                               "mobile_phone_enc": encrypt("843-555-0188"), "created_at": ts, "updated_at": ts}}, upsert=True)
    db.fin_vendors.update_one({"id": V}, {"$set": {"id": V, "name": "TEST_Vendor QA350", "status": "active", "active": True, "type": "labor", "bill_rate": 20, "pay_rate": 15, "created_at": ts, "updated_at": ts}}, upsert=True)
    db.sys_presence.update_one({"key": f"resident:{R}"}, {"$set": {"last_seen": time.time() - 5 * 3600, "page": "/portal/resident"}}, upsert=True)
    print("made")
else:
    invs = [i["id"] for i in db.fin_invoices.find({"vendor_id": V}, {"id": 1})]
    db.fin_invoice_lines.delete_many({"invoice_id": {"$in": invs}})
    db.fin_invoices.delete_many({"id": {"$in": invs}})
    for c in db.list_collection_names():
        if c.startswith("fin_") or c.startswith("sms_"):
            n = db[c].delete_many({"$or": [{"resident_id": R}, {"recipient_user_id": R}]}).deleted_count
            if n:
                print(c, n)
    db.sys_presence.delete_many({"key": f"resident:{R}"})
    db.re_residents.delete_one({"id": R})
    db.fin_vendors.delete_one({"id": V})
    print("removed")
