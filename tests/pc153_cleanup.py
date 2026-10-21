"""iteration_153 cleanup: remove QA staff-logged session paychecks (+ their ledger rows) and session check-ins for Z-Andrew."""
from pymongo import MongoClient
env = dict(l.strip().split("=", 1) for l in open("/app/backend/.env") if "=" in l and not l.startswith("#"))
db = MongoClient(env["MONGO_URL"].strip('"'))[env["DB_NAME"].strip('"')]
RID = "deca1816-c1e9-46b7-8105-fec506831842"
pcs = [p["id"] for p in db.fin_paychecks.find({"resident_id": RID, "employer": "QA Test Employer"}, {"id": 1})]
print("txns", db.fin_transactions.delete_many({"reference_id": {"$in": pcs}}).deleted_count)
print("paychecks", db.fin_paychecks.delete_many({"id": {"$in": pcs}}).deleted_count)
ck = [c["id"] for c in db.re_checkins.find({"resident_id": RID}, {"id": 1})]
db.re_checkin_answers.delete_many({"checkin_id": {"$in": ck}})
print("checkins", db.re_checkins.delete_many({"resident_id": RID}).deleted_count)
