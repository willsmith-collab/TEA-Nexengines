"""Setup/teardown temp Z-TEST resident for UI testing of loans + correct-split. Usage: python ui_loan_fixture.py setup|teardown"""
import os
import sys
from datetime import date, timedelta

import pymongo
import requests

API = os.environ["REACT_APP_BACKEND_URL"].rstrip("/") + "/api"
mdb = pymongo.MongoClient(os.environ["MONGO_URL"])[os.environ["DB_NAME"]]
RID = "ztest-ui-loanqa"

if sys.argv[1] == "setup":
    tok = requests.post(f"{API}/auth/login", json={"email": "qa.sa@theexchangealliance.org", "password": "QaSuper2026!x"}).json()["token"]
    h = {"Authorization": f"Bearer {tok}"}
    mdb.re_residents.delete_many({"id": RID})
    mdb.re_residents.insert_one({"id": RID, "first_name": "Z-TEST", "last_name": "UILoan", "status": "active",
                                 "intake_date": (date.today() - timedelta(days=20)).isoformat(), "created_at": date.today().isoformat()})
    pc = requests.post(f"{API}/fin/paychecks", headers=h, json={"resident_id": RID, "pay_period_start": "2026-01-01", "pay_period_end": "2026-01-07",
                       "employer": "TEST Co", "gross_amount": 100, "split": {"tithe": 10, "rent": 40, "case_management": 10, "savings": 20, "checking": 20}}).json()
    print(requests.patch(f"{API}/fin/paychecks/{pc['id']}/verify", headers=h).json()["status"], pc["id"])
    c = requests.post(f"{API}/re/checkins", headers=h, json={"resident_id": RID, "checkin_date": date.today().isoformat()}).json()
    print("checkin", c.get("id"), c.get("status"))
else:
    for coll in ("fin_transactions", "fin_paychecks", "re_checkins", "re_checkin_answers", "fin_session_payouts"):
        print(coll, mdb[coll].delete_many({"resident_id": RID}).deleted_count)
    print("res", mdb.re_residents.delete_many({"id": RID}).deleted_count)
