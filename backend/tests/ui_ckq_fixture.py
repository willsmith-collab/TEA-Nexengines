# Iter 352 fixture: `python3 ui_ckq_fixture.py make|rm` — TEST_ residents for AI check-in questions (review / baseline / none / answered) with draft check-ins.
import sys
from pymongo import MongoClient

env = dict(l.strip().split("=", 1) for l in open("/app/backend/.env") if "=" in l)
db = MongoClient(env["MONGO_URL"].strip('"'))[env["DB_NAME"].strip('"')]
P = "7e57ead0-0000-4000-8000-0000000c"
RS = {k: P + k for k in ("q0001", "q0002", "q0003", "q0004")}  # review, baseline, none, answered(review)
CK = {k: "ckq-test-" + k for k in RS}
ts = "2026-01-01T00:00:00+00:00"
REVIEW = ("Marcus missed two shifts at the warehouse this week after a conflict with his supervisor, and his rent payment was $40 short. "
          "He has been skipping Wednesday Bible study but said he wants to reconnect with church. He had a loud argument with housemate Tony over "
          "kitchen chores. He is saving for a car and talked about getting his CDL license. Watch: mood seemed low, mentioned missing his daughter.")
if sys.argv[1] == "make":
    names = {"q0001": "Review", "q0002": "Baseline", "q0003": "Nothing", "q0004": "Answered"}
    for k, rid in RS.items():
        db.re_residents.update_one({"id": rid}, {"$set": {"id": rid, "first_name": "TEST_CKQ", "last_name": names[k], "status": "active", "current_phase": "I",
                                   "intake_date": "2025-12-01", "intake_status": "not_started", "government_ids": {}, "history": [], "created_at": ts, "updated_at": ts}}, upsert=True)
        db.re_checkins.update_one({"id": CK[k]}, {"$set": {"id": CK[k], "resident_id": rid, "checkin_date": "2026-01-05", "week_number": 6, "status": "draft",
                                  "completed_by": {"id": "t", "name": "TEST"}, "employment_status": None, "attended_sessions": [], "house_rule_violations": [],
                                  "general_notes": "", "mood_rating": None, "history": [], "created_at": ts}}, upsert=True)
    for k in ("q0001", "q0004"):
        db.re_resident_reviews.update_one({"id": "ckq-rev-" + k}, {"$set": {"id": "ckq-rev-" + k, "resident_id": RS[k], "days": 7, "summary": REVIEW,
                                          "note": "Follow up on the CDL plan and the rent shortfall.", "reviewed_at": "2026-01-02T15:00:00+00:00"}}, upsert=True)
    db.c2c_baseline_records.update_one({"id": "ckq-base-q0002"}, {"$set": {"id": "ckq-base-q0002", "resident_id": RS["q0002"], "completed_at": "2025-12-02T15:00:00+00:00",
                                       "answers": [{"question_no": 1, "title": "Sobriety", "current": 3, "target": 9, "narrative": "I relapsed twice last year after losing my welding job"},
                                                   {"question_no": 2, "title": "Family", "current": 2, "target": 8, "narrative": "My sister stopped talking to me"},
                                                   {"question_no": 3, "title": "Faith", "current": 5, "target": 9, "narrative": "I grew up Baptist and want to go back"}]}}, upsert=True)
    print("made", CK)
else:
    db.re_checkin_answers.delete_many({"resident_id": {"$in": list(RS.values())}})
    db.re_checkins.delete_many({"id": {"$in": list(CK.values())}})
    db.re_resident_reviews.delete_many({"id": {"$in": ["ckq-rev-q0001", "ckq-rev-q0004"]}})
    db.c2c_baseline_records.delete_many({"id": "ckq-base-q0002"})
    db.re_residents.delete_many({"id": {"$in": list(RS.values())}})
    print("removed")
