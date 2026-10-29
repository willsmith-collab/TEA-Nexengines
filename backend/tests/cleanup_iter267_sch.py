# Cleanup: cancel + delete sch events created by QA SA for Adam Watts on 2026-10-30 (UI test iteration 267)
import os, requests, asyncio
from motor.motor_asyncio import AsyncIOMotorClient
from dotenv import load_dotenv
load_dotenv("/app/backend/.env")
BASE = os.environ["REACT_APP_BACKEND_URL"].rstrip("/")
ADAM = "0e9e9d5b-91cc-4368-bbed-c13d31f062bf"
t = requests.post(f"{BASE}/api/auth/sign-in", json={"identifier": "qa.sa@theexchangealliance.org", "pin": "246810"}).json()["token"]
H = {"Authorization": f"Bearer {t}"}


async def main():
    db = AsyncIOMotorClient(os.environ["MONGO_URL"])[os.environ["DB_NAME"]]
    rows = await db.sch_events.find({"assigned_resident_ids": ADAM, "start_time": {"$regex": "^2026-10-30"}, "event_type": "case_management"}, {"_id": 0, "id": 1, "start_time": 1, "end_time": 1, "created_at": 1}).to_list(50)
    print(rows)
    for e in rows:
        print(e["id"], requests.post(f"{BASE}/api/sch/events/{e['id']}/cancel", headers=H, json={"reason": "test cleanup"}).status_code)
        await db.sch_events.delete_one({"id": e["id"]})
asyncio.run(main())
