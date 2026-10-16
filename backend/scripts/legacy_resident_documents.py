"""Legacy Documents step for one resident: relabels the bulk-imported re_documents (real names + proper types) and
imports the distinct old-vault paystub/invoice PDFs (resident_pdf_vault, already in object storage) as archived
'paystub' documents. Re-running adds nothing. Usage: python ... <resident_id>"""
import os
import sys
import uuid
from datetime import datetime, timezone

from dotenv import load_dotenv
from pymongo import MongoClient

load_dotenv("/app/backend/.env")
db = MongoClient(os.environ["MONGO_URL"])[os.environ["DB_NAME"]]
SYS = {"id": None, "name": "legacy migration", "email": None, "role": "super_admin"}
TYPE_BY_SOURCE = {"demerit_writeup": "demerit_writeup", "parsed_timesheet": "paystub"}


def hist(frm, to, note, now):
    return {"at": now, "actor": SYS, "from_status": frm, "to_status": to, "note": note}


def relabel(rid: str, now: str) -> int:
    n = 0
    for d in db.re_documents.find({"resident_id": rid, "kind": "signed_agreement", "relabeled_at": None}):
        dtype = TYPE_BY_SOURCE.get(d.get("source_type"), "signed_agreement")
        label = (d.get("file_name") or "Document").rsplit(".pdf", 1)[0].strip().rstrip(",").strip()
        if label == "parsed_timesheet":
            label = f"Parsed timesheet · {datetime.fromisoformat(d['uploaded_at']).strftime('%-m/%-d/%Y')}"
        db.re_documents.update_one({"id": d["id"]}, {
            "$set": {"label": label, "document_type": dtype, "relabeled_at": now,
                     "legacy_original": {"label": d.get("label"), "document_type": d.get("document_type")}},
            "$push": {"history": hist(d.get("status"), d.get("status"), f"Relabelled · '{d.get('label')}'/{d.get('document_type')} → '{label}'/{dtype}", now)}})
        n += 1
    return n


def vault(rid: str, now: str) -> tuple:
    rows = list(db.resident_pdf_vault.find({"resident_id": rid, "deleted_at": None}, {"_id": 0, "pdf_b64": 0}).sort("vaulted_at", 1))
    groups = {}
    for v in rows:
        groups.setdefault(v["sha256"], []).append(v)
    done = set(db.re_documents.distinct("legacy.sha256", {"resident_id": rid, "legacy_import": True}))
    docs = []
    for sha, vs in groups.items():
        if sha in done:
            continue
        first, src = vs[0], vs[0].get("source") or {}
        fname = src.get("original_filename") or first.get("filename") or first.get("title") or f"vault-{first['id'][:8]}.pdf"
        docs.append({
            "id": str(uuid.uuid4()), "resident_id": rid, "document_type": "paystub", "kind": "paystub", "source_type": "legacy_pdf_vault",
            "label": fname.rsplit(".pdf", 1)[0], "file_name": fname,
            "content_type": src.get("original_mime") or "application/pdf", "size_bytes": first.get("byte_size"),
            "storage_path": first["pdf_storage_path"], "file_url": None, "is_phi": False, "status": "archived",
            "archived_at": first.get("archived_at") or now, "archived_by": SYS, "notes": f"Old-platform vault · read by {src.get('model')} · {len(vs)} upload(s) of this file",
            "uploaded_at": first.get("vaulted_at"), "uploaded_by": {"id": None, "name": first.get("uploaded_by_email"), "email": first.get("uploaded_by_email")},
            "created_at": now, "history": [hist(None, "archived", "Imported from the old PDF vault (archived there)", now)],
            "legacy_import": True,
            "legacy": {"source": "legacy exchange-landing", "collection": "resident_pdf_vault", "sha256": sha,
                       "source_ids": [v["id"] for v in vs], "paycheck_ids": [(v.get("source") or {}).get("paycheck_id") for v in vs],
                       "confidence": [(v.get("source") or {}).get("confidence") for v in vs], "imported_at": now},
        })
    if docs:
        db.re_documents.insert_many([dict(d) for d in docs])
    return len(rows), len(groups), docs


def main(rid: str) -> None:
    now = datetime.now(timezone.utc).isoformat()
    n = relabel(rid, now)
    read, distinct, docs = vault(rid, now)
    db.sys_migration_log.insert_one({"run_id": f"documents_{rid[:8]}_{now}", "collection": "resident_pdf_vault",
                                     "target_collection": "re_documents", "records_read": read, "records_written": len(docs),
                                     "unmatched_count": 0, "skipped_count": read - len(docs), "duplicates_collapsed": read - distinct,
                                     "relabeled_existing": n, "timestamp": now})
    print(f"relabelled {n} · vault read {read} · distinct {distinct} · written {len(docs)}")
    for d in docs:
        print("  ", d["uploaded_at"][:10] if d["uploaded_at"] else "", "|", d["label"], "|", d["size_bytes"], "| uploads", len(d["legacy"]["source_ids"]))


if __name__ == "__main__":
    main(sys.argv[1])
