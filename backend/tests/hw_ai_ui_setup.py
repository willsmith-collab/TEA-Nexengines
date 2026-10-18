"""Helper for UI test of AI review: create TEST resident + Inner Strength assignment (setup) or delete it (cleanup <rid>)."""
import json
import os
import sys
from datetime import datetime, timedelta, timezone

import requests

API = os.environ["REACT_APP_BACKEND_URL"].rstrip("/") + "/api"
tok = requests.post(f"{API}/auth/login", json={"email": "qa.sa@theexchangealliance.org", "password": "QaSuper2026!x"}, timeout=30).json()["token"]
H = {"Authorization": f"Bearer {tok}"}
if sys.argv[1] == "cleanup":
    from pymongo import MongoClient  # no DELETE /re/residents endpoint (405) -> purge via Mongo
    env = dict(line.strip().split("=", 1) for line in open("/app/backend/.env") if "=" in line)
    db = MongoClient(env["MONGO_URL"].strip('"'))[env["DB_NAME"].strip('"')]
    for c in db.list_collection_names():
        db[c].delete_many({"resident_id": sys.argv[2]})
    print(db.re_residents.delete_one({"id": sys.argv[2], "first_name": "TEST_AiUi"}).deleted_count)
    sys.exit()
intake = (datetime.now(timezone.utc).date() - timedelta(days=22)).isoformat()
r = requests.post(f"{API}/re/residents", headers=H, json={"first_name": "TEST_AiUi", "last_name": "QA", "intake_date": intake, "current_phase": "I"}, timeout=30)
res = r.json().get("resident") or r.json()
a = requests.post(f"{API}/re/residents/{res['id']}/pillar-assignments", headers=H, json={"pillar_id": "PILLAR_1_INNER"}, timeout=120).json()["assignment"]
print(json.dumps({"rid": res["id"], "aid": a["id"], "opt": a["node_snapshot"]["options"][0]["id"], "token": tok}))
