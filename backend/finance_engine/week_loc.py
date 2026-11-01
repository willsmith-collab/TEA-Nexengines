"""Line of Credit, week by week. Each week's unpaid rent / case management rolls onto the LOC in that week (dated Monday
12:01 AM Eastern). Money that arrives later, above that week's charge, is a repayment in the week it arrived. Nothing a
later week does can change an earlier week. The ledger keeps one 'Weekly LOC' line per week and kind, synced to this plan;
the old arrears lines it replaces are voided (counter-booked on their own date) so balances and history stay intact."""
import asyncio
import logging
import re
from datetime import date, datetime, time, timedelta, timezone
from zoneinfo import ZoneInfo

from .common import C, post_row

log = logging.getLogger("week_loc")
ET = ZoneInfo("America/New_York")
REF = "week_loc"
SYS = {"id": None, "name": "System · weekly Line of Credit"}
LABEL = {"rent": "Rent", "cm": "PACT Fee"}
OLD_REFS = {"legacy:weekly_arrears_auto", "legacy:weekly_arrears_partial", "legacy:portal_paycheck_arrears", "legacy:arrears_materialised",
            "legacy:patch300_weekly_column_override", "legacy:balance_reconciliation", "defer_reversal", "weekly_assessment"}
OLD_DESC = re.compile(r"^(Auto-arrears|Partial arrears|Paycheck arrears|Accrued weekly arrears|Legacy balance reconciliation|Deferred week)")
SIT = re.compile(r"^(Loan|Penalty) added.*(rent|case management|pact fee)", re.I)


def replaced(t: dict) -> bool:
    """Old ways of putting rent / CM arrears on the LOC — the weekly plan books these now."""
    d = t.get("description") or ""
    return t.get("reference_type") in OLD_REFS or bool(OLD_DESC.match(d)) or (t.get("reference_type") == "sit_down_session" and bool(SIT.match(d)))


FRIDAY_FROM = date(2026, 11, 13)  # weeks ending on/after this post on the Friday itself; earlier weeks keep their Monday stamp


def charged_at(w: date) -> str:
    return datetime.combine(w if w >= FRIDAY_FROM else w - timedelta(days=4), time(0, 1), ET).astimezone(timezone.utc).isoformat()


def arrived_at(w: date) -> str:
    return min(datetime.combine(w, time(12, 0), ET).astimezone(timezone.utc), datetime.now(timezone.utc)).isoformat()


def plan(weeks: list) -> dict:
    """weeks: ascending [{week, charge: {rent, cm}, paid: {rent, cm}}] → week → {rent_owed, cm_owed, rent_repaid, cm_repaid}."""
    loc, credit, out = {"rent": 0.0, "cm": 0.0}, {"rent": 0.0, "cm": 0.0}, {}
    for x in weeks:
        row = {}
        for k in ("rent", "cm"):
            avail = x["paid"][k] + credit[k]
            cover = min(avail, x["charge"][k])
            owed, left = x["charge"][k] - cover, avail - cover
            repay = min(left, loc[k])
            credit[k], loc[k] = round(left - repay, 2), round(loc[k] + owed - repay, 2)
            row[f"{k}_owed"], row[f"{k}_repaid"] = round(owed, 2), round(repay, 2)
        out[x["week"]] = row
    return out


def wanted(p: dict) -> dict:
    return {(w.isoformat(), k, d): v[f"{k}_{'owed' if d == 'debit' else 'repaid'}"] for w, v in p.items() for k in ("rent", "cm") for d in ("debit", "credit")
            if v[f"{k}_{'owed' if d == 'debit' else 'repaid'}"] > 0.004}


async def _void(db, t: dict, why: str) -> None:
    """Counter-book on the original's own date so no other week moves (and its Rent / CM pair with it)."""
    row = await post_row(db, SYS, resident_id=t["resident_id"], type="correction", bucket=t["bucket"], amount=t["amount"],
                         direction="credit" if t["direction"] == "debit" else "debit", description=f"Void · {t.get('description') or ''}"[:300],
                         reference_id=t.get("reference_id"), reference_type=t.get("reference_type"), reason=why, original_txn_id=t["id"], void_of=t["id"],
                         created_at=t["created_at"], **{k: t[k] for k in ("dues_week", "adj_field") if t.get(k)})
    await db[C["transactions"]].update_one({"id": t["id"]}, {"$set": {"voided": True, "voided_by_txn": row["id"]}})
    async for p in db[C["transactions"]].find({"pair_of": t["id"], "voided": {"$ne": True}}, {"_id": 0}):
        await _void(db, p, why)


async def _pair(db, rid: str, loan: dict) -> bool:
    return bool(await db[C["transactions"]].find_one({"resident_id": rid, "pair_of": loan["id"], "voided": {"$ne": True}}, {"_id": 1}))


_LOCKS: dict = {}


async def sync(db, rid: str, p: dict, deferred: set = frozenset()) -> dict:
    async with _LOCKS.setdefault(rid, asyncio.Lock()):
        await _charges(db, rid, deferred)
        return await _sync(db, rid, p)


