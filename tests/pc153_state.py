"""iteration_153: show Z- paychecks + ledger balances for a resident (arg: resident_id)."""
import sys
from pymongo import MongoClient
env = dict(l.strip().split("=", 1) for l in open("/app/backend/.env") if "=" in l and not l.startswith("#"))
db = MongoClient(env["MONGO_URL"].strip('"'))[env["DB_NAME"].strip('"')]
rid = sys.argv[1]
for p in db.fin_paychecks.find({"resident_id": rid}, {"_id": 0, "id": 1, "status": 1, "gross_amount": 1, "split": 1, "ledger_txn_ids": 1, "notes": 1}):
    print("PC", p)
agg = {}
for t in db.fin_transactions.find({"resident_id": rid}, {"_id": 0}):
    agg.setdefault(t.get("bucket"), []).append((t.get("direction"), t.get("amount"), t.get("reference_id")))
for k, v in agg.items():
    print("TXN", k, len(v), v[-3:])
