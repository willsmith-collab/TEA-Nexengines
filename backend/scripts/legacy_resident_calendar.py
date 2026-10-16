"""Legacy Calendar import for one resident: copies live resident_calendar_events into the Scheduler (sch_events),
marked legacy. Deleted events are skipped. Naive times are read as America/New_York. Usage: python ... <resident_id>"""
import json
import os
import sys
import uuid
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

from dotenv import load_dotenv
from pymongo import MongoClient

sys.path.insert(0, "/app/backend")
from sch_engine.common import EVENT_TYPES  # noqa: E402

load_dotenv("/app/backend/.env")
db = MongoClient(os.environ["MONGO_URL"])[os.environ["DB_NAME"]]
TZ = ZoneInfo("America/New_York")
USERS = {u["id"]: u for u in json.load(open("/app/backend/legacy_cache/users_export.json"))["documents"]}
SPELLING = {"maintenenca": "maintenance", "Maintenence": "Maintenance", "maintenence": "maintenance", "counceling": "counseling"}
TYPE_BY_TITLE = {"Spiritual counseling": "spiritual_counseling", "Case Management: Life Skills": "life_skills"}
TYPE_BY_CATEGORY = {"medical": "case_management", "employment": "partner_work_assignment", "life_skills": "life_skills",
                    "legal": "court_date", "chore": "facility_duty"}
ACTOR = {"kind": "system", "id": None, "name": "legacy migration", "email": None, "role": "super_admin"}


def fix(s):
    for bad, good in SPELLING.items():
        s = s.replace(bad, good)
    return s


def utc(v: str) -> str:
    if len(v.split("-", 1)[0]) == 5:
        v = v[1:]
    dt = datetime.fromisoformat(v.replace("Z", "+00:00"))
    return (dt if dt.tzinfo else dt.replace(tzinfo=TZ)).astimezone(timezone.utc).isoformat()


def staff(ids):
    return [{"legacy_id": i, "name": (USERS.get(i) or {}).get("name"), "email": (USERS.get(i) or {}).get("email")} for i in ids or []]


def build(e: dict, now: str) -> dict:
    if not e.get("end_at"):
        e = {**e, "end_at": (datetime.fromisoformat(e["start_at"].replace("Z", "+00:00")) + timedelta(hours=1)).isoformat()}
    title = fix(e["title"])
    etype = TYPE_BY_TITLE.get(title) or TYPE_BY_CATEGORY[e["category"]]
    return {
        "id": str(uuid.uuid4()), "title": title, "event_type": etype, "category": EVENT_TYPES[etype][1], "location": "",
        "max_capacity": None, "assigned_staff_ids": [], "assigned_resident_ids": [e["resident_id"]], "current_enrollment": 1,
        "partner_id": None, "is_mandatory": False, "shared_program": False, "visibility": "internal", "notes": e.get("notes") or "",
        "public_count": 0, "self_booked_resident_ids": [], "partner_bookings": [],
        "start_time": utc(e["start_at"]), "end_time": utc(e["end_at"]), "series_id": None, "occurrence_index": 0,
        "recurring": {"enabled": False}, "status": "completed" if utc(e["end_at"]) < now else "active",
        **({"completed_at": now, "completed_by": ACTOR} if utc(e["end_at"]) < now else {}), "conflicts": [], "has_conflicts": False,
        "created_by": ACTOR, "created_at": now, "updated_at": now, "cancel_reason": None,
        "legacy_import": True,
        "legacy": {"source": "legacy exchange-landing", "collection": "resident_calendar_events", "source_id": e["id"],
                   "original_title": e["title"], "original_category": e["category"], "original_start": e["start_at"],
                   "original_end": e["end_at"], "timezone_assumed": "America/New_York",
                   "created_by_email": e.get("created_by_email"), "created_at": e.get("created_at"), "staff": staff(e.get("audience_user_ids"))},
    }


def main(rid: str) -> None:
    now = datetime.now(timezone.utc).isoformat()
    src = list(db.resident_calendar_events.find({"resident_id": rid}, {"_id": 0}).sort("start_at", 1))
    live = [e for e in src if not e.get("deleted_at")]
    done = set(db.sch_events.distinct("legacy.source_id", {"legacy_import": True}))
    docs = [build(e, now) for e in live if e["id"] not in done]
    if docs:
        db.sch_events.insert_many([dict(d) for d in docs])
        db.sch_audit_log.insert_many([{"id": str(uuid.uuid4()), "at": now, "actor": ACTOR, "action": "create", "event_id": d["id"],
                                       "series_id": None, "event_title": d["title"], "note": "Legacy migration · Calendar import",
                                       "before": None, "after": d} for d in docs])
    db.sys_migration_log.insert_one({"run_id": f"calendar_{rid[:8]}_{now[:19]}", "collection": "resident_calendar_events",
                                     "target_collection": "sch_events", "records_read": len(src), "records_written": len(docs),
                                     "unmatched_count": 0, "skipped_count": len(src) - len(docs), "timestamp": now,
                                     "skipped_deleted_ids": [e["id"] for e in src if e.get("deleted_at")]})
    for d in docs:
        print(d["start_time"], "|", d["event_type"], "|", d["title"][:60])
    print(f"read {len(src)} · written {len(docs)} · skipped {len(src) - len(docs)}")


if __name__ == "__main__":
    main(sys.argv[1])
