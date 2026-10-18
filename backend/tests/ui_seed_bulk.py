# UI seed/cleanup helper for iteration 121 bulk bar tests (Z-WILL). Usage: python tests/ui_seed_bulk.py seed|clean
import json
import os
import sys
import uuid

import requests
from dotenv import load_dotenv
from pymongo import MongoClient

load_dotenv("/app/frontend/.env")
load_dotenv("/app/backend/.env")
B = os.environ["REACT_APP_BACKEND_URL"].rstrip("/") + "/api"
RID = "a142a15d-3913-4c9c-820c-ed389613c8d9"
db = MongoClient(os.environ["MONGO_URL"])[os.environ["DB_NAME"]]
tok = requests.post(f"{B}/auth/login", json={"email": "qa.sa@theexchangealliance.org", "password": "QaSuper2026!x"}).json()
tok = tok.get("token") or tok.get("access_token")
H = {"Authorization": f"Bearer {tok}"}

if sys.argv[1] == "seed":
    out = {"token": tok, "tx": [], "exp": [], "sav": []}
    for a in (3, 4, 5):
        r = requests.post(f"{B}/fin/transactions", headers=H, json={"resident_id": RID, "type": "deposit", "bucket": "checking", "amount": a,
                                                                     "direction": "credit", "description": f"TEST_ui_{uuid.uuid4().hex[:4]}"})
        out["tx"].append(r.json()["id"])
    for _ in range(2):
        xid = str(uuid.uuid4())
        db.fin_resident_expenses.insert_one({"id": xid, "resident_id": RID, "amount": 2.5, "category": "food", "note": "TEST_ui_exp",
                                             "spent_on": "2026-01-10", "source": "life_pass_app", "created_at": "2026-01-10T00:00:00+00:00"})
        out["exp"].append(xid)
    for _ in range(2):
        r = requests.post(f"{B}/fin/savings/requests", headers=H, json={"resident_id": RID, "request_type": "withdrawal", "amount": 1, "reason": "TEST_ui_sav"})
        if r.status_code != 201:
            r = requests.post(f"{B}/fin/savings/requests", headers=H, json={"resident_id": RID, "request_type": "emergency", "amount": 1, "reason": "TEST_ui_sav"})
        out["sav"].append(r.json()["id"])
    out["balances"] = requests.get(f"{B}/fin/residents/{RID}/balances", headers=H).json()["balances"]
    print(json.dumps(out))
else:
    sav = [s["id"] for s in db.fin_savings_requests.find({"resident_id": RID, "reason": {"$regex": "^TEST_"}})]
    print("tx", db.fin_transactions.delete_many({"resident_id": RID, "$or": [{"description": {"$regex": "^TEST_"}}, {"reference_id": {"$in": sav}}]}).deleted_count)
    print("sav", db.fin_savings_requests.delete_many({"id": {"$in": sav}}).deleted_count)
    print("exp", db.fin_resident_expenses.delete_many({"resident_id": RID, "note": {"$regex": "^TEST_"}}).deleted_count)
    print("log", db.sys_deletion_log.delete_many({"kind": {"$regex": "^fin_row_"}, "row.resident_id": RID,
                                                  "$or": [{"row.description": {"$regex": "^TEST_"}}, {"row.reason": {"$regex": "^TEST_"}}, {"row.note": {"$regex": "^TEST_"}}]}).deleted_count)
    print("bal", requests.get(f"{B}/fin/residents/{RID}/balances", headers=H).json()["balances"])
