# UI fixture for people moves: `python ui_people_moves_fixture.py up|down`
import os, sys, uuid, json, bcrypt
from datetime import datetime, timezone
from pymongo import MongoClient
from dotenv import load_dotenv

load_dotenv("/app/backend/.env")
db = MongoClient(os.environ["MONGO_URL"])[os.environ["DB_NAME"]]
F = "/tmp/ui_people_moves.json"

if sys.argv[1] == "up":
    ts = datetime.now(timezone.utc).isoformat()
    s, p, r = str(uuid.uuid4()), str(uuid.uuid4()), str(uuid.uuid4())
    db.users.insert_one({"id": s, "email": "z-test-ui-staff@example.com", "name": "Z-TEST UiStaff", "role": "staff", "status": "active",
                         "password_hash": bcrypt.hashpw(b"ZtestPass123!", bcrypt.gensalt()).decode(), "staff_permissions": [], "created_at": ts})
    db.par_partners.insert_one({"id": p, "first_name": "Z-TEST", "last_name": "UiPartner", "email": "z-test-ui-partner@example.com", "phone": "",
                                "type": "volunteer_mentor", "status": "active", "organization": "", "created_at": ts, "updated_at": ts})
    db.re_residents.insert_one({"id": r, "first_name": "Z-TEST", "last_name": "UiResident", "email": None, "status": "active", "current_phase": "I",
                                "intake_date": ts[:10], "housing": {}, "intake_status": "not_started", "created_at": ts, "updated_at": ts})
    json.dump({"staff": s, "partner": p, "resident": r}, open(F, "w"))
    print(json.load(open(F)))
else:
    d = json.load(open(F))
    ids = list(d.values())
    for k in ("users", "par_partners", "re_residents"):
        linked = [x["id"] for doc in db[k].find({"id": {"$in": ids}}) for x in doc.get("linked_accounts") or []]
        ids += linked
    for k in ("users", "par_partners", "re_residents"):
        print(k, db[k].delete_many({"$or": [{"id": {"$in": ids}}, {"email": {"$regex": "^z-test-ui-"}}]}).deleted_count)
    print("audit", db.sys_audit.delete_many({"$or": [{"from.id": {"$in": ids}}, {"to.id": {"$in": ids}}]}).deleted_count)
