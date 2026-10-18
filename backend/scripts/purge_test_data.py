"""Remove data clearly marked TEST (residents/partners/staff named TEST_…, @example.com test emails, TEST forms/folders/share links) and everything tied to those residents.
Keeps the QA super admin. Re-run after every legacy refresh (the old site still holds TEST_ residents).
Usage: python -m scripts.purge_test_data            (dry run)
       python -m scripts.purge_test_data --apply"""
import os
import sys

from dotenv import load_dotenv
from pymongo import MongoClient

load_dotenv("/app/backend/.env")
db = MongoClient(os.environ["MONGO_URL"])[os.environ["DB_NAME"]]
APPLY = "--apply" in sys.argv
KEEP_USERS = {"qa.sa@theexchangealliance.org"}
TEST = {"$regex": "^TEST", "$options": "i"}
TEST_MAIL = {"$regex": r"^test.*@example\.com$", "$options": "i"}

rids = set(db.residents.distinct("id", {"first_name": TEST})) | set(db.re_residents.distinct("id", {"first_name": TEST}))
rids.discard(None)
direct = {
    "users": {"$and": [{"email": {"$nin": list(KEEP_USERS)}}, {"$or": [{"name": TEST}, {"email": TEST_MAIL}]}]},
    "par_partners": {"$or": [{"first_name": TEST}, {"email": TEST_MAIL}]},
    "nex_forms": {"$or": [{"name": TEST}, {"title": TEST}]},
    "doc_folders": {"name": TEST},
    "demo_share_links": {"$or": [{"name": TEST}, {"organization": TEST}, {"org_name": TEST}, {"business_name": TEST}]},
}
for c in ("site_inquiries", "site_intake_submissions", "site_labor_leads", "site_life_intakes", "site_life_partnership_leads", "site_newsletter", "demo_call_requests"):
    direct[c] = {"$or": [{"email": TEST_MAIL}, {"name": TEST}, {"organization": TEST}, {"email": {"$regex": r"^test.*@example\.com", "$options": "i"}}]}

people = db.users.distinct("id", direct["users"]) + db.par_partners.distinct("id", direct["par_partners"])
for c in ("doc_requests", "doc_profiles"):
    direct[c] = {"person_id": {"$in": [p for p in people if p]}}
total = 0
print(f"{'APPLY' if APPLY else 'DRY RUN'} · test residents: {len(rids)}")
for c, q in direct.items():
    n = db[c].count_documents(q)
    if n:
        total += n
        print(f"  {c}: {n}")
        if APPLY:
            db[c].delete_many(q)
if rids:
    ids = list(rids)
    for c in sorted(db.list_collection_names()):
        if c.startswith("sys_"):
            continue
        q = {"$or": [{"resident_id": {"$in": ids}}, {"resident_ids": {"$in": ids}}, {"person_id": {"$in": ids}}]}
        if c in ("residents", "re_residents"):
            q = {"id": {"$in": ids}}
        n = db[c].count_documents(q)
        if n:
            total += n
            print(f"  {c}: {n}")
            if APPLY:
                db[c].delete_many(q)
print(f"{'Removed' if APPLY else 'Would remove'} {total} records")
