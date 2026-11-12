"""One paycheck per resident per week: invoice-backed > self-logged / staff / statement > old-portal import.
Lower-trust paychecks in a week that has a verified higher-trust one are archived as superseded and their ledger rows hidden from balances."""
from collections import defaultdict

from .common import C, now
from datetime import date

from .dues import friday

COLL = "fin_pc_truth"
SYSTEM = {"id": "system", "name": "System · paycheck source of truth", "email": None}
TIER_LABEL = {1: "Invoice-backed", 2: "Self-logged / staff / statement", 3: "Old portal import"}


def work_week(p: dict) -> date | None:
    """The Sat→Fri work week the pay period mostly covers (its midpoint's Friday)."""
    try:
        e = date.fromisoformat(str(p["pay_period_end"])[:10])
        s = date.fromisoformat(str(p.get("pay_period_start") or p["pay_period_end"])[:10])
    except (KeyError, TypeError, ValueError):
        return None
    return friday(s + (e - s) / 2) if e >= s else friday(e)


def tier(p: dict) -> int:
    if (p.get("source_info") or {}).get("kind") == "invoice":
        return 1
    if p.get("legacy_import") or p.get("legacy_backfill") or (p.get("legacy") or {}).get("source_id") or (p.get("legacy") or {}).get("id"):
        return 3
    return 2


def _rows_q(p: dict) -> dict:
    ids = list(p.get("ledger_txn_ids") or []) + list(p.get("correction_txn_ids") or [])
    return {"resident_id": p["resident_id"], "$or": [{"reference_id": p["id"]}, {"paycheck_id": p["id"]}, {"id": {"$in": ids}}]}


def _brief(p: dict) -> dict:
    return {"id": p["id"], "tier": tier(p), "source": TIER_LABEL[tier(p)], "status": p.get("status"), "gross_amount": p.get("gross_amount"),
            "employer": p.get("employer"), "pay_period_start": p.get("pay_period_start"), "pay_period_end": p.get("pay_period_end")}


async def plan(db, rid: str | None = None) -> list:
    """[(winner, [losers], week)] for every resident-week where a verified higher-trust paycheck beats lower-trust ones."""
    q = {"status": {"$ne": "voided"}, "source": {"$ne": "outside_income"}, "$or": [{"archived": {"$ne": True}}, {"superseded.auto": True}]}
    if rid:
        q["resident_id"] = rid
    groups = defaultdict(list)
    async for p in db[C["paychecks"]].find(q, {"_id": 0, "history": 0}):
        w = work_week(p)
        if w and p.get("supersede_override") != "keep" and not (p.get("waterfall") or {}).get("order_skipped"):  # out-of-order path never supersedes
            groups[(p["resident_id"], w.isoformat())].append(p)
    from .legacy_mirror import frozen  # noqa: PLC0415
    fz = await frozen(db, rid)
    groups = {k: v for k, v in groups.items() if not (k[0] in fz and k[1] <= fz[k[0]])}  # weeks under an old-portal sync are the old portal's
    out = []
    pins = {x["resident_id"] async for x in db["fin_pay_source_pins"].find({"mode": "self_logs", **({"resident_id": rid} if rid else {})}, {"_id": 0, "resident_id": 1})}
    for (r, week), pcs in groups.items():
        rank = (lambda p: {2: 1, 1: 2}.get(tier(p), tier(p))) if r in pins else tier  # pinned to self-logs: the resident's own logs win
        live = [p for p in pcs if not p.get("archived") or (p.get("superseded") or {}).get("auto")]
        wins = sorted([p for p in live if p.get("status") == "verified"], key=lambda p: (rank(p), p.get("created_at") or ""))
        by_win = defaultdict(list)
        for p in live:  # a paycheck only loses to a better one from the same employer — two jobs in one week both count
            w = next((x for x in wins if rank(x) < rank(p) and same_job(x, p)), None)
            if w:
                by_win[w["id"]].append(p)
        out += [(next(x for x in wins if x["id"] == wid), losers, week) for wid, losers in by_win.items()]
    return out


GENERIC = {"the", "inc", "llc", "co", "and", "of", "services", "service", "cleaning", "enterprises", "solutions", "resort", "grounds", "eng", "home", "manual", "payment", "group", "company"}


def _job(p: dict) -> set:
    from .invoice_match import self_logged  # noqa: PLC0415
    words = {w for w in "".join(c if c.isalnum() else " " for c in (p.get("employer") or "").lower()).split() if w not in GENERIC and len(w) > 1}
    return set() if self_logged(p) else words


def same_job(a: dict, b: dict) -> bool:
    ja, jb = _job(a), _job(b)
    return not ja or not jb or bool(ja & jb)


