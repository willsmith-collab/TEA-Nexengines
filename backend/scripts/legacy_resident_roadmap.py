"""Legacy Roadmap tab import for one resident: builds re_residents.roadmap (read-only snapshot) from the old
stabilization_roadmap + intake_flows (roadmap_*) + c2c_baseline_records + resident_milestones. Usage: python ... <resident_id>"""
import json
import os
import sys
from datetime import datetime, timezone

from dotenv import load_dotenv
from pymongo import MongoClient

sys.path.insert(0, "/app/backend")
from resident_engine.access import history_entry  # noqa: E402

load_dotenv("/app/backend/.env")
db = MongoClient(os.environ["MONGO_URL"])[os.environ["DB_NAME"]]
LEGACY = "/app/backend/legacy_cache/residents_export.json"


def stabilization(q: dict) -> list:
    out = []
    for stage, meta in (q.get("stabilization_roadmap") or {}).items():
        flow = db.intake_flows.find_one({"id": meta.get("flow_id")}, {"_id": 0}) or {}
        out.append({
            "stage": stage, "status": meta.get("status"), "started_at": meta.get("started_at"),
            "title": flow.get("title"), "flow_status": flow.get("status"), "sent_by": flow.get("sent_by_name"),
            "sent_at": flow.get("sent_at"), "completed_at": flow.get("completed_at"),
            "reminder_count": flow.get("reminder_count") or 0, "reminder_last_at": flow.get("reminder_last_at"),
            "questions": [{"label": s.get("label"), "prompt": s.get("prompt"), "help": s.get("help"),
                           "min_chars": s.get("min_chars"), "answer": s.get("answer"), "staff": s.get("staff")}
                          for s in flow.get("steps") or []],
        })
    return out


def baseline(rid: str):
    b = db.c2c_baseline_records.find_one({"resident_id": rid, "superseded_at": None}, {"_id": 0}, sort=[("completed_at", -1)])
    if not b:
        return None
    return {"version": b.get("version"), "completed_at": b.get("completed_at"),
            "completed_by": (b.get("completed_by") or {}).get("email"), "pillar_summary": b.get("pillar_summary"),
            "answers": [{k: a.get(k) for k in ("question_no", "pillar", "title", "current", "target", "gap")}
                        for a in sorted(b.get("answers") or [], key=lambda a: a.get("question_no") or 0)]}


def milestones(rid: str) -> list:
    rows = db.resident_milestones.find({"resident_id": rid, "deleted_at": None}, {"_id": 0}).sort([("phase_id", 1), ("order", 1)])
    return [{k: m.get(k) for k in ("phase_id", "pillar", "category_label", "milestone_title", "current_score", "target_score",
                                   "gap", "narrative", "success_criteria", "action_steps", "status", "created_at",
                                   "completed_at", "completed_by")} for m in rows]


def main(rid: str) -> None:
    q = next(x for x in json.load(open(LEGACY))["documents"] if x["id"] == rid)
    rm = {"source": "legacy exchange-landing", "imported_at": datetime.now(timezone.utc).isoformat(),
          "stabilization": stabilization(q), "baseline": baseline(rid), "milestones": milestones(rid)}
    entry = history_entry({"id": None, "name": "legacy migration", "email": None, "role": "super_admin"}, "profile_edit",
                          None, None, "Legacy migration · Roadmap tab imported")
    db.re_residents.update_one({"id": rid}, {"$set": {"roadmap": rm}, "$push": {"history": entry}})
    read = 1 + len(rm["stabilization"]) + (1 if rm["baseline"] else 0) + len(rm["milestones"])
    db.sys_migration_log.insert_one({"run_id": f"roadmap_{rid[:8]}_{rm['imported_at'][:19]}", "collection": "residents (Roadmap tab)",
                                     "target_collection": "re_residents.roadmap", "records_read": read, "records_written": 1,
                                     "unmatched_count": 0, "skipped_count": 0, "timestamp": rm["imported_at"]})
    print(json.dumps({"stabilization": len(rm["stabilization"]), "baseline_answers": len((rm["baseline"] or {}).get("answers", [])),
                      "milestones": len(rm["milestones"])}))


if __name__ == "__main__":
    main(sys.argv[1])
