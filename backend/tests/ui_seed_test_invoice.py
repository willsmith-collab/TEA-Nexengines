# Temporary TEST_ invoice with one Z- (test) resident line + one real line, for test_lines_hidden checks. Usage: seed|clean
import os
import sys
from datetime import datetime, timezone

from dotenv import load_dotenv
from pymongo import MongoClient

load_dotenv("/app/backend/.env")
db = MongoClient(os.environ["MONGO_URL"])[os.environ["DB_NAME"]]
IID = "TEST_inv_testlines_0001"
Z = "a142a15d-3913-4c9c-820c-ed389613c8d9"
REAL = "0c547673-d675-4bad-baef-79e7475ab106"
VENDOR = "ef7a3519-0916-496c-a8f2-35897b324b44"


def seed():
    clean()
    ts = datetime.now(timezone.utc).isoformat()
    db.fin_invoices.insert_one({"id": IID, "vendor_id": VENDOR, "resident_ids": [Z, REAL], "invoice_number": "TEST_INV_TESTLINES", "invoice_date": "2026-10-20",
                                "period_start": "2026-10-13", "period_end": "2026-10-19", "pay_date": "2026-10-23", "self_reported": False, "status": "draft",
                                "total_amount": 150.0, "paid_amount": 0.0, "balance_due": 150.0, "created_at": ts, "updated_at": ts})
    for i, (rid, amt) in enumerate([(Z, 50.0), (REAL, 100.0)]):
        db.fin_invoice_lines.insert_one({"id": f"TEST_line_{i}", "invoice_id": IID, "resident_id": rid, "description": f"TEST line {i}", "quantity": 1,
                                         "unit_amount": amt, "line_total": amt, "bucket": "payroll", "created_at": ts})
    print("seeded", IID)


def clean():
    db.fin_invoice_lines.delete_many({"invoice_id": IID})
    db.fin_invoices.delete_many({"id": IID})


if __name__ == "__main__":
    seed() if sys.argv[1] == "seed" else clean()
