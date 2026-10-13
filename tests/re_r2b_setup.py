"""Setup/cleanup helpers for R2B UI testing."""
import os, requests, sys
BASE = os.environ.get("REACT_APP_BACKEND_URL","https://dynamic-engine-1.preview.emergentagent.com").rstrip("/")

def login(email, password):
    r = requests.post(f"{BASE}/api/auth/login", json={"email":email,"password":password})
    r.raise_for_status()
    return r.json()["token"]

def h(tok): return {"Authorization": f"Bearer {tok}"}

def setup():
    tok = login("william@theexchangealliance.org","6847Wdcaj!")
    # Create 2 temp users
    for email, name in [("TESTSANUI_hm@example.com","TESTSANUI HM"),("TESTSANUI_cm@example.com","TESTSANUI CM")]:
        r = requests.post(f"{BASE}/api/admin/users", headers=h(tok), json={"email":email,"password":"SanUI#2026","name":name,"role":"admin"})
        print(email, r.status_code, r.text[:200])
    # Create 2 TESTSANUI residents
    r = requests.post(f"{BASE}/api/re/residents", headers=h(tok), json={"first_name":"TESTSANUI","last_name":"QaResident"})
    print("resident:", r.status_code, r.text[:200])
    r2 = requests.post(f"{BASE}/api/re/residents", headers=h(tok), json={"first_name":"TESTSANUI2","last_name":"QaResident"})
    print("resident2:", r2.status_code, r2.text[:200])

def cleanup():
    """Delete all TESTSANUI data via mongo."""
    import pymongo
    mongo_url = os.environ.get("MONGO_URL") or open("/app/backend/.env").read().split("MONGO_URL=")[1].split("\n")[0].strip('"')
    db_name = open("/app/backend/.env").read().split("DB_NAME=")[1].split("\n")[0].strip('"')
    client = pymongo.MongoClient(mongo_url)
    db = client[db_name]
    # resident ids
    rids = [r["id"] for r in db.re_residents.find({"first_name":{"$regex":"^TESTSANUI"}})]
    pids = [r["id"] for r in db.re_properties.find({"property_name":{"$regex":"TESTSANUI"}})]
    print("residents:", rids, "props:", pids)
    for coll, filt in [
        ("re_properties", {"property_name":{"$regex":"TESTSANUI"}}),
        ("re_room_assignments", {"$or":[{"property_id":{"$in":pids}}, {"resident_id":{"$in":rids}}]}),
        ("re_incidents", {"$or":[{"property_id":{"$in":pids}}, {"resident_ids":{"$in":rids}}]}),
        ("re_residents", {"first_name":{"$regex":"^TESTSANUI"}}),
        ("re_intake", {"resident_id":{"$in":rids}}),
        ("re_phase_history", {"resident_id":{"$in":rids}}),
        ("re_participant_state", {"resident_id":{"$in":rids}}),
        ("sms_message_logs", {"category":"incident","message_preview":{"$regex":"TESTSANUI"}}),
        ("users", {"email":{"$regex":"TESTSANUI"}}),
    ]:
        res = db[coll].delete_many(filt)
        print(f"  {coll}: deleted {res.deleted_count}")

if __name__=="__main__":
    (setup if sys.argv[1]=="setup" else cleanup)()
