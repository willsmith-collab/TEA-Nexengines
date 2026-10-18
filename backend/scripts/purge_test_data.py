"""Remove test data everywhere: anything marked TEST_/QA test/example.com/Stripe test sessions, everything the QA super admin created,
records tied to removed items, and orphans whose resident no longer exists. Then rebuilds ledger running balances.
Keeps the QA super admin login and the Z- residents. Re-run after every legacy refresh (the old site still holds test rows).
Usage: python -m scripts.purge_test_data            (dry run)
       python -m scripts.purge_test_data --apply"""
import os
import re
import sys
from collections import defaultdict

from dotenv import load_dotenv
from pymongo import MongoClient

load_dotenv("/app/backend/.env")
db = MongoClient(os.environ["MONGO_URL"])[os.environ["DB_NAME"]]
APPLY = "--apply" in sys.argv
QA_EMAIL = "qa.sa@theexchangealliance.org"
QA = (db.users.find_one({"email": QA_EMAIL}, {"id": 1}) or {}).get("id")
MARK = re.compile(r"TEST_|^TEST\b|\bTEST$|@example\.(com|org)|QA test|please ignore|^SA test|Test Vendor|partner test|QA Prospect|Test Patient|cs_test_"
                  r"|^test\b|\btest$|\bE2E\b|\bpytest\b|TEST[A-Z]+_|Console test", re.M)
NEVER_DELETE = {"users", "re_residents", "residents", "resident_milestones", "doc_library", "app_settings", "pillar_lessons", "re_question_nodes", "re_pillars"}
WHO = ("created_by", "author", "actor", "submitted_by", "completed_by", "issued_by", "uploaded_by", "changed_by", "by", "started_by", "self_reported_by")
REFS = ("reference_id", "original_txn_id", "void_of", "paycheck_id", "source_id", "checkin_id", "batch_id", "demerit_batch_id", "parent_id")
SKIP_KEYS = {"_id", "token_hash", "id"} | set(WHO) | {"archived_by", "revoked_by", "reviewed_by", "approved_by", "history"}


def marked(v) -> bool:
    if isinstance(v, str):
        return bool(MARK.search(v))
    if isinstance(v, dict):
        return any(marked(x) for k, x in v.items() if k not in SKIP_KEYS)
    if isinstance(v, list):
        return any(marked(x) for x in v[:300])
    return False


def by_qa(d: dict) -> bool:
    return bool(QA) and any(isinstance(d.get(k), dict) and d[k].get("id") == QA or d.get(k) == QA for k in WHO)


people = set(db.re_residents.distinct("id")) | set(db.residents.distinct("id"))
cols = [c for c in sorted(db.list_collection_names()) if c not in NEVER_DELETE]
doomed = defaultdict(set)
for c in cols:
    for d in db[c].find({}):
        rid = d.get("resident_id")
        if marked(d) or by_qa(d) or (isinstance(rid, str) and rid and rid not in people and not c.startswith(("sys_", "site_", "demo_"))):
            doomed[c].add(d["_id"])
gone_ids = {d["id"] for c, ids in doomed.items() for d in db[c].find({"_id": {"$in": list(ids)}}, {"id": 1}) if d.get("id")}
while True:  # follow references to removed rows (e.g. corrections of a test paycheck)
    new = 0
    for c in cols:
        for d in db[c].find({"$or": [{k: {"$in": list(gone_ids)}} for k in REFS]}, {"id": 1}):
            if d["_id"] not in doomed[c]:
                doomed[c].add(d["_id"])
                new += 1
                if d.get("id"):
                    gone_ids.add(d["id"])
    if not new:
        break

total = sum(len(v) for v in doomed.values())
print(f"{'APPLY' if APPLY else 'DRY RUN'} · QA admin kept: {QA_EMAIL}")
for c, ids in sorted(doomed.items()):
    if ids:
        print(f"  {c}: {len(ids)}")
touched = set(db.fin_transactions.distinct("resident_id", {"_id": {"$in": list(doomed.get("fin_transactions", []))}}))
if APPLY:
    for c, ids in doomed.items():
        if ids:
            db[c].delete_many({"_id": {"$in": list(ids)}})
    if QA:
        db.doc_library.update_many({"created_by.id": QA}, {"$set": {"created_by": {"id": None, "name": "TEA Admin", "email": None}}})
    for rid in touched:  # rebuild running balances on the ledger after removing rows
        bal = defaultdict(float)
        for row in db.fin_transactions.find({"resident_id": rid}, {"_id": 1, "bucket": 1, "amount": 1, "direction": 1, "excluded_from_balance": 1}).sort("created_at", 1):
            if not row.get("excluded_from_balance"):
                bal[row["bucket"]] += row["amount"] if row["direction"] == "credit" else -row["amount"]
            db.fin_transactions.update_one({"_id": row["_id"]}, {"$set": {"balance_after": round(bal[row["bucket"]], 2)}})
print(f"{'Removed' if APPLY else 'Would remove'} {total} records · ledgers rebuilt for {len(touched)} resident(s)")
