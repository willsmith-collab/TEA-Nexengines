# Helper for UI testing: `setup` creates TEST_Warn resident + warning + portal token; `enforce` moves deadline past & runs enforce; `rm <rid>` cleans
import asyncio, json, os, sys, time, uuid
from datetime import datetime, timedelta, timezone
from dotenv import load_dotenv
load_dotenv("/app/backend/.env")
sys.path.insert(0, "/app/backend")
import requests
from pymongo import MongoClient
from motor.motor_asyncio import AsyncIOMotorClient
mongo = MongoClient(os.environ["MONGO_URL"])[os.environ["DB_NAME"]]
API = "https://dynamic-engine-1.preview.emergentagent.com/api"
ET = __import__("zoneinfo").ZoneInfo("America/New_York")


def run(fn):
    async def go():
        return await fn(AsyncIOMotorClient(os.environ["MONGO_URL"])[os.environ["DB_NAME"]])
    return asyncio.run(go())


cmd = sys.argv[1]
if cmd == "setup":
    from resident_engine.common import encrypt
    from resident_engine.portal import issue_token
    rid = f"test-warn-ui-{uuid.uuid4().hex[:8]}"
    now = datetime.now(timezone.utc).isoformat()
    mongo.re_residents.insert_one({"id": rid, "first_name": "TEST_Warn", "last_name": "UI", "status": "active", "intake_date": "2026-01-01",
                                   "created_at": now, "welcome_seen_at": now, "mobile_phone_enc": encrypt("+18435550195")})
    mongo.c2c_baseline_records.insert_one({"id": f"test-bl-{rid}", "resident_id": rid, "completed_at": now, "superseded_at": None})
    h = {"Authorization": "Bearer " + requests.post(f"{API}/auth/sign-in", json={"identifier": "qa.sa@theexchangealliance.org", "pin": "246810"}).json()["token"]}
    dl = (datetime.now(ET).date() + timedelta(days=3)).isoformat()
    r = requests.post(f"{API}/fin/penalties/c2c/warn", headers=h, json={"resident_ids": [rid], "deadline": dl})
    print(r.status_code, r.text[:200])
    time.sleep(3)
    tok = run(lambda db: issue_token(db, rid, {"id": "qa", "name": "QA"}))["token"]
    w = mongo.fin_c2c_warnings.find_one({"resident_id": rid, "status": "pending"})
    print(json.dumps({"rid": rid, "token": tok, "wid": w["id"], "red": w["red"], "green": w["green"]}))
elif cmd == "enforce":
    from finance_engine.c2c_warn import enforce
    rid = sys.argv[2]
    mongo.fin_c2c_warnings.update_many({"resident_id": rid, "status": "pending"}, {"$set": {"deadline": (datetime.now(ET).date() - timedelta(days=1)).isoformat()}})
    print(run(lambda db: enforce(db, datetime.now(timezone.utc))))
    print(mongo.fin_c2c_warnings.find_one({"resident_id": rid}, {"_id": 0, "status": 1, "total": 1, "charged": 1}))
elif cmd == "rm":
    rid = sys.argv[2]
    time.sleep(2)
    n = 0
    for c in mongo.list_collection_names():
        if not c.startswith("system."):
            n += mongo[c].delete_many({"$or": [{"resident_id": rid}, {"recipient_user_id": rid}, {"person_id": rid}]}).deleted_count
    n += mongo.re_residents.delete_many({"id": rid}).deleted_count
    print("deleted", n)