async def _charges(db, rid: str, deferred: set) -> None:
    """A deferred week owes nothing: take back that week's Monday Rent / CM charge (on its own date); un-deferring books it again."""
    async for a in db.fin_assessments.find({"resident_id": rid}, {"_id": 0}):
        t = await db[C["transactions"]].find_one({"id": a["txn_id"]}, {"_id": 0})
        off = (date.fromisoformat(a["week"]), a["kind"]) in deferred
        if t and off and not t.get("voided"):
            await _void(db, t, "Week deferred")
        elif t and not off and t.get("voided"):
            row = await post_row(db, SYS, resident_id=rid, type=t["type"], bucket=t["bucket"], amount=t["amount"], direction=t["direction"],
                                 description=t["description"], reference_type=t.get("reference_type"), reason="Week no longer deferred", created_at=t["created_at"])
            await db.fin_assessments.update_one({"resident_id": rid, "week": a["week"], "kind": a["kind"]}, {"$set": {"txn_id": row["id"]}})


async def _sync(db, rid: str, p: dict) -> dict:
    """Make the ledger's weekly LOC lines equal the plan; void old arrears lines. Weeks that got a Monday charge in Rent / CM
    also move the shortfall out of that bucket (or the repayment into it) so the line is a balanced pair. Returns counts."""
    want, have, n = wanted(p), {}, {"voided_old": 0, "posted": 0, "voided": 0}
    now_ = datetime.now(timezone.utc)
    want = {k: v for k, v in want.items() if k[2] != "debit" or date.fromisoformat(k[0]) < FRIDAY_FROM or datetime.fromisoformat(charged_at(date.fromisoformat(k[0]))) <= now_}  # a week's shortfall books once its charge time arrives
    assessed = {(a["week"], a["kind"]) async for a in db.fin_assessments.find({"resident_id": rid}, {"_id": 0, "week": 1, "kind": 1})}
    async for t in db[C["transactions"]].find({"resident_id": rid, "bucket": "loan", "voided": {"$ne": True}, "void_of": None, "excluded_from_balance": {"$ne": True}}, {"_id": 0}):
        if t.get("reference_type") == REF:
            have.setdefault((t["week_loc_week"], t["week_loc_kind"], t["direction"]), []).append(t)
        elif replaced(t):
            await _void(db, t, "Replaced by the weekly Line of Credit")
            n["voided_old"] += 1
    for key in set(want) | set(have):
        rows = have.get(key, [])
        if len(rows) == 1 and abs(rows[0]["amount"] - want.get(key, 0)) < 0.005 and await _pair(db, rid, rows[0]) == ((key[0], key[1]) in assessed):
            continue
        for t in rows:
            await _void(db, t, "Week recalculated")
            n["voided"] += 1
        if want.get(key):
            w, k, d = key
            wk = date.fromisoformat(w)
            at = charged_at(wk) if d == "debit" else arrived_at(wk)
            desc = f"Weekly LOC · {LABEL[k]} unpaid · week ending {w}" if d == "debit" else f"Weekly LOC repaid · {LABEL[k]} paid above the week's charge · week ending {w}"
            row = await post_row(db, SYS, resident_id=rid, type="loan_taken" if d == "debit" else "loan_repaid", bucket="loan", amount=want[key], direction=d,
                                 description=desc, reference_type=REF, reference_id=f"{rid}:{w}:{k}", week_loc_week=w, week_loc_kind=k, created_at=at)
            if (w, k) in assessed:
                await post_row(db, SYS, resident_id=rid, type="transfer", bucket={"rent": "escrow", "cm": "program_fee"}[k], amount=want[key],
                               direction="credit" if d == "debit" else "debit", description=f"{desc} · {'moved out of' if d == 'debit' else 'paid from'} {LABEL[k]}",
                               reference_type=f"{REF}_pair", reference_id=f"{rid}:{w}:{k}", pair_of=row["id"], week_loc_week=w, week_loc_kind=k, created_at=at)
            n["posted"] += 1
    return n


async def sync_all(db) -> dict:
    from .dues import weeks_for  # noqa: PLC0415
    tot = {"residents": 0}
    for r in await db.re_residents.find({"status": "active"}, {"_id": 0, "id": 1}).to_list(5000):
        try:
            await weeks_for(db, r["id"], sync=True)
            tot["residents"] += 1
        except Exception:  # noqa: BLE001
            log.exception("weekly LOC sync failed for %s", r["id"])
    return tot


async def startup(db) -> None:
    """Background: one-time switch-over log (each active resident's LOC before / after), then keep the weeks synced."""
    from .dues import ledger_loc  # noqa: PLC0415
    key = "week_loc_v1"

    async def run():
        first = not await db.sys_migrations.find_one({"key": key})
        before = dict(await ledger_loc(db)) if first else {}
        while True:
            await sync_all(db)
            if first:
                after = await ledger_loc(db)
                await db.sys_migrations.insert_one({"key": key, "at": datetime.now(timezone.utc).isoformat(), "residents": [
                    {"resident_id": r, "before": round(before.get(r, 0.0), 2), "after": round(after.get(r, 0.0), 2)}
                    for r in set(before) | set(after) if abs(before.get(r, 0.0) - after.get(r, 0.0)) > 0.004]})
                first = False
            await asyncio.sleep(600)
    asyncio.get_event_loop().create_task(run())
