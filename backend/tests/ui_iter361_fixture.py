# UI fixture for iteration 361: make/rm a TEST_ staff + TEST_ vendor used by the People board UI test
import json
import sys

import requests
from dotenv import dotenv_values
from pymongo import MongoClient

FE, BE = dotenv_values("/app/frontend/.env"), dotenv_values("/app/backend/.env")
API = FE["REACT_APP_BACKEND_URL"].rstrip("/") + "/api"
db = MongoClient(BE["MONGO_URL"])[BE["DB_NAME"]]
STATE = "/tmp/ui361.json"


def make():
    tok = requests.post(f"{API}/auth/sign-in", json={"identifier": "qa.sa@theexchangealliance.org", "pin": "246810"}).json()["token"]
    h = {"Authorization": f"Bearer {tok}", "Origin": API[:-4]}
    s = requests.post(f"{API}/console/users", headers=h, json={"name": "TEST_UiStaff Longname Person", "email": "test.uistaff361@example.com", "role": "staff",
                                                              "mobile_phone_number": "+18435550195", "send_email": False}).json()
    v = requests.post(f"{API}/cv/admin/vendors", headers=h, json={"name": "TEST_UiVendor Person", "company": "TEST UI Co", "phone": "+18435550196",
                                                                 "email": "test.uivendor361@example.com", "pin": "246135", "pin_confirm": "246135", "portal_url": API[:-4]}).json()
    out = {"token": tok, "staff": s["user"]["id"], "vendor": v["id"]}
    json.dump(out, open(STATE, "w"))
    print(json.dumps(out))


def rm():
    st = json.load(open(STATE))
    for u in db.users.find({"$or": [{"id": st["staff"]}, {"linked_accounts.id": {"$in": [st["staff"], st["vendor"]]}}]}, {"_id": 0, "id": 1, "name": 1}):
        print("rm user", u); db.users.delete_one({"id": u["id"]})
    for p in db.par_partners.find({"linked_accounts.id": {"$in": [st["staff"], st["vendor"]]}}, {"_id": 0, "id": 1}):
        print("rm partner", p); db.par_partners.delete_one({"id": p["id"]}); db.users.delete_one({"id": f"par-{p['id']}"}); db.par_invite_tokens.delete_many({"partner_id": p["id"]})
    for r in db.re_residents.find({"linked_accounts.id": {"$in": [st["staff"], st["vendor"]]}}, {"_id": 0, "id": 1}):
        print("rm resident", r); db.re_residents.delete_one({"id": r["id"]})
    db.cv_vendors.delete_one({"id": st["vendor"]}); db.users.delete_one({"id": f"cv-{st['vendor']}"})
    print("done")


if __name__ == "__main__":
    make() if sys.argv[1] == "make" else rm()
