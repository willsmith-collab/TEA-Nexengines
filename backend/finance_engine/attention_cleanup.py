"""One-time Needs attention clean-up (approved by the super admin, June 2026), run automatically once per database after
publish. Rules: in each 'Possible duplicate' group, entries with the same wording (ignoring a '[paired with …]' prefix) are
the same item posted twice → keep the original (old-platform row first, else the earliest) and void the rest with a logged
reversal. Groups where every entry has different wording are different items → marked 'It's fine'. Archive moves and the
same text from two different paychecks are left for a person. Marker: sys_migrations id MIGRATION."""
import asyncio
import logging
import re
from collections import defaultdict
from datetime import date

from .common import new_id, now
from .flow import ALL_START, FLOW

log = logging.getLogger("attention_cleanup")
MIGRATION = "attention_cleanup_2026_06"
SYSTEM = {"id": "system:attention-cleanup", "name": "System · Needs attention clean-up", "role": "super_admin"}
PAYREF = ("fin_paychecks", "legacy:paycheck_backfill")
_norm = lambda s: re.sub(r"^\[paired with [^\]]+\]\s*", "", s or "").strip()  # noqa: E731


async def plan(db) -> dict:
    items = [x for x in await FLOW["attention_items"](ALL_START, date.today().isoformat()) if x["kind"] == "duplicate"]
    voids, fine, left = [], [], []
    for x in items:
        rows = await db.fin_transactions.find({"id": {"$in": x["txn_ids"]}}, {"_id": 0, "id": 1, "type": 1, "description": 1, "reference_id": 1,
                                                                             "reference_type": 1, "legacy_import": 1, "created_at": 1, "amount": 1}).to_list(50)
        by = defaultdict(list)
        for r in rows:
            by[_norm(r.get("description"))].append(r)
        if all(len(v) == 1 for v in by.values()):
            fine.append(x["key"])
            continue
        if any(str(r.get("type") or "").startswith("archive_") for r in rows):
            left.append({"key": x["key"], "why": "archive move recorded twice"})
            continue
        extra, why = [], None
        for d, g in by.items():
            if len(g) < 2:
                continue
            refs = {r.get("reference_id") for r in g if r.get("reference_id") and r.get("reference_type") != "statement_import"}
            if len(refs) > 1 and any(r.get("reference_type") in PAYREF for r in g):
                why = "same text from two different paychecks"
                break
            keep = sorted(g, key=lambda r: (not r.get("legacy_import"), r["created_at"]))[0]
            extra += [(r, keep, d) for r in g if r["id"] != keep["id"]]
        if why:
            left.append({"key": x["key"], "why": why})
        else:
            voids += extra
    return {"voids": voids, "fine": fine, "left": left}


async def run(db) -> dict:
    p = await plan(db)
    done, errors = [], []
    for r, keep, d in p["voids"]:
        try:
            await FLOW["void_row"](r["id"], f"Duplicate of entry {keep['id'][:8]} (same resident, day, bucket, amount and text: {d[:80]}) · Needs attention clean-up", SYSTEM)
            done.append({"id": r["id"], "kept": keep["id"], "amount": r["amount"]})
        except Exception as e:  # noqa: BLE001 — one bad row must not stop the rest; it's reported
            errors.append({"id": r["id"], "error": str(getattr(e, "detail", e))[:200]})
    for key in p["fine"]:
        await db.fin_flow_reviews.update_one({"key": key}, {"$set": {"key": key, "note": "Different items on the same day (different descriptions / periods)", "by": SYSTEM, "at": now()}}, upsert=True)
    out = {"voided": len(done), "voided_amount": round(sum(x["amount"] for x in done), 2), "marked_fine": len(p["fine"]), "left_for_review": len(p["left"]), "errors": errors}
    await db.fin_audit_log.insert_one({"id": new_id(), "action": MIGRATION, "by": SYSTEM, "at": now(), **out, "voids": done, "left": p["left"]})
    return out


async def run_once(db) -> None:
    prev = await db.sys_migrations.find_one({"id": MIGRATION})
    if prev and prev.get("status") != "failed":
        return
    res = await db.sys_migrations.update_one({"id": MIGRATION, "status": {"$in": [None, "failed"]}} if prev else {"id": MIGRATION},
                                             {"$set": {"status": "running", "started_at": now()}, "$setOnInsert": {"id": MIGRATION}}, upsert=not prev)
    if not (res.upserted_id or res.modified_count):
        return
    try:
        out = await run(db)
        await db.sys_migrations.update_one({"id": MIGRATION}, {"$set": {"status": "done", "finished_at": now(), "result": out}})
        log.info("Needs attention clean-up done: %s", out)
    except Exception as e:  # noqa: BLE001
        await db.sys_migrations.update_one({"id": MIGRATION}, {"$set": {"status": "failed", "finished_at": now(), "error": str(e)[:500]}})
        log.exception("Needs attention clean-up failed")


def start(db) -> None:
    """Runs in the background after startup so the app comes up right away."""
    asyncio.get_event_loop().create_task(run_once(db))
