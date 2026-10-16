"""Import old-site Life Pass data: campus_checkouts -> re_campus_checkouts (history), and active old portal tokens -> re_portal_tokens
(hashed) so residents' existing Life Pass logins keep working after the switch. Re-running adds nothing new twice."""
import hashlib
import os
import sys

from dotenv import load_dotenv
from pymongo import MongoClient

sys.path.insert(0, "/app/backend/scripts")
from legacy_migrate import fetch  # noqa: E402

load_dotenv("/app/backend/.env")
db = MongoClient(os.environ["MONGO_URL"])[os.environ["DB_NAME"]]
SRC = "legacy exchange-landing"
residents = set(db.re_residents.distinct("id"))

rows = fetch("campus_checkouts")
have = set(db.re_campus_checkouts.distinct("id"))
docs = [{**{k: v for k, v in r.items() if k != "_id"}, "legacy_import": True, "legacy": {"source": SRC, "collection": "campus_checkouts"}}
        for r in rows if r["id"] not in have and r["resident_id"] in residents]
open_now = {r["id"]: r for r in rows if r["id"] in have}
for rid, r in open_now.items():
    db.re_campus_checkouts.update_one({"id": rid, "legacy_import": True, "returned_at": None},
                                      {"$set": {k: r.get(k) for k in ("returned_at", "returned_at_local", "returned_by_id", "returned_by_name",
                                                                        "returned_source", "overdue_minutes")}})
if docs:
    db.re_campus_checkouts.insert_many(docs)
db.re_campus_checkouts.create_index([("resident_id", 1), ("left_at", -1)])
db.re_campus_checkouts.create_index("returned_at")
print(f"campus_checkouts: {len(rows)} read · {len(docs)} new · {len(rows) - len(docs) - len(open_now)} skipped (resident not on new site)")

tokens = fetch("resident_portal_tokens")
hashed = set(db.re_portal_tokens.distinct("token_hash"))
n = 0
for t in tokens:
    h = hashlib.sha256(t["id"].encode()).hexdigest()
    if t.get("revoked_at") or t["resident_id"] not in residents or h in hashed:
        continue
    db.re_portal_tokens.insert_one({"resident_id": t["resident_id"], "token_hash": h, "created_by": {"id": None, "name": t.get("created_by_email"),
                                    "email": t.get("created_by_email")}, "created_at": t["created_at"], "revoked_at": None,
                                    "last_used_at": t.get("last_accessed_at"), "legacy_import": True})
    n += 1
print(f"resident_portal_tokens: {len(tokens)} read · {n} active tokens carried over")
