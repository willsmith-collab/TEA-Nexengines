"""Helper: seed / cleanup QA- test briefs for frontend E2E."""
import sys
import uuid

import requests
from dotenv import dotenv_values

BASE = dotenv_values("/app/frontend/.env")["REACT_APP_BACKEND_URL"].rstrip("/")
API = f"{BASE}/api"
EMAIL = "william@nexengines.com"
PASSWORD = "qz4CDXZirHsKDuMM9mHoLg"


def token():
    r = requests.post(f"{API}/auth/login", json={"email": EMAIL, "password": PASSWORD}, timeout=30)
    r.raise_for_status()
    return r.json()["token"]


def seed(n=5):
    ids = []
    for i in range(n):
        payload = {
            "business_name": f"QA-UI-Lead-{i}-{uuid.uuid4().hex[:4]}",
            "industry": "QAIndustry",
            "team_size": "1-5",
            "comms_tools": ["email"],
            "bottleneck": "manual data entry",
            "timeline": "asap",
            "full_name": f"QA Contact {i}",
            "email": f"qa-ui-{uuid.uuid4().hex[:6]}@test.example",
        }
        r = requests.post(f"{API}/friction-audit", json=payload, timeout=60)
        r.raise_for_status()
        ids.append(r.json()["id"])
    print("\n".join(ids))


def cleanup():
    t = token()
    h = {"Authorization": f"Bearer {t}"}
    r = requests.get(f"{API}/admin/briefs?include_archived=true", headers=h, timeout=30)
    r.raise_for_status()
    removed = 0
    for it in r.json()["items"]:
        if str(it.get("business_name", "")).startswith("QA-"):
            requests.delete(f"{API}/admin/briefs/{it['id']}", headers=h, timeout=30)
            removed += 1
    print(f"cleaned {removed}")


if __name__ == "__main__":
    if sys.argv[1] == "seed":
        seed(int(sys.argv[2]) if len(sys.argv) > 2 else 5)
    else:
        cleanup()
