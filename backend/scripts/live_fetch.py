import os, sys, json
import dotenv, httpx
from bson import json_util
dotenv.load_dotenv("/app/backend/.env")
LIVE = "https://" + os.environ["LIVE_APP_URL"].strip().rstrip(".")
c = httpx.Client(timeout=120)
tok = c.post(f"{LIVE}/api/auth/sign-in", json={"identifier": os.environ["LIVE_SYNC_EMAIL"], "pin": os.environ["LIVE_SYNC_PIN"]}).json()["token"]
H = {"Authorization": f"Bearer {tok}"}
os.makedirs("/tmp/live", exist_ok=True)
for name in sys.argv[1:]:
    out, skip = [], 0
    while True:
        r = c.get(f"{LIVE}/api/admin/data-sync/export/{name}", params={"skip": skip, "limit": 2000}, headers=H)
        r.raise_for_status()
        docs = json_util.loads(r.text)["docs"]
        out += docs
        if len(docs) < 2000:
            break
        skip += 2000
    open(f"/tmp/live/{name}.json", "w").write(json_util.dumps(out))
    print(name, len(out))
