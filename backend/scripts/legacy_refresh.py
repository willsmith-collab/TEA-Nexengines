"""Refresh the local copy of the old site from the live export: every raw collection is upserted by id (new AND changed records),
blobs go to object storage (re-uploaded only when new or changed), and the legacy_cache/*.json files are rewritten.
Usage: python scripts/legacy_refresh.py [comma,separated,collections]"""
import hashlib
import json
import os
import sys
from datetime import datetime, timezone

from bson import json_util

sys.path.insert(0, "/app/backend/scripts")
from legacy_migrate import BLOBS, ORDER, db, fetch, offload_blob  # noqa: E402

CACHE = "/app/backend/legacy_cache"
JSON_CACHE = {"residents": "residents_export.json", "users": "users_export.json", "labor_invoice_slices": "labor_invoice_slices.json",
              "life_timecards": "life_timecards.json", "life_paystubs": "life_paystubs.json", "life_invoices": "life_invoices.json",
              "resident_memos": "resident_memos.json", "labor_invoice_vendors": "labor_invoice_vendors.json",
              "landlord_labor_invoices": "landlord_labor_invoices.json", "landlord_labor_receipts": "landlord_labor_receipts.json"}
BSON_CACHE = {"landlord_invoices": "landlord_invoices.bson.json", "landlord_reimbursables": "landlord_reimbursables.bson.json",
              "escrow_landlord_ledger": "escrow_landlord_ledger.bson.json", "sts_question_nodes": "sts_question_nodes.bson.json"}


def _blob_key(coll, doc):
    raw = doc.get(BLOBS[coll][0])
    return hashlib.sha256(raw.encode()).hexdigest() if isinstance(raw, str) else None


def refresh_collection(name):
    docs = fetch(name)
    new = changed = same = 0
    for d in docs:
        flt = {"id": d["id"]} if d.get("id") else {"_id": d["_id"]}
        old = db[name].find_one(flt)
        if name in BLOBS:
            k = _blob_key(name, d)
            if old and k and old.get("_blob_sha") == k and old.get(BLOBS[name][1]):
                d[BLOBS[name][0]], d[BLOBS[name][1]] = None, old[BLOBS[name][1]]
            elif k:
                offload_blob(name, d)
            d["_blob_sha"] = k or (old or {}).get("_blob_sha")
        if old is None:
            new += 1
        elif {k: v for k, v in old.items() if k != "_id"} != {k: v for k, v in d.items() if k != "_id"}:
            changed += 1
        else:
            same += 1
            continue
        if d.get("id"):
            d.pop("_id", None)
        db[name].replace_one(flt, d, upsert=True)
    return len(docs), new, changed, same, docs


def main():
    ts = datetime.now(timezone.utc).isoformat()
    names = sys.argv[1].split(",") if len(sys.argv) > 1 else list(dict.fromkeys(ORDER + list(JSON_CACHE) + list(BSON_CACHE)))
    for name in names:
        try:
            total, new, changed, same, docs = refresh_collection(name) if name in ORDER else (*[None] * 4, fetch(name))
        except Exception as e:  # noqa: BLE001
            print(f"{name}: FAILED {e}")
            continue
        if name in JSON_CACHE:
            json.dump({"documents": json.loads(json_util.dumps(docs)), "fetched_at": ts}, open(f"{CACHE}/{JSON_CACHE[name]}", "w"), default=str)
        if name in BSON_CACHE:
            open(f"{CACHE}/{BSON_CACHE[name]}", "w").write(json_util.dumps(docs))
        db.sys_migration_log.insert_one({"run_id": f"refresh_{ts[:19]}", "collection": name, "target_collection": name if name in ORDER else "legacy_cache",
                                         "records_read": len(docs), "records_written": (new or 0) + (changed or 0), "new": new, "changed": changed,
                                         "unchanged": same, "timestamp": ts})
        print(f"{name}: {len(docs)} read" + (f" · {new} new · {changed} changed · {same} unchanged" if total is not None else " · cache file written"), flush=True)


if __name__ == "__main__":
    main()
