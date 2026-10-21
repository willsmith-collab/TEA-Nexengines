"""Legacy finance import (append-only): legacy `residents` (only those referenced by financial_transactions and
missing from re_residents) -> re_residents, then financial_transactions -> fin_transactions (legacy_import: true).
Rows that are deleted on legacy, attribution-only, income mirrors or amount-less summaries are imported with
excluded_from_balance=True. Usage: RUN_ID=... python scripts/legacy_fin_import.py"""
import os
import sys
import uuid
from datetime import datetime, timezone

from dotenv import load_dotenv
from pymongo import MongoClient

load_dotenv("/app/backend/.env")
sys.path.insert(0, "/app/backend")
from resident_engine.migrate import _intake, _resident  # noqa: E402
from resident_engine.common import C as RC  # noqa: E402

db = MongoClient(os.environ["MONGO_URL"])[os.environ["DB_NAME"]]
ACTOR = {"id": None, "name": "legacy exchange-landing import", "email": None}

# (legacy bucket, legacy type) -> (engine bucket, engine type, direction)
MAP = {
    ("house_loan_balance", "loan_taken"): ("loan", "loan_taken", "debit"),
    ("house_loan_balance", "loan_repaid"): ("loan", "loan_repaid", "credit"),
    ("custody_loan", "loan_apply"): ("loan", "loan_taken", "debit"),
    ("custody_savings", "savings_deposit"): ("savings", "savings_deposit", "credit"),
    ("custody_savings", "credit"): ("savings", "savings_deposit", "credit"),
    ("custody_savings", "custody_savings_baseline_backfill"): ("savings", "savings_deposit", "credit"),
    ("custody_savings", "savings_withdrawal"): ("savings", "savings_withdrawal", "debit"),
    ("custody_savings", "custody_savings_withdrawal"): ("savings", "savings_withdrawal", "debit"),
    ("housing_escrow", "deposit"): ("escrow", "deposit", "credit"),
    ("housing_escrow", "withdrawal"): ("escrow", "withdrawal", "debit"),
    ("resident_received", "deposit"): ("checking", "deposit", "credit"),
    ("resident_received", "adjustment"): ("checking", "adjustment", "credit"),
    ("emergency_contingency", "withdrawal"): ("checking", "withdrawal", "debit"),
    ("discretionary_cash", "withdrawal"): ("checking", "withdrawal", "debit"),
    ("homework_program_fee_allocation", "cm_allocation"): ("program_fee", "fee", "credit"),
    (None, "pay_period_post"): ("payroll", "paycheck_split", "credit"),
}


def now() -> str:
    return datetime.now(timezone.utc).isoformat()


def exclusion(d: dict, mapped: bool):
    if d.get("deleted_at"):
        return "deleted_on_legacy"
    if d.get("attribution_only"):
        return "attribution_only"
    if d.get("amount") is None:
        return "no_amount_summary"
    if d.get("bucket") == "income_earned":
        return "income_mirror"
    return None if mapped else "unmapped_type"


def to_fin(d: dict) -> dict:
    key = (d.get("bucket"), d.get("type"))
    mapped = key in MAP
    bucket, typ, direction = MAP.get(key) or ("payroll", "adjustment", "credit")
    excl = exclusion(d, mapped)
    legacy = {k: v for k, v in d.items() if k != "_id"}
    return {
        "id": d["id"], "resident_id": d.get("resident_id"), "type": typ, "bucket": bucket,
        "amount": d.get("amount") if d.get("amount") is not None else 0.0, "direction": direction,
        "description": d.get("description") or d.get("reason") or f"Legacy {d.get('type')}",
        "reference_id": d.get("source_id") or d.get("source_bill_id"),
        "reference_type": f"legacy:{d.get('source_kind') or d.get('type')}",
        "reason": d.get("reason"), "original_txn_id": None, "void_of": None, "voided": bool(d.get("deleted_at")),
        "created_by": d.get("created_by") if isinstance(d.get("created_by"), dict) else ACTOR,
        "created_at": d.get("created_at") or d.get("at") or d.get("effective_date"),
        "engine_recommendation": "Legacy import", "balance_after": None,
        "legacy_import": True, "legacy_type": d.get("type"), "legacy_bucket": d.get("bucket"), "legacy_kind": d.get("kind"),
        "legacy_object_id": str(d["_id"]), "excluded_from_balance": bool(excl), "exclusion_reason": excl,
        "imported_at": now(), "legacy": legacy,
    }


