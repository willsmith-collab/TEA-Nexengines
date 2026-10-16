"""Legacy Pillar import for one resident: sts_pillar_assignments -> re_pillar_assignments (linked to the already-imported
re_homework_tasks), sts_touchpoint_sessions -> re_touchpoint_sessions. Records deleted on the old platform are skipped.
Open assignments stay workable (pending / resident_submitted). Progress & pace are recomputed live from assessed weeks.
Re-running adds nothing. Usage: python ... <resident_id>"""
import os
import sys
import uuid
from datetime import datetime, timezone

from bson import json_util
from dotenv import load_dotenv
from pymongo import MongoClient

load_dotenv("/app/backend/.env")
db = MongoClient(os.environ["MONGO_URL"])[os.environ["DB_NAME"]]
SRC = "legacy exchange-landing"
NODES = {n["id"]: n for n in json_util.loads(open("/app/backend/legacy_cache/sts_question_nodes.bson.json").read())}


def who(uid, name):
    return {"id": None, "name": name or uid, "email": None} if (uid or name) else None


def legacy(coll, x, now):
    return {"source": SRC, "collection": coll, "source_id": x["id"], "imported_at": now}


def assignment(a, hw_ids, now):
    snap = a["node_snapshot"]
    opt = next((o for o in snap.get("options") or [] if o.get("id") == a.get("selected_option_id")), None)
    return {"id": str(uuid.uuid4()), "resident_id": a["resident_id"], "pillar_id": a["pillar_id"], "program_week": a["program_week"],
            "status": a["status"], "node_snapshot": {"id": snap.get("node_id"), **{k: snap.get(k) for k in (
                "pillar_id", "program_week", "educational_prompt", "question_text", "options")}, "generated_by": "legacy"},
            "assigned_by": who(a.get("assigned_by"), a.get("assigned_by_name")), "assigned_at": a.get("assigned_at"),
            "selected_option": {"id": opt["id"], "letter": opt.get("letter"), "text": opt.get("text")} if opt else None,
            "resident_reason": a.get("resident_reason"), "submitted_at": a.get("submitted_at"),
            "homework_task_id": hw_ids.get(a.get("homework_task_id")), "staff_response": a.get("staff_response"),
            "staff_response_at": a.get("staff_responded_at"), "staff_response_by": who(a.get("staff_response_by"), a.get("staff_response_by_name")),
            "scripture_reference": a.get("scripture_reference"), "created_at": a.get("created_at"), "updated_at": now,
            "legacy_import": True, "legacy": {**legacy("sts_pillar_assignments", a, now), "homework_task_id": a.get("homework_task_id")}}


def touchpoint(t, hw_ids, now):
    queue = []
    for q in t.get("queue") or []:
        node = NODES.get(q.get("node_id")) or {}
        opt = next((o for o in node.get("options") or [] if o.get("id") == q.get("selected_option_id")), {})
        queue.append({"node_id": q.get("node_id"), "question_text": node.get("question_text"), "selected_letter": q.get("selected_letter"),
                      "selected_text": opt.get("text"), "notes": q.get("notes"), "urgent": bool(q.get("urgent")),
                      "answered_at": q.get("answered_at"), "homework_task_id": hw_ids.get(q.get("homework_task_id"))})
    return {"id": str(uuid.uuid4()), "resident_id": t["resident_id"], "pillar_id": t["pillar_id"], "program_week": t.get("program_week"),
            "conducted_by": who(t.get("conducted_by"), t.get("conducted_by_name")), "started_at": t.get("started_at"),
            "completed_at": t.get("completed_at"), "queue": queue, "notes": t.get("notes_free_text"), "any_urgent": bool(t.get("any_urgent")),
            "created_at": t.get("created_at"), "legacy_import": True, "legacy": legacy("sts_touchpoint_sessions", t, now)}


def copy(src, dst, rid, build, hw_ids, now):
    rows = list(db[src].find({"resident_id": rid}, {"_id": 0}).sort("created_at", 1))
    done = set(db[dst].distinct("legacy.source_id", {"legacy_import": True, "resident_id": rid}))
    live = [x for x in rows if not x.get("deleted_at")]
    docs = [build(x, hw_ids, now) for x in live if x["id"] not in done]
    if docs:
        db[dst].insert_many([dict(d) for d in docs])
    db.sys_migration_log.insert_one({"run_id": f"pillars_{src}_{rid[:8]}_{now[:19]}", "collection": src, "target_collection": dst,
                                     "records_read": len(rows), "records_written": len(docs), "unmatched_count": 0,
                                     "skipped_count": len(rows) - len(docs), "skipped_deleted": len(rows) - len(live), "timestamp": now})
    print(f"{src} -> {dst}: {len(rows)} read · {len(rows) - len(live)} deleted on old platform (skipped) · {len(docs)} written")
    return docs


def main(rid):
    now = datetime.now(timezone.utc).isoformat()
    hw_ids = {h["legacy"]["source_id"]: h["id"] for h in db.re_homework_tasks.find({"resident_id": rid, "legacy_import": True},
                                                                                     {"id": 1, "legacy.source_id": 1})}
    docs = copy("sts_pillar_assignments", "re_pillar_assignments", rid, assignment, hw_ids, now)
    for a in docs:
        if a["homework_task_id"]:
            db.re_homework_tasks.update_one({"id": a["homework_task_id"]}, {"$set": {"pillar_assignment_id": a["id"]}})
        print("  ", a["pillar_id"], "wk", a["program_week"], a["status"], "· homework linked" if a["homework_task_id"] else "· NO homework match")
    copy("sts_touchpoint_sessions", "re_touchpoint_sessions", rid, touchpoint, hw_ids, now)


if __name__ == "__main__":
    main(sys.argv[1])
