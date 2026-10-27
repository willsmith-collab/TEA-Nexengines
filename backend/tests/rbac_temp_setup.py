# Temp RBAC fixture for Resident Actions folder: `python rbac_temp_setup.py up|down`
import sys
import os
import requests
import bcrypt
from pymongo import MongoClient

BASE = [l.split("=", 1)[1].strip() for l in open("/app/frontend/.env") if l.startswith("REACT_APP_BACKEND_URL=")][0].rstrip("/")
db = MongoClient("mongodb://localhost:27017")["test_database"]
UID, EMAIL, PIN, TITLE = "test-ra-staff-0001", "test.ra.staff@example.com", "135790", "TEST_RA Penalties Only"


def sa():
    t = requests.post(f"{BASE}/api/auth/sign-in", json={"identifier": "qa.sa@theexchangealliance.org", "pin": "246810"}).json()["token"]
    return {"Authorization": f"Bearer {t}"}


if sys.argv[1] == "up":
    h = sa()
    r = requests.post(f"{BASE}/api/roles", json={"title": TITLE, "audience": "staff", "cards": ["cap_fin_04"]}, headers=h)
    print("role", r.status_code, r.text[:200])
    rid = r.json()["id"]
    db.users.update_one({"id": UID}, {"$set": {"id": UID, "email": EMAIL, "name": "TEST RA Staff", "role": "staff", "status": "active",
                         "staff_permissions": [], "pin_hash": bcrypt.hashpw(PIN.encode(), bcrypt.gensalt()).decode(), "created_at": "2026-10-27T00:00:00+00:00"}}, upsert=True)
    a = requests.post(f"{BASE}/api/roles/{rid}/assign", json={"member_ids": [UID]}, headers=h)
    print("assign", a.status_code, a.text)
    s = requests.post(f"{BASE}/api/auth/sign-in", json={"identifier": EMAIL, "pin": PIN})
    print("signin", s.status_code)
    me = requests.get(f"{BASE}/api/auth/me", headers={"Authorization": f"Bearer {s.json()['token']}"}).json()
    print("visible_cards", me.get("visible_cards"), "role", me.get("role"))
    m = requests.get(f"{BASE}/api/nex-os/capability-metrics", headers={"Authorization": f"Bearer {s.json()['token']}"})
    print("staff metrics", m.status_code)
else:
    h = sa()
    for r in db.sys_roles.find({"title": TITLE}):
        print("del role", requests.delete(f"{BASE}/api/roles/{r['id']}", headers=h).status_code)
    print("del user", db.users.delete_many({"id": UID}).deleted_count)
    print("del layout", db.nex_user_layouts.delete_many({"user_id": UID}).deleted_count)