def log(run_id, coll, target, read, written, unmatched, skipped, extra=None):
    db.sys_migration_log.insert_one({
        "run_id": run_id, "collection": coll, "source": "preview legacy copy (financial_transactions / residents)",
        "target_collection": target, "records_read": read, "records_written": written, "unmatched_count": unmatched,
        "skipped_count": skipped, "blob_offloads": 0, "integrity_notes": [], "timestamp": now(), **(extra or {})})


def main():
    run_id = os.environ.get("RUN_ID") or f"fin_{datetime.now(timezone.utc):%Y%m%dT%H%M%SZ}_{uuid.uuid4().hex[:6]}"
    print("RUN", run_id)
    re_ids = set(db.re_residents.distinct("id"))
    need = set(db.financial_transactions.distinct("resident_id")) - re_ids
    src = list(db.residents.find({"id": {"$in": list(need)}}))
    written = 0
    for r in src:
        doc = _resident(r, {})
        doc.update(status="archived", housing=None, case_manager=None, legacy_import=True, archive_reason=r.get("archive_reason") if r.get("archive_reason") in ("program_graduation", "left_voluntarily", "non_compliance", "relapse_transfer", "lost_contact") else None, archived_at=r.get("archived_at"), archive_notes=r.get("archive_notes"),
                   legacy_status=r.get("status"), legacy_archived_at=r.get("archived_at"),
                   legacy_deleted_at=r.get("deleted_at"), created_by=ACTOR)
        if db.re_residents.find_one({"id": doc["id"]}, {"_id": 1}):
            continue
        db.re_residents.insert_one(doc)
        db[RC["intake"]].insert_one({**_intake(r), "schema_version": "legacy-import", "submitted_by": ACTOR, "reviewed_by": ACTOR})
        written += 1
    log(run_id, "residents", "re_residents", len(src), written, 0, len(src) - written)
    print({"residents_read": len(src), "re_residents_written": written})

    re_ids = set(db.re_residents.distinct("id"))
    existing = set(db.fin_transactions.distinct("id"))
    rows = list(db.financial_transactions.find({}))
    out, skipped, unmatched = [], [], []
    for d in rows:
        if d["id"] in existing:
            skipped.append({"doc_id": d["id"], "reason": "id_already_exists"})
            continue
        if d.get("deleted_at"):  # deleted on the old platform: never imported
            continue
        f = to_fin(d)
        if f["resident_id"] not in re_ids:
            unmatched.append({"doc_id": d["id"], "resident_id": f["resident_id"]})
        out.append(f)
    if out:
        db.fin_transactions.insert_many(out, ordered=False)
    ts = now()
    if unmatched or skipped:
        db.sys_migration_exceptions.insert_many(
            [{"run_id": run_id, "collection": "financial_transactions", "type": "unmatched_resident", **u, "logged_at": ts} for u in unmatched]
            + [{"run_id": run_id, "collection": "financial_transactions", "type": "skipped", **s, "logged_at": ts} for s in skipped])
    counted = sum(1 for f in out if not f["excluded_from_balance"])
    reasons = {}
    for f in out:
        reasons[f["exclusion_reason"] or "counted"] = reasons.get(f["exclusion_reason"] or "counted", 0) + 1
    log(run_id, "financial_transactions", "fin_transactions", len(rows), len(out), len(unmatched), len(skipped),
        {"counted_in_balances": counted, "excluded_breakdown": reasons})
    print({"fin_read": len(rows), "fin_written": len(out), "unmatched": len(unmatched), "skipped": len(skipped),
           "counted_in_balances": counted, "breakdown": reasons})


if __name__ == "__main__":
    main()
