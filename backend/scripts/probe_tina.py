import os, sys, json
import dotenv
dotenv.load_dotenv("/app/backend/.env")
from pymongo import MongoClient
db = MongoClient(os.environ["MONGO_URL"])[os.environ["DB_NAME"]]
name = sys.argv[1] if len(sys.argv) > 1 else "Tina"
r = db.re_residents.find_one({"first_name": {"$regex": f"^{name}", "$options": "i"}, **({"last_name": {"$regex": "^" + sys.argv[2], "$options": "i"}} if len(sys.argv) > 2 else {})}, {"_id": 0})
rid = r["id"]
print("RES", {k: r.get(k) for k in ("id", "first_name", "last_name", "status", "vocation", "move_in", "phase")})
print("PIN", db.fin_pay_source_pins.find_one({"resident_id": rid}, {"_id": 0}))
print("\nPAYCHECKS")
for p in db.fin_paychecks.find({"resident_id": rid}, {"_id": 0}).sort("pay_period_end", 1):
    print(json.dumps({k: p.get(k) for k in ("id", "status", "gross_amount", "net_amount", "amount", "pay_period_end", "pay_date", "source", "vendor_status", "invoice_id", "split", "submitted_by", "created_at", "legacy", "waterfall")}, default=str))
print("\nINVOICE LINES")
for l in db.fin_invoice_lines.find({"resident_id": rid}, {"_id": 0}):
    inv = db.fin_invoices.find_one({"id": l["invoice_id"]}, {"_id": 0, "invoice_number": 1, "status": 1, "period_start": 1, "period_end": 1, "total_amount": 1, "paid_amount": 1, "flow": 1})
    print(json.dumps({**{k: v for k, v in l.items() if k not in ("description",)}, "inv": inv}, default=str))
print("\nFIXES")
for f in db.fin_dues_week_fixes.find({"resident_id": rid}, {"_id": 0}).sort("created_at", 1):
    print(json.dumps(f, default=str))
print("\nPLACEMENT")
for f in db.fin_pc_placement.find({"resident_id": rid}, {"_id": 0}):
    print(json.dumps(f, default=str))
print("\nTXNS")
for t in db.fin_transactions.find({"resident_id": rid}, {"_id": 0}).sort("created_at", 1):
    print(json.dumps({k: t.get(k) for k in ("id", "created_at", "bucket", "direction", "amount", "type", "reference_type", "reference_id", "description", "void_of", "voided", "excluded_from_balance", "week_ending", "legacy_import")}, default=str))
