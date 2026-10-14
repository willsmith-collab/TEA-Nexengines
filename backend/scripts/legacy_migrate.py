"""One-time append-only legacy migration. Reads the legacy export API; inserts only (never update/delete)."""
import os, sys, uuid, base64, hashlib, json, time
from datetime import datetime, timezone
from concurrent.futures import ThreadPoolExecutor
import requests
from bson import json_util
from pymongo import MongoClient
from pymongo.errors import DuplicateKeyError
from dotenv import load_dotenv

load_dotenv("/app/backend/.env")
sys.path.insert(0, "/app/backend")
from documents import put_object  # noqa: E402

BASE = os.environ["LEGACY_EXPORT_URL"]
HDR = {"X-Export-Token": os.environ["LEGACY_EXPORT_TOKEN"]}
db = MongoClient(os.environ["MONGO_URL"])[os.environ["DB_NAME"]]

ORDER = [
    "residents", "financial_transactions", "overflow_transactions", "savings_withdrawal_requests",
    "resident_manual_redistributions", "resident_spending_log", "conduct_demerit_ledger", "demerit_batches",
    "ledger_entries", "resident_milestones", "c2c_baseline_records", "sts_pillar_assignments",
    "sts_homework_tasks", "sts_touchpoint_sessions", "sts_participant_state", "resident_pillar_touchpoints",
    "life_skills_progress", "program_timeline_reviews", "case_sessions", "resident_memos",
    "ambassador_week_checkins", "spiritual_week_checkins", "room_ready_checkins", "ua_check_ins",
    "resident_note_acknowledgments", "resident_schedule_confirmations", "contact_notes", "sa_ops_notes",
    "sanctuary_incidents", "vocational_placements", "intake_flows", "case_session_payouts",
    "resident_pdf_vault", "document_signatures", "resident_calendar_events", "resident_employment_schedules",
    "resident_employment_demerits", "resident_jobs", "resident_reviews", "resident_financial_literacy",
    "resident_activity_feed", "resident_weekly_column_overrides",
]
# field -> (new path field, extension, content type)
BLOBS = {
    "resident_pdf_vault": ("pdf_b64", "pdf_storage_path", "pdf", "application/pdf"),
    "document_signatures": ("signature_image_data_url", "signature_image_storage_path", "png", "image/png"),
    "residents": ("photo_url", "photo_storage_path", "img", None),
}


def fetch(name):
    docs, page_no = [], 1
    while True:
        for attempt in range(4):
            try:
                r = requests.get(f"{BASE}/api/legacy-export/{name}", headers=HDR,
                                 params={"page": page_no, "limit": 100}, timeout=120)
                r.raise_for_status()
                break
            except requests.RequestException:
                if attempt == 3:
                    raise
        page = json_util.loads(r.text)
        docs += page["documents"]
        page_no += 1
        if not page["has_more"] or not page["documents"]:
            break
    assert len(docs) == page["total"], f"{name}: got {len(docs)} of {page['total']}"
    return docs


def offload_blob(coll, doc):
    """Move inline base64 to Object Storage; returns integrity note or None."""
    field, path_field, ext, ctype = BLOBS[coll]
    raw = doc.get(field)
    if not isinstance(raw, str) or len(raw) < 200:
        return None
    if raw.startswith("data:"):
        header, b64 = raw.split(",", 1)
        ctype = ctype or header[5:].split(";")[0]
    else:
        b64 = raw
    data = base64.b64decode(b64)
    ext = ext if ext != "img" else (ctype.split("/")[-1] or "bin")
    path = f"nex-engines/legacy/{coll}/{doc.get('id') or doc['_id']}.{ext}"
    for attempt in range(5):
        try:
            put_object(path, data, ctype or "application/octet-stream")
            break
        except Exception:
            if attempt == 4:
                raise
            time.sleep(2 ** attempt)
    doc[field] = None
    doc[path_field] = path
    if coll == "resident_pdf_vault" and doc.get("sha256") and hashlib.sha256(data).hexdigest() != doc["sha256"]:
        return "sha256_mismatch"
    return None


def main():
    run_id = os.environ.get("RUN_ID") or f"mig_{datetime.now(timezone.utc):%Y%m%dT%H%M%SZ}_{uuid.uuid4().hex[:6]}"
    only = sys.argv[1].split(",") if len(sys.argv) > 1 else ORDER
    db.sys_migration_log.create_index([("run_id", 1), ("collection", 1)], unique=True)
    existing = set()
    for n in db.list_collection_names():
        for d in db[n].find({}, {"id": 1}):
            existing.add(str(d["_id"]))
            if d.get("id"):
                existing.add(str(d["id"]))
    resident_ids = set(db.re_residents.distinct("id")) | set(db.residents.distinct("id"))
    print("RUN", run_id, flush=True)
    for coll in [c for c in ORDER if c in only]:
        docs = fetch(coll)
        to_write, skipped, unmatched, notes = [], [], [], []
        for d in docs:
            keys = {str(d["_id"])} | ({str(d["id"])} if d.get("id") else set())
            if keys & existing:
                skipped.append({"doc_id": str(d.get("id") or d["_id"]), "reason": "id_already_exists"})
                continue
            to_write.append(d)
        if coll in BLOBS:
            with ThreadPoolExecutor(4) as ex:
                for d, note in zip(to_write, ex.map(lambda x: offload_blob(coll, x), to_write)):
                    if note:
                        notes.append({"doc_id": str(d.get("id") or d["_id"]), "note": note})
        written = 0
        for d in to_write:
            try:
                db[coll].insert_one(d)
            except DuplicateKeyError:
                skipped.append({"doc_id": str(d.get("id") or d["_id"]), "reason": "duplicate_key"})
                continue
            written += 1
            existing.add(str(d["_id"]))
            if d.get("id"):
                existing.add(str(d["id"]))
            if coll == "residents":
                resident_ids.add(d.get("id"))
                continue
            rid = d.get("resident_id") or d.get("ua_resident_id")
            if rid and rid not in resident_ids:
                unmatched.append({"doc_id": str(d.get("id") or d["_id"]), "resident_id": rid})
        now = datetime.now(timezone.utc).isoformat()
        if unmatched or skipped:
            db.sys_migration_exceptions.insert_many(
                [{"run_id": run_id, "collection": coll, "type": "unmatched_resident", **u, "logged_at": now} for u in unmatched]
                + [{"run_id": run_id, "collection": coll, "type": "skipped", **s, "logged_at": now} for s in skipped])
        db.sys_migration_log.insert_one({
            "run_id": run_id, "collection": coll, "source": f"{BASE} (legacy export)", "target_collection": coll,
            "records_read": len(docs), "records_written": written, "unmatched_count": len(unmatched),
            "skipped_count": len(skipped), "blob_offloads": sum(1 for d in to_write if coll in BLOBS and d.get(BLOBS[coll][1])),
            "integrity_notes": notes, "timestamp": now,
        })
        print(json.dumps({"collection": coll, "read": len(docs), "written": written,
                          "unmatched": len(unmatched), "unmatched_residents": len({u["resident_id"] for u in unmatched}),
                          "skipped": len(skipped), "notes": len(notes)}), flush=True)
    print("DONE", run_id, flush=True)


if __name__ == "__main__":
    main()
