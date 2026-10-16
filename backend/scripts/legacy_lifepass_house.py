"""Import old-site house data for the Life Pass app: room_ready_checkins -> re_room_ready, ambassador/spiritual week check-ins ->
re_weekly_checkins, and the question sets (taken from submitted check-ins) -> re_weekly_checkin_questions. Re-running adds nothing twice."""
import os
import sys

from dotenv import load_dotenv
from pymongo import MongoClient

sys.path.insert(0, "/app/backend/scripts")
from legacy_migrate import fetch  # noqa: E402

load_dotenv("/app/backend/.env")
db = MongoClient(os.environ["MONGO_URL"])[os.environ["DB_NAME"]]
residents = set(db.re_residents.distinct("id"))
LEG = {"source": "legacy exchange-landing"}


def copy(src, dst, build):
    rows = fetch(src)
    have = set(db[dst].distinct("id"))
    docs = [build(r) for r in rows if r["id"] not in have and r.get("resident_id") in residents]
    if docs:
        db[dst].insert_many(docs)
    print(f"{src} -> {dst}: {len(rows)} read · {len(docs)} new")
    return rows


copy("room_ready_checkins", "re_room_ready", lambda r: {**{k: v for k, v in r.items() if k != "_id"}, "legacy_import": True,
                                                       "legacy": {**LEG, "collection": "room_ready_checkins"}})
for src, kind, who in (("ambassador_week_checkins", "ambassador", "ambassador"), ("spiritual_week_checkins", "spiritual", "counselor")):
    rows = copy(src, "re_weekly_checkins", lambda r, kind=kind, who=who: {
        "id": r["id"], "kind": kind, "resident_id": r["resident_id"], "resident_name": r.get("resident_name"), "program_week": r.get("program_week"),
        "phase": r.get("phase"), "submitted_at": r.get("submitted_at"),
        "submitted_by": {"id": r.get(f"{who}_user_id"), "name": r.get(f"{who}_name"), "email": None},
        "answers": [{"q_id": a.get("q_id"), "q_text": a.get("q_text"), "response": a.get("response"), "notes": a.get("notes")} for a in r.get("answers") or []],
        "legacy_import": True, "legacy": {**LEG, "collection": src}})
    for r in rows:
        qs = [{"q_id": a["q_id"], "q_text": a.get("q_text")} for a in r.get("answers") or []]
        if qs:
            db.re_weekly_checkin_questions.update_one({"kind": kind, "week": r.get("program_week") or 1},
                                                      {"$set": {"kind": kind, "week": r.get("program_week") or 1, "phase": r.get("phase"),
                                                                "questions": qs, "source": "legacy submissions"}}, upsert=True)
db.re_room_ready.create_index([("resident_id", 1), ("date_et", -1)])
db.re_weekly_checkins.create_index([("resident_id", 1), ("kind", 1), ("submitted_at", -1)])
print("question sets:", list(db.re_weekly_checkin_questions.find({}, {"_id": 0, "kind": 1, "week": 1})))
