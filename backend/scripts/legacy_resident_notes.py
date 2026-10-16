"""Legacy Case Notes import for one resident: the old residents.notes[] array → re_case_notes (memo archives skipped;
memos belong to the Memo Board). Incident notes link to the matching re_incidents record (Conduct card).
Read receipts are skipped (user choice). Re-running adds nothing. Usage: python ... <resident_id>"""
import json
import os
import sys
import uuid
from datetime import datetime, timezone

from dotenv import load_dotenv
from pymongo import MongoClient

load_dotenv("/app/backend/.env")
db = MongoClient(os.environ["MONGO_URL"])[os.environ["DB_NAME"]]
LEGACY = "/app/backend/legacy_cache/residents_export.json"
BY_SOURCE = {"sanctuary_incident": "incident", "ops_event": "operations", "ops_task": "operations", "hound_dog_ping": "operations",
             "bed_assignment": "housing", "intake_flow": "intake"}
BY_KIND = {"incident_archive": "incident", "sts_assignment_archive": "intake", "roadmap_30": "intake", "big_four": "intake", "documents": "general"}
SESSIONS = {"spiritual_counseling", "residential_checkup", "life_skills", "case_management"}


def category(n: dict) -> str:
    if n.get("source_kind") in BY_SOURCE:
        return BY_SOURCE[n["source_kind"]]
    if n.get("kind") in BY_KIND:
        return BY_KIND[n["kind"]]
    if n.get("session_type") in SESSIONS:
        return "case_session"
    return "general"


def incident_link(n: dict, rid: str):
    ids = [x for x in (n.get("incident_id"), n.get("source_id") if n.get("source_kind") == "sanctuary_incident" else None) if x]
    q = {"$or": [{"legacy.source_id": {"$in": ids}}] + ([{"legacy.incident_group_id": n["incident_group_id"]}] if n.get("incident_group_id") else [])}
    if not ids and not n.get("incident_group_id"):
        q = {"legacy.archived_to_note_id": n["id"]}
    inc = db.re_incidents.find_one({"resident_ids": rid, **q}, {"_id": 0, "id": 1})
    return inc["id"] if inc else None


def build(n: dict, rid: str, now: str) -> dict:
    cat = category(n)
    return {
        "id": str(uuid.uuid4()), "resident_id": rid, "body": (n.get("body") or n.get("raw_body") or "").strip(), "category": cat,
        "label": n.get("category") or (n.get("session_type") or "").replace("_", " ") or None, "session_type": n.get("session_type"),
        "title": n.get("title") or n.get("memo_subject") or n.get("incident_summary"),
        "author": {"id": None, "name": n.get("author_name") or n.get("staff_name") or n.get("author_email"), "email": n.get("author_email"),
                   "role": n.get("author_role")},
        "created_at": n.get("at"), "edited_at": n.get("edited_at"),
        "follow_ups": [{"at": f.get("at"), "author": f.get("author_name") or f.get("author_email"), "body": f.get("body")} for f in n.get("follow_ups") or []],
        "incident_id": incident_link(n, rid) if cat == "incident" else None,
        "history": [{"at": now, "actor": {"id": None, "name": "legacy migration", "email": None}, "action": "imported",
                     "note": f"Imported · old label '{n.get('category') or n.get('session_type') or n.get('kind') or '—'}'"}],
        "legacy_import": True,
        "legacy": {"source": "legacy exchange-landing", "collection": "residents.notes", "source_id": n["id"], "kind": n.get("kind"),
                   "source_kind": n.get("source_kind"), "edit_history": n.get("edit_history"), "imported_at": now},
    }


def main(rid: str) -> None:
    now = datetime.now(timezone.utc).isoformat()
    q = next(x for x in json.load(open(LEGACY))["documents"] if x["id"] == rid)
    notes = q.get("notes") or []
    keep = [n for n in notes if n.get("kind") != "memo_archive" and not n.get("deleted_at")]
    done = set(db.re_case_notes.distinct("legacy.source_id", {"resident_id": rid}))
    docs = [build(n, rid, now) for n in keep if n["id"] not in done]
    if docs:
        db.re_case_notes.insert_many([dict(d) for d in docs])
    db.sys_migration_log.insert_one({"run_id": f"notes_{rid[:8]}_{now}", "collection": "residents.notes", "target_collection": "re_case_notes",
                                     "records_read": len(notes), "records_written": len(docs), "unmatched_count": 0,
                                     "skipped_count": len(notes) - len(docs), "skipped_memo_archives": len(notes) - len(keep), "timestamp": now})
    from collections import Counter
    print(f"read {len(notes)} · kept {len(keep)} · written {len(docs)} ·", dict(Counter(d["category"] for d in docs)),
          "· incident links", sum(bool(d["incident_id"]) for d in docs), "of", sum(d["category"] == "incident" for d in docs))


if __name__ == "__main__":
    main(sys.argv[1])
