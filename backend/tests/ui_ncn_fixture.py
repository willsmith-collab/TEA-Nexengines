"""Iter163 UI fixture: Z-TEST property + 2 Z-TEST residents + incident for the NCN panel. Usage: setup | teardown"""
import json
import os
import sys

import requests
from dotenv import load_dotenv
from pymongo import MongoClient

HERE = os.path.dirname(__file__)
load_dotenv(os.path.join(HERE, "..", ".env"))
load_dotenv(os.path.join(HERE, "..", "..", "frontend", ".env"))
BASE = os.environ["REACT_APP_BACKEND_URL"].rstrip("/") + "/api"
TAG = "Z-TEST-ncnui"
mdb = MongoClient(os.environ["MONGO_URL"])[os.environ["DB_NAME"]]


def setup():
    h = {"Authorization": "Bearer " + requests.post(f"{BASE}/auth/login", json={"email": "qa.sa@theexchangealliance.org", "password": "QaSuper2026!x"}, timeout=30).json()["token"]}
    p = requests.post(f"{BASE}/re/sanctuary/properties", headers=h, json={"property_name": f"{TAG} House", "total_beds": 2}, timeout=30).json()
    rids = [requests.post(f"{BASE}/re/residents", headers=h, json={"first_name": TAG, "last_name": n}, timeout=30).json()["id"] for n in ("Alpha", "Bravo")]
    inc = requests.post(f"{BASE}/re/sanctuary/incidents", headers=h, timeout=30, json={
        "property_id": p["id"], "resident_ids": rids, "incident_date": "2026-01-12", "incident_type": "altercation",
        "description": f"{TAG} kitchen argument", "action_taken": "separated"}).json()
    print(json.dumps({"pid": p["id"], "rids": rids, "iid": inc["id"]}))


def teardown():
    rids = mdb.re_residents.distinct("id", {"first_name": TAG})
    pids = mdb.re_properties.distinct("id", {"name": {"$regex": f"^{TAG}"}})
    print("inc", mdb.re_incidents.delete_many({"property_id": {"$in": pids}}).deleted_count)
    mdb.sms_message_logs.delete_many({"category": "incident", "message_preview": {"$regex": TAG}})
    for coll in ("fin_penalties", "fin_transactions", "re_phase_history", "re_intake", "re_participant_state", "re_room_assignments"):
        print(coll, mdb[coll].delete_many({"resident_id": {"$in": rids}}).deleted_count)
    print("res", mdb.re_residents.delete_many({"id": {"$in": rids}}).deleted_count)
    print("prop", mdb.re_properties.delete_many({"id": {"$in": pids}}).deleted_count)


if __name__ == "__main__":
    {"setup": setup, "teardown": teardown}[sys.argv[1]]()
