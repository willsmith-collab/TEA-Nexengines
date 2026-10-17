"""Bulk legacy resident import using the approved Quashawn template. Creates missing residents (active -> active, archived -> exited;
deleted TEST_ records skipped), then runs every per-resident tab import in dependency order. Every step is idempotent.
Usage: python scripts/legacy_bulk_residents.py active|exited|all"""
import importlib
import io
import os
import sys
import traceback
from contextlib import redirect_stdout
from datetime import datetime, timezone

sys.path.insert(0, "/app/backend")
sys.path.insert(0, "/app/backend/scripts")
from dotenv import load_dotenv  # noqa: E402
from pymongo import MongoClient  # noqa: E402

load_dotenv("/app/backend/.env")
from resident_engine.common import C as RC  # noqa: E402
from resident_engine.migrate import _intake, _resident  # noqa: E402

db = MongoClient(os.environ["MONGO_URL"])[os.environ["DB_NAME"]]
ACTOR = {"id": None, "name": "legacy exchange-landing import", "email": None}
STEPS = ["legacy_resident_vocation", "legacy_resident_roadmap", "legacy_resident_calendar", "legacy_resident_lifeskills",
         "legacy_resident_pillars", "legacy_resident_financial", "legacy_resident_fee_buckets", "legacy_resident_documents",
         "legacy_resident_conduct", "legacy_resident_notes"]


def create_missing():
    have = set(db.re_residents.distinct("id"))
    made, skipped = [], []
    for r in db.residents.find({"id": {"$nin": list(have)}}):
        name = f"{r.get('first_name', '')} {r.get('last_name', '')}".strip()
        if r.get("deleted_at") or name.upper().startswith("TEST_"):
            skipped.append(name)
            continue
        active = r.get("status") == "active" and not r.get("archived_at")
        doc = _resident(r, {})
        doc.update(status="active" if active else "exited", legacy_import=True, legacy_status=r.get("status"),
                   legacy_archived_at=r.get("archived_at"), created_by=ACTOR)
        if not active:
            doc.update(status="archived", housing=None, case_manager=None, archive_reason=r.get("archive_reason") if r.get("archive_reason") in ("program_graduation", "left_voluntarily", "non_compliance", "relapse_transfer", "lost_contact") else None, archived_at=r.get("archived_at"), archive_notes=r.get("archive_notes"),)
        db.re_residents.insert_one(doc)
        db[RC["intake"]].insert_one({**_intake(r), "schema_version": "legacy-import", "submitted_by": ACTOR, "reviewed_by": ACTOR})
        made.append((name, doc["status"]))
    return made, skipped


def run(rids):
    mods = {s: importlib.import_module(s) for s in STEPS}
    errors = []
    for n, rid in enumerate(rids, 1):
        for s in STEPS:
            buf = io.StringIO()
            try:
                with redirect_stdout(buf):
                    mods[s].main(rid)
            except SystemExit:
                pass
            except Exception as e:  # noqa: BLE001
                errors.append((rid, s, f"{type(e).__name__}: {e}", traceback.format_exc(limit=3)))
        print(f"[{n}/{len(rids)}] {rid[:8]} done", flush=True)
    return errors


def main():
    scope = sys.argv[1]
    ts = datetime.now(timezone.utc).isoformat()
    made, skipped = create_missing()
    print(f"created {len(made)} residents: {made}\nskipped (deleted/test): {skipped}")
    import subprocess
    print(subprocess.run([sys.executable, "/app/backend/scripts/legacy_fin_import.py"], capture_output=True, text=True).stdout[-1500:])
    flt = {} if scope == "all" else {"status": scope}
    rids = [r["id"] for r in db.re_residents.find(flt, {"id": 1}) if db.residents.find_one({"id": r["id"]}, {"_id": 1})]
    errors = run(rids)
    importlib.import_module("legacy_resident_reviews")
    print(subprocess.run([sys.executable, "/app/backend/scripts/legacy_lifepass_pins.py"], capture_output=True, text=True).stdout[-800:])
    db.sys_migration_log.insert_one({"run_id": f"bulk_{scope}_{ts[:19]}", "collection": "per-resident tabs", "target_collection": "re_*/fin_*/sch_*",
                                     "records_read": len(rids), "records_written": len(rids) - len({e[0] for e in errors}),
                                     "unmatched_count": 0, "skipped_count": len(skipped), "errors": [e[:3] for e in errors], "timestamp": ts})
    print(f"\nRESIDENTS RUN: {len(rids)} · ERRORS: {len(errors)}")
    for e in errors:
        print(" ", e[0][:8], e[1], e[2])


if __name__ == "__main__":
    main()
