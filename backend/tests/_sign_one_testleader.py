# Helper: sign one pending doc for TEST_Leader QA via the resident portal API (setup for UI replace test). Prints qid + portal token.
import os
import requests

BASE = os.environ["REACT_APP_BACKEND_URL"].rstrip("/")
RID = "7e57ead0-0000-4000-8000-00000000a001"
t = requests.post(f"{BASE}/api/auth/sign-in", json={"identifier": "qa.sa@theexchangealliance.org", "pin": "246810"}, timeout=30).json()["token"]
token = requests.post(f"{BASE}/api/re/residents/{RID}/portal-token", headers={"Authorization": f"Bearer {t}"}, timeout=30).json()["token"]
docs = requests.get(f"{BASE}/api/docs/resident", params={"token": token}, timeout=30).json()["documents"]
for q in [x for x in docs if x["status"] == "pending" and "Media" in x["title"]] + [x for x in docs if x["status"] == "pending"]:
    form = requests.get(f"{BASE}/api/docs/resident/{q['id']}/form", params={"token": token}, timeout=30).json()
    fills = {f["id"]: "TEST_fill" for f in form.get("fields", []) if f.get("editable")}
    r = requests.post(f"{BASE}/api/docs/resident/{q['id']}/sign", params={"token": token}, json={"typed_name": "TEST_Leader QA", "agree": True, "fills": fills}, timeout=60)
    if r.status_code == 200:
        print("QID", q["id"], q["title"])
        break
print("TOKEN", token)
