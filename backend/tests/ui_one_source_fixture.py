# UI fixture for Access Matrix one-source test: `make` creates TEST_ staff + partner, `rm` deletes them
import json
import sys

import requests
from dotenv import dotenv_values
from pymongo import MongoClient

FE, BE = dotenv_values("/app/frontend/.env"), dotenv_values("/app/backend/.env")
API = FE["REACT_APP_BACKEND_URL"].rstrip("/") + "/api"
db = MongoClient(BE["MONGO_URL"])[BE["DB_NAME"]]
STATE = "/tmp/ui_one_source.json"
tok = requests.post(f"{API}/auth/sign-in", json={"identifier": "qa.sa@theexchangealliance.org", "pin": "246810"}).json()["token"]
H = {"Authorization": f"Bearer {tok}"}
if sys.argv[1] == "make":
    u = requests.post(f"{API}/console/users", headers=H, json={"name": "TEST_UI OneSrc Staff", "email": "test_ui_onesrc@test.local", "role": "staff",
                                                               "staff_permissions": ["case_manager"], "send_email": False}).json()["user"]["id"]
    requests.put(f"{API}/access/person/staff/{u}", headers=H, json={"card_access": {"cap_00": "view"}})
    p = requests.post(f"{API}/console/partners", headers=H, json={"first_name": "TEST_UI", "last_name": "OneSrcPartner", "email": "test_ui_onesrc_p@test.local",
                                                                  "type": "volunteer_mentor"}).json()["partner"]["id"]
    json.dump({"staff": u, "partner": p, "token": tok}, open(STATE, "w"))
    print(json.dumps({"staff": u, "partner": p, "token": tok}))
else:
    s = json.load(open(STATE))
    requests.delete(f"{API}/console/users/{s['staff']}", headers=H)
    db.users.delete_many({"id": {"$in": [s["staff"], f"par-{s['partner']}"]}})
    db.par_partners.delete_one({"id": s["partner"]})
    db.par_permissions.delete_many({"partner_id": s["partner"]})
    db.par_invite_tokens.delete_many({"partner_id": s["partner"]})
    db.sys_console_audit.delete_many({"target_id": {"$in": [s["staff"], s["partner"]]}})
    r = db.sys_roles.delete_many({"title": {"$regex": "^TEST_UI"}, "created_by.name": {"$exists": True}})
    print("cleaned", r.deleted_count)