async def _hide(db, p: dict, winner: dict) -> dict:
    rows = await db[C["transactions"]].find({**_rows_q(p), "excluded_from_balance": {"$ne": True}, "bucket": {"$ne": "penalty"}}, {"_id": 0, "id": 1, "amount": 1, "direction": 1, "bucket": 1}).to_list(2000)
    if rows:
        await db[C["transactions"]].update_many({"id": {"$in": [r["id"] for r in rows]}}, {"$set": {
            "excluded_from_balance": True, "exclusion_reason": "superseded_paycheck", "superseded_by_paycheck": winner["id"], "pc_truth_hidden": True}})
    net = round(sum(r["amount"] if r["direction"] == "credit" else -r["amount"] for r in rows if r["bucket"] != "payroll"), 2)
    return {"hidden_rows": len(rows), "hidden_net": net}


async def _restore(db, p: dict) -> int:
    res = await db[C["transactions"]].update_many({**_rows_q(p), "pc_truth_hidden": True}, {
        "$set": {"excluded_from_balance": False, "exclusion_reason": None}, "$unset": {"superseded_by_paycheck": "", "pc_truth_hidden": ""}})
    return res.modified_count


async def apply(db, rid: str | None = None, run_id: str | None = None) -> dict:
    """Idempotent: supersede new losers, bring back auto-superseded paychecks whose winner is gone, log every resolved week for review."""
    from uuid import uuid4  # noqa: PLC0415
    run_id = run_id or str(uuid4())
    want = await plan(db, rid)
    keep_out = {lo["id"] for _, losers, _ in want for lo in losers}
    restored = 0
    from .legacy_mirror import frozen  # noqa: PLC0415
    fz = await frozen(db, rid)
    q = {"superseded.auto": True, "archived": True, **({"resident_id": rid} if rid else {})}
    async for p in db[C["paychecks"]].find(q, {"_id": 0, "history": 0}):
        w = work_week(p)
        if p["resident_id"] in fz and w and w.isoformat() <= fz[p["resident_id"]]:
            continue
        if p["id"] not in keep_out:
            await _restore(db, p)
            await db[C["paychecks"]].update_one({"id": p["id"]}, {"$set": {"archived": False, "superseded.auto": False, "superseded.restored_at": now()}})
            await db[COLL].update_many({"superseded.id": p["id"], "status": "open"}, {"$set": {"superseded.$[x].restored": True}}, array_filters=[{"x.id": p["id"]}])
            await db[COLL].update_many({"status": "open", "superseded": {"$not": {"$elemMatch": {"restored": {"$ne": True}, "kept": {"$ne": True}}}}, "superseded.id": p["id"]},
                                       {"$set": {"status": "cleared", "cleared_at": now(), "cleared_note": "Winning paycheck no longer valid; the set-aside paycheck counts again"}})
            restored += 1
    resolved = 0
    for winner, losers, week in want:
        fresh = [lo for lo in losers if not (lo.get("superseded") or {}).get("auto")]
        moved = [lo for lo in losers if (lo.get("superseded") or {}).get("auto") and lo["superseded"].get("by") != winner["id"]]
        if not fresh and not moved:
            continue
        done = []
        for lo in moved:
            sp = lo["superseded"]
            await db[C["paychecks"]].update_one({"id": lo["id"]}, {"$set": {"superseded.by": winner["id"], "superseded.winner_tier": tier(winner), "superseded.run_id": run_id}})
            done.append({**_brief(lo), "hidden_rows": sp.get("hidden_rows", 0), "hidden_net": sp.get("hidden_net", 0)})
        for lo in fresh:
            money = await _hide(db, lo, winner)
            note = f"Superseded by {TIER_LABEL[tier(winner)].lower()} paycheck {winner['id'][:8]} (week of {week}, ${winner.get('gross_amount', 0):,.2f})"
            await db[C["paychecks"]].update_one({"id": lo["id"]}, {"$set": {
                "archived": True, "archived_at": now(), "archived_by": SYSTEM, "archive_reason": note,
                "superseded": {"auto": True, "by": winner["id"], "week": week, "tier": tier(lo), "winner_tier": tier(winner), "at": now(), "run_id": run_id, **money}},
                "$push": {"history": {"at": now(), "actor": SYSTEM, "from_status": lo.get("status"), "to_status": lo.get("status"), "note": note}}})
            done.append({**_brief(lo), **money})
        await db[COLL].update_one({"resident_id": winner["resident_id"], "week": week, "status": "open"}, {
            "$setOnInsert": {"id": str(uuid4()), "resident_id": winner["resident_id"], "week": week, "created_at": now(), "status": "open"},
            "$set": {"winner": _brief(winner), "run_id": run_id, "updated_at": now(),
                     "gross_gap": abs((winner.get("gross_amount") or 0) - max(x.get("gross_amount") or 0 for x in done)) > max(0.25 * (winner.get("gross_amount") or 0), 50)},
            "$push": {"superseded": {"$each": done}}}, upsert=True)
        resolved += 1
    return {"run_id": run_id, "weeks_resolved": resolved, "paychecks_superseded": sum(len([lo for lo in ls if not (lo.get("superseded") or {}).get("auto")]) for _, ls, _ in want), "restored": restored}


