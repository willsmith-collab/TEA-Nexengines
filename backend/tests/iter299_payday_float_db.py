# Iteration 299 (B): payday float on invoiced weeks posts to Petty Cash Clearing, not ...1403; void reverses; cleanup
import asyncio, os, sys
sys.path.insert(0, "/app/backend")
from dotenv import load_dotenv
load_dotenv("/app/backend/.env")
from motor.motor_asyncio import AsyncIOMotorClient
from finance_engine.cash_ledger import on_paycheck_verified, on_paycheck_voided, PETTY, OPERATING, REG

C_TID = sys.argv[1] if len(sys.argv) > 1 else None


async def main():
    db = AsyncIOMotorClient(os.environ["MONGO_URL"])[os.environ["DB_NAME"]]
    ok = True
    p0 = (await db.bank_accounts.find_one({"id": PETTY}))["balance"]
    o0 = (await db.bank_accounts.find_one({"id": OPERATING}))["balance"]
    pc = {"id": "TEST-pf-1", "resident_id": "7e57ead0-0000-4000-8000-00000000a001", "gross_amount": 300,
          "split": {"checking": 90, "rent": 105, "case_management": 105}, "employer": "TEST",
          "pay_period_start": "2026-11-02", "pay_period_end": "2026-11-06", "invoice_id": "TEST-inv"}
    await on_paycheck_verified(db, pc, "qa.sa@theexchangealliance.org")
    rows = await db[REG].find({"ref": "TEST-pf-1"}, {"_id": 0, "account_id": 1, "kind": 1, "amount": 1}).to_list(50)
    print("after verify:", rows)
    petty = [r for r in rows if r["account_id"] == PETTY and r["kind"] == "payroll_float" and r["amount"] == -90]
    op = [r for r in rows if r["account_id"] == OPERATING]
    print("PASS petty -90" if petty else "FAIL petty row"); ok &= bool(petty)
    print("PASS none on 1403" if not op else "FAIL 1403 rows"); ok &= not op
    p1 = (await db.bank_accounts.find_one({"id": PETTY}))["balance"]
    print("petty", p0, "->", p1)
    await on_paycheck_voided(db, "TEST-pf-1", "qa.sa@theexchangealliance.org", "TEST")
    rows = await db[REG].find({"ref": "TEST-pf-1"}, {"_id": 0, "account_id": 1, "kind": 1, "amount": 1}).to_list(50)
    print("after void:", rows)
    rev = [r for r in rows if r["account_id"] == PETTY and r["kind"] == "payroll_float_reversal" and r["amount"] == 90]
    print("PASS reversal on petty" if rev else "FAIL reversal"); ok &= bool(rev)
    refs = ["TEST-pf-1"]
    if C_TID:
        refs.append({"$regex": f"^{C_TID}#"})
    q = {"$or": [{"ref": "TEST-pf-1"}] + ([{"ref": {"$regex": f"^{C_TID}#"}}] if C_TID else [])}
    r = await db[REG].update_many(q, {"$set": {"archived": True, "archive_reason": "TEST cleanup"}})
    print("archived rows:", r.modified_count)
    p2 = (await db.bank_accounts.find_one({"id": PETTY}))["balance"]
    o2 = (await db.bank_accounts.find_one({"id": OPERATING}))["balance"]
    print("petty final", p2, "start", p0, "| 1403", o0, "->", o2)
    ok &= round(p2, 2) == round(p0, 2) and round(o2, 2) == round(o0, 2)
    print("OVERALL", "PASS" if ok else "FAIL")

asyncio.run(main())
