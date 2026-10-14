"""Reconcile legacy-import balances to the old platform's authoritative figures (read-only GET of the old resident
portal /portal/resident/savings). Appends one labeled adjustment row per resident per bucket (savings, loan) when the
imported ledger differs; never edits existing rows. Idempotent: a re-run posts nothing when balances already match."""
import json
import os
import uuid
from datetime import datetime, timezone

import requests
from dotenv import load_dotenv
from pymongo import MongoClient

load_dotenv("/app/backend/.env")
db = MongoClient(os.environ["MONGO_URL"])[os.environ["DB_NAME"]]
BASE = os.environ["LEGACY_EXPORT_URL"] + "/api"
HDR = {"X-Export-Token": os.environ["LEGACY_EXPORT_TOKEN"]}
ACTOR = {"id": None, "name": "legacy balance reconciliation", "email": None}
SNAP = "/app/backend/legacy_cache/old_portal_balances.json"


def ledger(rid, bucket):
    t = 0.0
    for r in db.fin_transactions.find({"resident_id": rid, "bucket": bucket, "excluded_from_balance": {"$ne": True}},
                                      {"_id": 0, "amount": 1, "direction": 1}):
        t += r["amount"] if r["direction"] == "credit" else -r["amount"]
    return round(t, 2)


def tokens():
    out, page = {}, 1
    while True:
        d = requests.get(f"{BASE}/legacy-export/resident_portal_tokens", headers=HDR, params={"page": page, "limit": 200}, timeout=60).json()
        for t in sorted(d["documents"], key=lambda x: x.get("created_at") or ""):
            if not t.get("revoked_at") and t.get("token"):
                out[t["resident_id"]] = t["token"]
        if not d["has_more"]:
            return out
        page += 1


def main():
    run_id = f"recon_{datetime.now(timezone.utc):%Y%m%dT%H%M%SZ}_{uuid.uuid4().hex[:6]}"
    rids = db.fin_transactions.distinct("resident_id", {"legacy_import": True})
    toks, snap, rows, missing = tokens(), {}, [], []
    for rid in rids:
        if rid not in toks:
            missing.append({"resident_id": rid, "reason": "no_active_portal_token"})
            continue
        r = requests.get(f"{BASE}/portal/resident/savings", params={"token": toks[rid]}, timeout=30)
        if r.status_code != 200:
            missing.append({"resident_id": rid, "reason": f"portal_http_{r.status_code}"})
            continue
        tot = r.json()["totals"]
        snap[rid] = tot
        for bucket, target in (("savings", round(float(tot.get("savings_bucket_balance") or 0), 2)),
                               ("loan", -round(float(tot.get("loan_balance_current") or 0), 2))):
            before = ledger(rid, bucket)
            diff = round(target - before, 2)
            if abs(diff) < 0.005:
                continue
            ts = datetime.now(timezone.utc).isoformat()
            rows.append({
                "id": str(uuid.uuid4()), "resident_id": rid, "type": "adjustment", "bucket": bucket, "amount": abs(diff),
                "direction": "credit" if diff > 0 else "debit",
                "description": f"Legacy balance reconciliation · old platform {bucket} = ${abs(target):,.2f}",
                "reason": "Old platform computed balances in its allocation engine (paychecks − approved withdrawals); "
                          "this row aligns the imported ledger to that figure.",
                "reference_id": run_id, "reference_type": "legacy:balance_reconciliation", "original_txn_id": None,
                "void_of": None, "voided": False, "created_by": ACTOR, "created_at": ts,
                "engine_recommendation": "Legacy import", "balance_after": target, "legacy_import": True,
                "legacy_reconciliation": True, "legacy_target": target, "ledger_before": before,
                "excluded_from_balance": False, "imported_at": ts})
    os.makedirs(os.path.dirname(SNAP), exist_ok=True)
    json.dump({"fetched_at": datetime.now(timezone.utc).isoformat(), "balances": snap}, open(SNAP, "w"), indent=1)
    if rows:
        db.fin_transactions.insert_many(rows)
    if missing:
        db.sys_migration_exceptions.insert_many([{"run_id": run_id, "collection": "fin_transactions", "type": "unreconciled",
                                                  **m, "logged_at": datetime.now(timezone.utc).isoformat()} for m in missing])
    db.sys_migration_log.insert_one({
        "run_id": run_id, "collection": "fin_transactions (balance reconciliation)", "source": "old resident portal /portal/resident/savings (GET)",
        "target_collection": "fin_transactions", "records_read": len(snap), "records_written": len(rows),
        "unmatched_count": len(missing), "skipped_count": 0, "blob_offloads": 0, "integrity_notes": missing,
        "timestamp": datetime.now(timezone.utc).isoformat()})
    print({"run_id": run_id, "residents": len(rids), "balances_fetched": len(snap), "adjustments_written": len(rows),
           "unreconciled": len(missing)})


if __name__ == "__main__":
    main()
