"""Legacy Life Skills import for one resident: copies sts_homework_tasks into the Pillar Engine (re_homework_tasks) and
life_skills_progress into re_life_skills_progress under the Vocation pillar. Deleted records are skipped and
re-running adds nothing. Usage: python ... <resident_id>"""
import os
import sys
import uuid
from datetime import datetime, timezone

from dotenv import load_dotenv
from pymongo import MongoClient

load_dotenv("/app/backend/.env")
db = MongoClient(os.environ["MONGO_URL"])[os.environ["DB_NAME"]]
VOCATION = "PILLAR_2_VOCATION"
ACTOR = {"id": None, "name": "legacy migration", "email": None}


def homework(t: dict, now: str) -> dict:
    return {
        "id": str(uuid.uuid4()), "resident_id": t["resident_id"], "pillar_id": t["pillar_id"], "program_week": t.get("program_week"),
        "title": t.get("title"), "description": t.get("description"), "steps": t.get("steps") or [], "due_days": t.get("due_days"),
        "due_at": t.get("due_at"), "status": t.get("status"), "urgent": bool(t.get("urgent")), "pillar_assignment_id": None,
        "completed_at": t.get("completed_at"), "verified_by": {"id": None, "name": t.get("verified_by"), "email": t.get("verified_by")} if t.get("verified_by") else None,
        "verified_at": t.get("verified_at"), "staff_response": t.get("staff_notes"), "reflection_notes": t.get("reflection_notes"),
        "submitted_at": t.get("submitted_at"), "attachments": t.get("attachments") or [],
        "assigned_at": t.get("assigned_at") or t.get("created_at"), "created_at": t.get("created_at"), "updated_at": now,
        "legacy_import": True,
        "legacy": {"source": "legacy exchange-landing", "collection": "sts_homework_tasks", "source_id": t["id"],
                   "node_id": t.get("node_id"), "option_id": t.get("option_id"), "sts_session_id": t.get("sts_session_id"),
                   "imported_at": now},
    }


def progress(p: dict, now: str) -> dict:
    return {**{k: p.get(k) for k in ("resident_id", "chapter_id", "phase_id", "topics_checked", "reflection_answers", "status",
                                     "completed_at", "completed_by", "group_session_verified_at", "group_session_verified_by",
                                     "created_at")},
            "id": str(uuid.uuid4()), "pillar_id": VOCATION, "updated_at": now, "legacy_import": True,
            "legacy": {"source": "legacy exchange-landing", "collection": "life_skills_progress", "source_id": p["id"],
                       "session_calendar_event_id": p.get("session_calendar_event_id"), "imported_at": now}}


def copy(src_name: str, dst_name: str, rid: str, build, now: str) -> tuple:
    src = list(db[src_name].find({"resident_id": rid}, {"_id": 0}).sort("created_at", 1))
    done = set(db[dst_name].distinct("legacy.source_id", {"legacy_import": True, "resident_id": rid}))
    docs = [build(x, now) for x in src if not x.get("deleted_at") and x["id"] not in done]
    if docs:
        db[dst_name].insert_many([dict(d) for d in docs])
    db.sys_migration_log.insert_one({"run_id": f"lifeskills_{src_name}_{rid[:8]}_{now[:19]}", "collection": src_name,
                                     "target_collection": dst_name, "records_read": len(src), "records_written": len(docs),
                                     "unmatched_count": 0, "skipped_count": len(src) - len(docs), "timestamp": now,
                                     "skipped_deleted_ids": [x["id"] for x in src if x.get("deleted_at")]})
    return len(src), len(docs), docs


def main(rid: str) -> None:
    now = datetime.now(timezone.utc).isoformat()
    for src, dst, fn in (("sts_homework_tasks", "re_homework_tasks", homework), ("life_skills_progress", "re_life_skills_progress", progress)):
        read, written, docs = copy(src, dst, rid, fn, now)
        print(f"{src} → {dst}: read {read} · written {written} · skipped {read - written}")
        for d in docs:
            print("  ", d.get("pillar_id"), "| wk", d.get("program_week"), "|", d.get("status"), "|", (d.get("title") or d.get("chapter_id"))[:55])


if __name__ == "__main__":
    main(sys.argv[1])
