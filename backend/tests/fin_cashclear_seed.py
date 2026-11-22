# Seed/cleanup helper for cash-clear + pay-week tests: python3 fin_cashclear_seed.py make|rm
import asyncio, json, os, sys, uuid
from motor.motor_asyncio import AsyncIOMotorClient
from dotenv import load_dotenv

load_dotenv('/app/backend/.env')
db = AsyncIOMotorClient(os.environ['MONGO_URL'])[os.environ['DB_NAME']]
STATE = "/tmp/fin_cashclear_seed.json"
NOW = "2026-11-10T15:00:00+00:00"


def pc(rid, i, status="verified"):
    return {"id": f"test-cc-pc-{i}-{uuid.uuid4().hex[:6]}", "resident_id": rid, "pay_period_start": "2026-10-31", "pay_period_end": "2026-11-06",
            "employer": "TEST_Employer", "gross_amount": 300.0, "source": "employer_paycheck", "pay_date": "2026-11-06",
            "split": {"tithe": 0.0, "rent": 100.0, "case_management": 50.0, "savings": 0.0, "checking": 150.0}, "notes": "TEST_ seed",
            "self_reported_at": NOW, "self_reported_by": {"id": None, "name": "TEST seed", "email": None}, "status": status,
            "verified_at": NOW if status == "verified" else None, "verified_by": {"id": None, "name": "TEST seed", "email": None} if status == "verified" else None,
            "ledger_txn_ids": [], "ledger_already_posted": True, "created_at": NOW, "history": []}


async def make():
    ra, rb = f"test-cc-res-a-{uuid.uuid4().hex[:6]}", f"test-cc-res-b-{uuid.uuid4().hex[:6]}"
    for rid, fn in ((ra, "TEST_CashA"), (rb, "TEST_WeekB")):
        await db.re_residents.insert_one({"id": rid, "first_name": fn, "last_name": "QA", "status": "active", "created_at": NOW})
    pcs = [pc(ra, 1), pc(ra, 2), pc(ra, 3), pc(ra, 4, "pending_verification")]
    await db.fin_paychecks.insert_many([dict(p) for p in pcs])
    ev = {"id": f"test-cc-ev-{uuid.uuid4().hex[:6]}", "title": "TEST_ work shift", "category": "work", "status": "active",
          "start_time": "2026-11-23T14:00:00+00:00", "end_time": "2026-11-23T20:00:00+00:00", "assigned_resident_ids": [rb]}
    await db.sch_events.insert_one(dict(ev))
    st = {"ra": ra, "rb": rb, "pcs": [p["id"] for p in pcs], "ev": ev["id"]}
    json.dump(st, open(STATE, "w"))
    print(json.dumps(st))


async def rm():
    st = json.load(open(STATE))
    r1 = await db.fin_paychecks.delete_many({"id": {"$in": st["pcs"]}})
    r2 = await db.re_residents.delete_many({"id": {"$in": [st["ra"], st["rb"]]}})
    r3 = await db.sch_events.delete_many({"id": st["ev"]})
    r4 = await db.fin_paycheck_skips.delete_many({"resident_id": {"$in": [st["ra"], st["rb"]]}})
    r5 = await db.fin_cash_register.delete_many({"ref": {"$in": st["pcs"]}})
    r6 = await db.fin_transactions.delete_many({"reference_id": {"$in": st["pcs"]}})
    print("deleted", r1.deleted_count, r2.deleted_count, r3.deleted_count, r4.deleted_count, r5.deleted_count, r6.deleted_count)


asyncio.run(make() if sys.argv[1] == "make" else rm())
