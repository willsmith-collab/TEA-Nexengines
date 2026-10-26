# Concurrency probe: parallel week-board GETs must not double-post weekly LOC lines (run manually)
import os
import concurrent.futures as cf
import requests
import asyncio
from motor.motor_asyncio import AsyncIOMotorClient
from dotenv import load_dotenv

load_dotenv("/app/backend/.env")
BASE = os.environ["REACT_APP_BACKEND_URL"].rstrip("/")
RID = "1cfca123-2931-4e58-aa8c-b5077754e48f"
s = requests.Session()
r = s.post(f"{BASE}/api/auth/sign-in", json={"identifier": "qa.sa@theexchangealliance.org", "pin": "246810"})
tok = r.json().get("token") or r.json().get("access_token")
if tok:
    s.headers["Authorization"] = f"Bearer {tok}"


def get(_):
    return s.get(f"{BASE}/api/fin/flow/dues/{RID}").json()["line_of_credit"]


with cf.ThreadPoolExecutor(8) as ex:
    print("parallel LOC:", set(ex.map(get, range(8))))
print("after LOC:", get(0), "balances loan:", s.get(f"{BASE}/api/fin/residents/{RID}/balances").json().get("balances", {}).get("loan"))


async def main():
    db = AsyncIOMotorClient(os.environ["MONGO_URL"])[os.environ["DB_NAME"]]
    from collections import Counter
    c = Counter()
    async for t in db.fin_transactions.find({"resident_id": RID, "reference_type": "week_loc", "voided": {"$ne": True}, "void_of": None}, {"_id": 0}):
        c[(t["week_loc_week"], t["week_loc_kind"], t["direction"])] += 1
    print("dupes:", {k: v for k, v in c.items() if v > 1})
    print("active week_loc rows:", sum(c.values()))
    print("collections:", [n for n in await db.list_collection_names() if "trans" in n])

asyncio.run(main())
