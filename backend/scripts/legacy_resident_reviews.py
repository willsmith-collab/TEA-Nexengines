"""Copy the old Sanctuary 'Review' records (resident_reviews) into re_resident_reviews. Re-running adds nothing."""
import os
import uuid

from dotenv import load_dotenv
from pymongo import MongoClient

load_dotenv("/app/backend/.env")
db = MongoClient(os.environ["MONGO_URL"])[os.environ["DB_NAME"]]
done = set(db.re_resident_reviews.distinct("legacy.source_id"))
rows = list(db.resident_reviews.find({}, {"_id": 0}))
docs = [{"id": str(uuid.uuid4()), "resident_id": r["resident_id"], "resident_name": r["resident_name"], "days": r["days"],
         "summary": r["summary"], "counts": r.get("counts") or {}, "note": r.get("note"),
         "reviewed_by": {"id": None, "name": r.get("reviewed_by_name"), "email": r.get("reviewed_by_email")},
         "reviewed_at": r["reviewed_at"], "model": "legacy", "legacy_import": True,
         "legacy": {"source": "legacy exchange-landing", "collection": "resident_reviews", "source_id": r["id"]}}
        for r in rows if r["id"] not in done]
if docs:
    db.re_resident_reviews.insert_many(docs)
db.re_resident_reviews.create_index([("resident_id", 1), ("reviewed_at", -1)])
print(f"resident_reviews -> re_resident_reviews: {len(rows)} read · {len(docs)} written")
