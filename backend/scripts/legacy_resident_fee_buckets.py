"""Backfill the tracking buckets from imported legacy paychecks (verified only; flagged duplicates wait for review).
payroll = gross pay · program_fee = case management taken from the check · penalty = case management still owed
· overhead = labor invoice billed minus paid to the resident. Re-running adds nothing. Usage: python ... <rid> [<rid> ...]"""
import json
import os
import sys
import uuid
from datetime import datetime, timezone

from dotenv import load_dotenv
from pymongo import MongoClient

load_dotenv("/app/backend/.env")
db = MongoClient(os.environ["MONGO_URL"])[os.environ["DB_NAME"]]
ACTOR = {"id": None, "name": "legacy exchange-landing import", "email": None}
REF = "legacy:paycheck_backfill"
SLICES = json.load(open("/app/backend/legacy_cache/labor_invoice_slices.json"))["documents"]


def rows_for(pc: dict, sl) -> list:
    b, end = pc["legacy"]["breakdown"], pc["pay_period_end"]
    wk = f"week ending {end}"
    out = [("payroll", "paycheck_split", "credit", pc["gross_amount"], f"Gross pay · {wk} · {pc.get('employer') or '—'}"),
           ("program_fee", "fee", "credit", b.get("cm_paid") or 0, f"Case management fee from paycheck · {wk}"),
           ("penalty", "penalty", "debit", b.get("cm_arrears") or 0, f"Case management still owed (non-compliance) · {wk}")]
    if sl:
        out.append(("overhead", "fee", "credit", sl["line_bill"] - sl["line_pay"],
                    f"Agency overhead · invoice {sl['parent_short_id']} · billed ${sl['line_bill']:,.2f}, paid him ${sl['line_pay']:,.2f}"))
    return [r for r in out if round(r[3], 2) > 0]


def main(rid: str) -> None:
    ts = datetime.now(timezone.utc).isoformat()
    lit = db.resident_financial_literacy.find_one({"resident_id": rid}, {"_id": 0, "paychecks": 1}) or {"paychecks": []}
    sa = {p["id"]: p.get("sa_paycheck_id") for p in lit["paychecks"]}
    slices = {x["paycheck_id"]: x for x in SLICES if x.get("resident_id") == rid}
    done = {(t["reference_id"], t["bucket"]) for t in db.fin_transactions.find({"resident_id": rid, "reference_type": REF},
                                                                               {"reference_id": 1, "bucket": 1})}
    bal = {}
    for t in db.fin_transactions.find({"resident_id": rid, "excluded_from_balance": {"$ne": True}}, {"bucket": 1, "amount": 1, "direction": 1}):
        bal[t["bucket"]] = bal.get(t["bucket"], 0.0) + (t["amount"] if t["direction"] == "credit" else -t["amount"])
    pcs = sorted(db.fin_paychecks.find({"resident_id": rid, "legacy_import": True, "status": "verified"}, {"_id": 0}),
                 key=lambda p: p["pay_period_end"])
    docs = []
    for pc in pcs:
        for bucket, typ, direction, amt, desc in rows_for(pc, slices.get(sa.get(pc["legacy"]["source_id"]))):
            if (pc["id"], bucket) in done:
                continue
            amt = round(amt, 2)
            bal[bucket] = round(bal.get(bucket, 0.0) + (amt if direction == "credit" else -amt), 2)
            docs.append({"id": str(uuid.uuid4()), "resident_id": rid, "type": typ, "bucket": bucket, "amount": amt,
                         "direction": direction, "description": desc, "reference_id": pc["id"], "reference_type": REF,
                         "reason": None, "original_txn_id": None, "void_of": None, "voided": False, "created_by": ACTOR,
                         "created_at": f"{pc['pay_period_end']}T17:00:00+00:00", "engine_recommendation": "Legacy import",
                         "balance_after": bal[bucket], "legacy_import": True, "excluded_from_balance": False,
                         "exclusion_reason": None, "imported_at": ts})
    if docs:
        db.fin_transactions.insert_many([dict(d) for d in docs])
    db.sys_migration_log.insert_one({"run_id": f"fee_buckets_{rid[:8]}_{ts[:19]}", "collection": "fin_paychecks (legacy, verified)",
                                     "target_collection": "fin_transactions", "records_read": len(pcs), "records_written": len(docs),
                                     "unmatched_count": 0, "skipped_count": 0, "timestamp": ts})
    sums = {}
    for d in docs:
        sums[d["bucket"]] = round(sums.get(d["bucket"], 0) + d["amount"], 2)
    print(f"{rid[:8]} · {len(pcs)} verified paychecks · {len(docs)} rows written · {sums}")


if __name__ == "__main__":
    for r in sys.argv[1:]:
        main(r)
