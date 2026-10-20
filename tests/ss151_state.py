"""iteration_151: list Z- residents and their check-ins (state helper for Sit-Down Session UI tests)."""
from pymongo import MongoClient
env = dict(l.strip().split("=", 1) for l in open("/app/backend/.env") if "=" in l and not l.startswith("#"))
db = MongoClient(env["MONGO_URL"].strip('"'))[env["DB_NAME"].strip('"')]
for r in db.re_residents.find({"first_name": {"$regex": "^Z-"}}, {"_id": 0, "id": 1, "first_name": 1, "last_name": 1, "status": 1}):
    cks = list(db.re_checkins.find({"resident_id": r["id"]}, {"_id": 0, "id": 1, "checkin_date": 1, "program_week": 1, "status": 1}))
    print(r["id"], r["first_name"], r["last_name"], r["status"], cks)
