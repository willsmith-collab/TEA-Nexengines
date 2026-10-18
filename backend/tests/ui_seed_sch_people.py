"""UI seed for scheduler people filter: `python tests/ui_seed_sch_people.py seed|clean`. Events Oct 20-22 2026, tag TEST_UIPF."""
import asyncio
import json
import os
import sys

import requests
from dotenv import load_dotenv
from motor.motor_asyncio import AsyncIOMotorClient

HERE = os.path.dirname(__file__)
load_dotenv(os.path.join(HERE, "..", ".env"))
load_dotenv(os.path.join(HERE, "..", "..", "frontend", ".env"))
API = f"{os.environ['REACT_APP_BACKEND_URL'].rstrip('/')}/api"
TAG = "TEST_UIPF"
ZWILL = "a142a15d-3913-4c9c-820c-ed389613c8d9"

r = requests.post(f"{API}/auth/login", json={"email": "qa.sa@theexchangealliance.org", "password": "QaSuper2026!x"}, timeout=30).json()
H = {"Authorization": f"Bearer {r['token']}"}
ME = r["user"]["id"]

if sys.argv[1] == "seed":
    staff = requests.get(f"{API}/sch/meta", headers=H, timeout=30).json()["staff"]
    other = next(s for s in staff if s["id"] != ME and "heather" in (s["name"] or "").lower()) if any("heather" in (s["name"] or "").lower() for s in staff) else next(s for s in staff if s["id"] != ME)
    for key, day, sids, rids in (("Mine", "20", [ME], []), ("Other", "21", [other["id"]], []), ("Res", "22", [], [ZWILL]), ("Nobody", "23", [], [])):
        b = {"title": f"{TAG} {key}", "event_type": "case_management", "start_time": f"2026-10-{day}T15:00:00Z", "end_time": f"2026-10-{day}T16:00:00Z",
             "assigned_staff_ids": sids, "assigned_resident_ids": rids, "override": True, "confirm_warnings": True}
        x = requests.post(f"{API}/sch/events", json=b, headers=H, timeout=30)
        assert x.status_code == 201, x.text
    for sid, nm in ((ME, "MyTask"), (other["id"], "OtherTask")):
        requests.post(f"{API}/sch/tasks", json={"title": f"{TAG} {nm}", "date": "2026-10-20", "staff_ids": [sid]}, headers=H, timeout=30)
    print(json.dumps({"token": r["token"], "me": ME, "other": other["id"], "other_name": other["name"], "zwill": ZWILL}))
else:
    async def run():
        db = AsyncIOMotorClient(os.environ["MONGO_URL"])[os.environ["DB_NAME"]]
        a = await db.sch_events.delete_many({"title": {"$regex": f"^{TAG}"}})
        b = await db.sch_tasks.delete_many({"title": {"$regex": f"^{TAG}"}})
        print("deleted", a.deleted_count, b.deleted_count)
    asyncio.run(run())
