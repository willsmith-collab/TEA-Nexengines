"""Legacy Conduct import for one resident: conduct_demerit_ledger (+ demerit_batches for SOAP note/signature) →
re_conduct_ledger, sanctuary_incidents → re_incidents (one per incident group, statuses kept, archived → resolved, no SMS).
Unsigned notices are marked signature 'not_required' (user choice). Re-running adds nothing. Usage: python ... <rid>"""
import os
import sys
import uuid
from datetime import datetime, timezone

from dotenv import load_dotenv
from pymongo import MongoClient

load_dotenv("/app/backend/.env")
db = MongoClient(os.environ["MONGO_URL"])[os.environ["DB_NAME"]]
SRC = "legacy exchange-landing"
SYS = {"id": None, "name": "legacy migration", "email": None}


def demerits(rid: str, now: str) -> tuple:
    batches = {b["id"]: b for b in db.demerit_batches.find({"resident_id": rid}, {"_id": 0})}
    docs = {d["uploaded_at"][:10]: d["id"] for d in db.re_documents.find({"resident_id": rid, "document_type": "demerit_writeup"})}
    rows = [x for x in db.conduct_demerit_ledger.find({"resident_id": rid}, {"_id": 0}) if not x.get("deleted_at") and not x.get("voided_at")]
    done = set(db.re_conduct_ledger.distinct("legacy.source_id", {"resident_id": rid}))
    out = []
    for x in rows:
        if x["id"] in done:
            continue
        b = batches.get(x.get("batch_id")) or {}
        signed = b.get("status") == "signed_locked"
        sig = b.get("resident_signature") or {}
        out.append({
            "id": str(uuid.uuid4()), "resident_id": rid, "incident_at": x.get("incident_at") or x.get("created_at"),
            "infraction_label": x.get("infraction_label"), "infraction_code": x.get("infraction_code"), "tier_label": x.get("infraction_tier_label") or "",
            "manual_section": x.get("manual_section"), "manual_page": x.get("manual_page"), "points": int(x["points"]),
            "notes": b.get("soap_note") or "", "signature_status": "signed" if signed else "not_required",
            "signed_at": sig.get("signed_at") if signed else None, "signer_name": sig.get("typed_name") if signed else None,
            "document_id": docs.get((x.get("created_at") or "")[:10]) if signed else None,
            "recorded_by": {"id": None, "name": b.get("recorded_by_name") or x.get("recorded_by_email"), "email": x.get("recorded_by_email")},
            "voided": False, "created_at": x.get("created_at"),
            "history": [{"at": now, "actor": SYS, "from": None, "to": "recorded",
                         "note": "Imported" + ("" if signed else " · was awaiting signature, marked not required")}],
            "legacy_import": True,
            "legacy": {"source": SRC, "collection": "conduct_demerit_ledger", "source_id": x["id"], "batch_id": x.get("batch_id"),
                       "batch_status": b.get("status"), "pre_score": b.get("pre_score"), "imported_at": now},
        })
    if out:
        db.re_conduct_ledger.insert_many([dict(d) for d in out])
    return len(rows), out


def incidents(rid: str, now: str) -> tuple:
    rows = [i for i in db.sanctuary_incidents.find({"resident_id": rid}, {"_id": 0}) if not i.get("deleted_at")]
    known = set(db.re_residents.distinct("id"))
    done = set(db.re_incidents.distinct("legacy.incident_group_id"))
    props = {p["id"]: p for p in db.re_properties.find({}, {"_id": 0})}
    out = []
    for i in rows:
        gid = i.get("incident_group_id") or i["id"]
        if gid in done:
            continue
        done.add(gid)
        status = "resolved" if i["status"] == "archived" else i["status"]
        p = props.get(i.get("property_id")) or {}
        out.append({
            "id": str(uuid.uuid4()), "property_id": i.get("property_id"), "property_name": p.get("property_name") or p.get("name"),
            "resident_ids": [x for x in [rid, *(i.get("co_resident_ids") or [])] if x in known],
            "incident_date": (i.get("occurred_at") or i.get("created_at"))[:10], "incident_type": i.get("category") or "rule_violation",
            "description": i.get("description") or i.get("summary") or "", "action_taken": "", "severity": i.get("severity"),
            "summary": i.get("summary"), "reported_by": {"id": None, "name": i.get("created_by"), "email": i.get("created_by_email")},
            "status": status, "sms_sent": False, "sms_attempts": [],
            "resolved_by": SYS if status == "resolved" else None, "resolved_at": i.get("archived_at") or i.get("resolved_at") if status == "resolved" else None,
            "resolution_notes": ("Archived on the old platform (filed to case notes)" if i["status"] == "archived" else i.get("resolution_notes")),
            "history": [{"at": now, "actor": SYS, "from": None, "to": status, "note": f"Imported · old status {i['status']}"}],
            "created_at": i.get("created_at"), "legacy_import": True,
            "legacy": {"source": SRC, "collection": "sanctuary_incidents", "source_id": i["id"], "incident_group_id": gid,
                       "group_size": i.get("group_size"), "old_status": i["status"], "archived_to_note_id": i.get("archived_to_note_id"), "imported_at": now},
        })
    if out:
        db.re_incidents.insert_many([dict(d) for d in out])
    return len(rows), out


def main(rid: str) -> None:
    now = datetime.now(timezone.utc).isoformat()
    for name, fn, src, dst in (("demerits", demerits, "conduct_demerit_ledger", "re_conduct_ledger"),
                               ("incidents", incidents, "sanctuary_incidents", "re_incidents")):
        read, out = fn(rid, now)
        db.sys_migration_log.insert_one({"run_id": f"conduct_{name}_{rid[:8]}_{now}", "collection": src, "target_collection": dst,
                                         "records_read": read, "records_written": len(out), "unmatched_count": 0,
                                         "skipped_count": read - len(out), "timestamp": now})
        print(f"{name}: read {read} · written {len(out)}")
    live = list(db.re_conduct_ledger.find({"resident_id": rid, "voided": False}))
    print(f"score {100 - sum(x['points'] for x in live)} · signed {sum(x['signature_status'] == 'signed' for x in live)} · "
          f"linked write-ups {sum(bool(x.get('document_id')) for x in live)}")


if __name__ == "__main__":
    main(sys.argv[1])
