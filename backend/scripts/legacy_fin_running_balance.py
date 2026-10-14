"""Fill balance_after for legacy_import rows in fin_transactions: per-resident, per-bucket running balance in
created_at order over rows that count toward balances (excluded rows show the balance at that moment).
Only the computed balance_after field is written; ids, amounts and timestamps are untouched."""
import os
from collections import defaultdict

from dotenv import load_dotenv
from pymongo import MongoClient, UpdateOne

load_dotenv("/app/backend/.env")
db = MongoClient(os.environ["MONGO_URL"])[os.environ["DB_NAME"]]


def main():
    rids = db.fin_transactions.distinct("resident_id", {"legacy_import": True})
    ops = []
    for rid in rids:
        bal = defaultdict(float)
        for r in db.fin_transactions.find({"resident_id": rid}, {"_id": 0, "id": 1, "bucket": 1, "amount": 1, "direction": 1,
                                                                 "excluded_from_balance": 1, "legacy_import": 1}
                                          ).sort([("created_at", 1), ("id", 1)]):
            if not r.get("excluded_from_balance"):
                bal[r["bucket"]] += r["amount"] if r["direction"] == "credit" else -r["amount"]
            if r.get("legacy_import"):
                ops.append(UpdateOne({"id": r["id"]}, {"$set": {"balance_after": round(bal[r["bucket"]], 2)}}))
    if ops:
        db.fin_transactions.bulk_write(ops, ordered=False)
    print({"residents": len(rids), "rows_updated": len(ops)})


if __name__ == "__main__":
    main()
