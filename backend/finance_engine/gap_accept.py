"""One-time: accept the ledger value for every old-portal vs ledger gap still "waiting for a decision" (same as "Leave as ledger"),
then recompute each resident's weeks so behind-to-date and the Line of Credit follow the ledger. Demell Cameron Pipkin: Nov 6 week only."""
import asyncio
import logging

from pymongo.errors import DuplicateKeyError

from .common import new_id, now

log = logging.getLogger(__name__)
MIGRATION = "ledger_gap_accept_2026_11"
SYSTEM = {"id": "system", "name": "System · ledger gap clean-up", "role": "super_admin"}
NOTE = "Ledger value accepted as correct · old-portal gap cleared"
ONLY = {"demell cameron pipkin": {"2026-11-06"}}  # this resident: just this week


async def run(db) -> dict:
    from .dues import weeks_for  # noqa: PLC0415
    from .ledger_weeks import DIFF, diff_rows  # noqa: PLC0415
    done, ts = [], now()
    for x in await diff_rows(db):
        if x["decision"] or (x["rent_gap"] <= 0.004 and x["cm_gap"] <= 0.004):
            continue
        weeks = ONLY.get(x["resident"].strip().lower())
        if weeks is not None and x["week"] not in weeks:
            continue
        try:
            await db[DIFF].insert_one({"id": new_id(), "resident_id": x["resident_id"], "week": x["week"], "decision": "leave", "note": NOTE, "by": SYSTEM, "at": ts,
                                       "old_rent": x["old_rent"], "new_rent": x["new_rent"], "old_cm": x["old_cm"], "new_cm": x["new_cm"], "txn_ids": []})
        except DuplicateKeyError:
            continue
        done.append({"resident": x["resident"], "week": x["week"], "rent_gap": x["rent_gap"], "cm_gap": x["cm_gap"], "resident_id": x["resident_id"]})
    for rid in {d["resident_id"] for d in done}:  # decided weeks now roll the Line of Credit on the ledger amount
        await weeks_for(db, rid, sync=True)
    return {"weeks_cleared": len(done), "residents": len({d["resident_id"] for d in done}), "rent_gap": round(sum(d["rent_gap"] for d in done), 2),
            "cm_gap": round(sum(d["cm_gap"] for d in done), 2), "rows": [{k: v for k, v in d.items() if k != "resident_id"} for d in done]}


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
        log.info("Ledger gap clean-up done: %s weeks, %s residents", out["weeks_cleared"], out["residents"])
    except Exception as e:  # noqa: BLE001
        await db.sys_migrations.update_one({"id": MIGRATION}, {"$set": {"status": "failed", "finished_at": now(), "error": str(e)[:500]}})
        log.exception("Ledger gap clean-up failed")


def start(db) -> None:
    asyncio.get_event_loop().create_task(run_once(db))
