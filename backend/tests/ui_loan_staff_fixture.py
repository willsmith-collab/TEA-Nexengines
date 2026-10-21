"""Iter160: temp Z-TEST resident + non-SA staff (case_manager [+manage_loans]) for UI testing LoanOnly. Usage: setup|perms <list>|teardown"""
import json
import os
import sys
from datetime import date, timedelta

import pymongo
import requests

API = os.environ["REACT_APP_BACKEND_URL"].rstrip("/") + "/api"
mdb = pymongo.MongoClient(os.environ["MONGO_URL"])[os.environ["DB_NAME"]]
RID = "ztest-ui-loanstaff"
EMAIL = "test_loans_ui_staff@example.com"
PW = "StaffLoanQa2026!x"

if sys.argv[1] == "setup":
    tok = requests.post(f"{API}/auth/login", json={"email": "qa.sa@theexchangealliance.org", "password": "QaSuper2026!x"}).json()["token"]
    h = {"Authorization": f"Bearer {tok}"}
    mdb.users.delete_many({"email": EMAIL})
    d = requests.post(f"{API}/console/users", headers=h, json={"name": "TEST LoanStaff", "email": EMAIL, "role": "staff",
                      "staff_permissions": ["case_manager", "manage_loans"], "send_email": False}).json()
    lt = requests.post(f"{API}/auth/login", json={"email": EMAIL, "password": d["temporary_password"]}).json()
    cp = requests.post(f"{API}/auth/change-password", headers={"Authorization": f"Bearer {lt['token']}"},
                       json={"current_password": d["temporary_password"], "new_password": PW})
    print("chpw", cp.status_code)
    uid = lt["user"]["id"]
    mdb.re_residents.delete_many({"id": RID})
    mdb.re_residents.insert_one({"id": RID, "first_name": "Z-TEST", "last_name": "UILoanStaff", "status": "active", "case_manager_id": uid,
                                 "intake_date": (date.today() - timedelta(days=20)).isoformat(), "created_at": date.today().isoformat()})
    pc = requests.post(f"{API}/fin/paychecks", headers=h, json={"resident_id": RID, "pay_period_start": "2026-01-01", "pay_period_end": "2026-01-07",
                       "employer": "TEST Co", "gross_amount": 100, "split": {"tithe": 10, "rent": 40, "case_management": 10, "savings": 20, "checking": 20}}).json()
    print("verified", requests.patch(f"{API}/fin/paychecks/{pc['id']}/verify", headers=h).json()["status"], pc["id"])
    # flagged paycheck with ledger_already_posted (legacy-like) to check fix (1)
    pc2 = requests.post(f"{API}/fin/paychecks", headers=h, json={"resident_id": RID, "pay_period_start": "2026-01-08", "pay_period_end": "2026-01-14",
                        "employer": "TEST Flag Co", "gross_amount": 50, "split": {"tithe": 5, "rent": 20, "case_management": 5, "savings": 10, "checking": 10}}).json()
    mdb.fin_paychecks.update_one({"id": pc2["id"]}, {"$set": {"status": "flagged", "ledger_already_posted": True, "notes": "TEST flagged posted"}})
    print("flagged", pc2["id"])
    print(json.dumps({"uid": uid, "pc": pc["id"], "pc2": pc2["id"]}))
elif sys.argv[1] == "perms":
    print(mdb.users.update_one({"email": EMAIL}, {"$set": {"staff_permissions": sys.argv[2].split(",") if len(sys.argv) > 2 and sys.argv[2] else []}}).modified_count)
else:
    for coll in ("fin_transactions", "fin_paychecks", "re_checkins", "re_checkin_answers", "fin_session_payouts"):
        print(coll, mdb[coll].delete_many({"resident_id": RID}).deleted_count)
    print("res", mdb.re_residents.delete_many({"id": RID}).deleted_count)
    print("users", mdb.users.delete_many({"email": EMAIL}).deleted_count)