async def keep(db, pid: str, user: dict) -> dict:
    """Staff undo: this paycheck counts again and is never auto-superseded."""
    p = await db[C["paychecks"]].find_one({"id": pid}, {"_id": 0, "history": 0})
    n = await _restore(db, p) if p else 0
    if p:
        await db[C["paychecks"]].update_one({"id": pid}, {"$set": {"archived": False, "supersede_override": "keep", "superseded.auto": False, "superseded.kept_by": user, "superseded.kept_at": now()},
                                                          "$push": {"history": {"at": now(), "actor": user, "from_status": p.get("status"), "to_status": p.get("status"), "note": "Kept by staff · not a duplicate"}}})
    return {"restored_rows": n}


async def after_change(db, rid: str) -> None:
    """Re-run the hierarchy for one resident after a paycheck is created, verified or voided."""
    out = await apply(db, rid)
    if out["paychecks_superseded"] or out["restored"]:
        from .funding import evaluate  # noqa: PLC0415
        await evaluate(db, SYSTEM, rid, "paycheck source of truth")


async def run_all(db) -> dict:
    out = await apply(db)
    rids = await db[COLL].distinct("resident_id", {"run_id": out["run_id"]})
    from .funding import evaluate  # noqa: PLC0415
    for rid in rids:
        try:
            await evaluate(db, SYSTEM, rid, "paycheck source of truth")
        except Exception:  # noqa: BLE001
            pass
    active = await db.re_residents.count_documents({"status": "active"})
    open_weeks = await db[COLL].count_documents({"status": "open"})
    await db.fin_audit_log.insert_one({"id": out["run_id"], "action": "paycheck_source_of_truth", "by": SYSTEM, "at": now(), **out,
                                       "active_residents_checked": active, "open_review_weeks": open_weeks})
    return {**out, "active_residents_checked": active, "open_review_weeks": open_weeks}


def build(db, get_user):
    from fastapi import APIRouter, Depends, HTTPException  # noqa: PLC0415
    from pydantic import BaseModel  # noqa: PLC0415

    from .common import actor, require_super  # noqa: PLC0415

    class NoteIn(BaseModel):
        note: str | None = None

    r = APIRouter(prefix="/fin/pc-truth", tags=["finance-paycheck-truth"])

    @r.get("")
    async def review(status: str = "open", resident_id: str | None = None, user=Depends(get_user)):  # noqa: ARG001
        q = {**({} if status == "all" else {"status": status}), **({"resident_id": resident_id} if resident_id else {})}
        rows = await db[COLL].find(q, {"_id": 0}).sort([("week", -1)]).to_list(2000)
        names = {x["id"]: f"{x.get('first_name', '')} {x.get('last_name', '')}".strip()
                 async for x in db.re_residents.find({"id": {"$in": list({x["resident_id"] for x in rows})}}, {"_id": 0, "id": 1, "first_name": 1, "last_name": 1})}
        return {"rows": [{**x, "resident_name": names.get(x["resident_id"])} for x in rows], "last_run": await db.fin_audit_log.find_one(
            {"action": "paycheck_source_of_truth"}, {"_id": 0}, sort=[("at", -1)])}

    @r.post("/run")
    async def run(user=Depends(get_user)):
        require_super(user, "re-run the paycheck source-of-truth check")
        return await run_all(db)

    @r.post("/{cid}/reviewed")
    async def reviewed(cid: str, body: NoteIn, user=Depends(get_user)):
        res = await db[COLL].update_one({"id": cid, "status": "open"}, {"$set": {"status": "reviewed", "reviewed_by": actor(user), "reviewed_at": now(), "review_note": body.note}})
        if not res.modified_count:
            raise HTTPException(status_code=404, detail="Already reviewed or not found")
        return {"ok": True}

    @r.post("/{cid}/keep/{pid}")
    async def keep_one(cid: str, pid: str, body: NoteIn, user=Depends(get_user)):
        c = await db[COLL].find_one({"id": cid}, {"_id": 0})
        if not c or c["status"] != "open" or pid not in [x["id"] for x in c.get("superseded") or []]:
            raise HTTPException(status_code=404, detail="That paycheck isn't part of this week's review")
        out = await keep(db, pid, actor(user))
        left = [x for x in c["superseded"] if x["id"] != pid and not x.get("kept")]
        await db[COLL].update_one({"id": cid, "superseded.id": pid}, {"$set": {"superseded.$.kept": True, "superseded.$.kept_by": actor(user), "superseded.$.kept_note": body.note,
                                                                               **({} if left else {"status": "reviewed", "reviewed_by": actor(user), "reviewed_at": now(), "review_note": "All paychecks kept"})}})
        from .funding import evaluate  # noqa: PLC0415
        await evaluate(db, actor(user), c["resident_id"], "superseded paycheck kept")
        return out

    return r


def start(db) -> None:
    """Platform-wide pass in the background on every startup (idempotent: only new conflicts change anything)."""
    import asyncio  # noqa: PLC0415
    import logging  # noqa: PLC0415

    async def go():
        try:
            logging.getLogger(__name__).info("Paycheck source of truth: %s", await run_all(db))
        except Exception:  # noqa: BLE001
            logging.getLogger(__name__).exception("Paycheck source of truth failed")
    asyncio.get_event_loop().create_task(go())
