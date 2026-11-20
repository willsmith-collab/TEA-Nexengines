# UI setup for Ministry Work tests: `setup` creates temp resident + 2 assigned ministry invoices; `rm <rid> <iid,...>` cleans up
import os
import sys
import json
import uuid
import requests
from dotenv import load_dotenv
from pymongo import MongoClient

load_dotenv('/app/backend/.env')
load_dotenv('/app/frontend/.env')
API = os.environ['REACT_APP_BACKEND_URL'].rstrip('/') + "/api"
db = MongoClient(os.environ['MONGO_URL'])[os.environ['DB_NAME']]


def setup():
    tag = uuid.uuid4().hex[:6]
    rid = f"test-mw-ui-{tag}"
    db.re_residents.insert_one({"id": rid, "first_name": "TEST_Ministry", "last_name": f"UI{tag}", "status": "active", "intake_date": "2026-10-01", "created_at": "2026-10-01T00:00:00+00:00"})
    s = requests.Session()
    tok = s.post(f"{API}/auth/sign-in", json={"identifier": "qa.sa@theexchangealliance.org", "pin": "246810"}).json()
    s.headers["Authorization"] = f"Bearer {tok.get('token') or tok.get('access_token')}"
    vs = s.get(f"{API}/fin/vendors").json()
    vs = vs.get("vendors", vs) if isinstance(vs, dict) else vs
    vid = next(x for x in vs if x.get("type") != "landlord" and not x.get("archived"))["id"]
    out = {"rid": rid, "iids": [], "pids": []}
    for amt, (ps, pe) in ((500, ("2026-11-02", "2026-11-08")), (300, ("2026-11-09", "2026-11-15"))):
        inv = s.post(f"{API}/fin/invoices", json={"vendor_id": vid, "resident_ids": [rid], "invoice_number": f"TEST_MWUI-{tag}-{amt}", "invoice_date": pe,
                                                   "period_start": ps, "period_end": pe, "ministry": True,
                                                   "lines": [{"description": "TEST_ ministry", "quantity": 1, "unit_amount": amt, "bucket": "payroll"}]}).json()
        s.post(f"{API}/fin/invoices/{inv['id']}/lines/{inv['lines'][0]['id']}/assign", json={"resident_id": rid})
        out["iids"].append(inv["id"])
        out["pids"].append(db.fin_paychecks.find_one({"invoice_id": inv["id"]})["id"])
    print(json.dumps(out))


def rm(rid, iids, extra_inv_numbers_prefix=None):
    iids = [x for x in iids.split(",") if x]
    pids = [p["id"] for p in db.fin_paychecks.find({"resident_id": rid}, {"id": 1})]
    if extra_inv_numbers_prefix:
        iids += [i["id"] for i in db.fin_invoices.find({"invoice_number": {"$regex": f"^{extra_inv_numbers_prefix}"}}, {"id": 1})]
    for name in db.list_collection_names():
        db[name].delete_many({"resident_id": rid})
        if iids:
            db[name].delete_many({"invoice_id": {"$in": iids}})
    if pids:
        db.fin_cash_register.delete_many({"ref": {"$in": pids}})
        db.fin_transactions.delete_many({"reference_id": {"$in": pids}})
    db.fin_invoices.delete_many({"id": {"$in": iids}})
    db.re_residents.delete_many({"id": rid})
    print("cleaned", rid, iids, pids)


if __name__ == "__main__":
    setup() if sys.argv[1] == "setup" else rm(sys.argv[2], sys.argv[3], sys.argv[4] if len(sys.argv) > 4 else None)
