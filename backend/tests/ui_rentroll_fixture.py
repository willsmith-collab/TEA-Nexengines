"""Iter163 UI fixture: 3 Z-TEST residents (status exited) with rent-roll rows so the Rent Roll search/sort can be checked. setup | teardown"""
import sys
import os
from dotenv import load_dotenv
from pymongo import MongoClient

load_dotenv(os.path.join(os.path.dirname(__file__), "..", ".env"))
mdb = MongoClient(os.environ["MONGO_URL"])[os.environ["DB_NAME"]]
TAG = "Z-TEST-rr"
ROWS = [("rr1", "Charlie", "2026-09-01", 50.0), ("rr2", "Alpha", "2026-10-01", 300.0), ("rr3", "Bravo", "2026-08-01", 120.0)]


def setup():
    for k, n, start, amt in ROWS:
        mdb.re_residents.insert_one({"id": f"ztest-{k}", "first_name": TAG, "last_name": n, "status": "active", "created_at": "2026-01-01T00:00:00+00:00"})
        mdb.fin_rent_roll.insert_one({"id": f"ztest-{k}-rent", "resident_id": f"ztest-{k}", "period_start": start, "period_end": "2099-12-31",
                                      "amount_due": amt, "status": "current", "history": [], "created_at": f"{start}T00:00:00+00:00"})
    print("ok")


def teardown():
    print(mdb.fin_rent_roll.delete_many({"id": {"$regex": "^ztest-rr"}}).deleted_count,
          mdb.fin_transactions.delete_many({"resident_id": {"$regex": "^ztest-rr"}}).deleted_count,
          mdb.re_residents.delete_many({"id": {"$regex": "^ztest-rr"}}).deleted_count)


if __name__ == "__main__":
    {"setup": setup, "teardown": teardown}[sys.argv[1]]()
