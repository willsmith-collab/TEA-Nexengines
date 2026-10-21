"""Iter161 UI fixture: Z-TEST resident with a verified paycheck, a program-fee breakdown row, 2 pending penalties, draft check-in.
Usage: python ui_pending_fixture.py setup|teardown"""
import json
import os
import sys
from datetime import date, timedelta

import pymongo
import requests

API = os.environ["REACT_APP_BACKEND_URL"].rstrip("/") + "/api"
mdb = pymongo.MongoClient(os.environ["MONGO_URL"])[os.environ["DB_NAME"]]
RID = "ztest-ui-pending"

if sys.argv[1] == "setup":
    tok = requests.post(f"{API}/auth/login", json={"email": "qa.sa@theexchangealliance.org", "password": "QaSuper2026!x"}).json()["token"]
    h = {"Authorization": f"Bearer {tok}"}
    mdb.re_residents.delete_many({"id": RID})
    mdb.re_residents.insert_one({"id": RID, "first_name": "Z-TEST", "last_name": "UIPending", "status": "active",
                                 "intake_date": (date.today() - timedelta(days=20)).isoformat(), "created_at": date.today().isoformat()})
    pc = requests.post(f"{API}/fin/paychecks", headers=h, json={"resident_id": RID, "pay_period_start": "2026-01-01", "pay_period_end": "2026-01-07",
                       "employer": "TEST Co", "gross_amount": 100, "split": {"tithe": 10, "rent": 40, "case_management": 10, "savings": 20, "checking": 20}}).json()
    requests.patch(f"{API}/fin/paychecks/{pc['id']}/verify", headers=h)
    mdb.fin_transactions.insert_one({"id": "TEST_feeui_1", "resident_id": RID, "type": "fee", "bucket": "program_fee", "amount": 31.25,
                                     "direction": "credit", "description": "$31.25 slice TEST UI fee", "voided": False, "created_by": {"name": "TEST"},
                                     "created_at": "2026-01-02T00:00:00+00:00", "excluded_from_balance": True, "exclusion_reason": "attribution_only"})
    pens = [requests.post(f"{API}/fin/penalties", headers=h, json={"resident_id": RID, "penalty_type": "restitution", "amount": a,
                          "reason": f"TEST UI pen {a}"}).json() for a in (40, 15)]
    c = requests.post(f"{API}/re/checkins", headers=h, json={"resident_id": RID, "checkin_date": date.today().isoformat()}).json()
    print(json.dumps({"pc": pc["id"], "p1": pens[0]["ledger_txn_id"], "p2": pens[1]["ledger_txn_id"], "pid1": pens[0]["id"],
                      "pid2": pens[1]["id"], "cid": c.get("id"), "status": c.get("status")}))
else:
    for coll in ("fin_transactions", "fin_paychecks", "re_checkins", "re_checkin_answers", "fin_session_payouts", "fin_penalties"):
        print(coll, mdb[coll].delete_many({"resident_id": RID}).deleted_count)
    print("res", mdb.re_residents.delete_many({"id": RID}).deleted_count)
