"""iteration_151 cleanup: remove Sit-Down Session test check-ins (and payouts/answers) for Z-Andrew and Z-Heather."""
from pymongo import MongoClient
env = dict(l.strip().split("=", 1) for l in open("/app/backend/.env") if "=" in l and not l.startswith("#"))
db = MongoClient(env["MONGO_URL"].strip('"'))[env["DB_NAME"].strip('"')]
for rid in ["deca1816-c1e9-46b7-8105-fec506831842", "988b98c4-307f-495f-bda3-7bdfd2fc0680"]:
    ck = [c["id"] for c in db.re_checkins.find({"resident_id": rid}, {"id": 1})]
    po = [p["id"] for p in db.fin_session_payouts.find({"$or": [{"checkin_id": {"$in": ck}}, {"resident_ids": rid, "source": "weekly_checkin"}]}, {"id": 1})]
    db.fin_transactions.delete_many({"reference_id": {"$in": po}})
    db.fin_session_payouts.delete_many({"id": {"$in": po}})
    db.re_checkin_answers.delete_many({"checkin_id": {"$in": ck}})
    db.re_checkins.delete_many({"resident_id": rid})
    print("cleaned", rid, ck, po)
