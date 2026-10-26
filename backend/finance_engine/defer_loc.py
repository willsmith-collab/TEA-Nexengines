"""A deferred week adds nothing to the Line of Credit: arrears already booked for that pay period get a matching
correction (only the deferred part — rent and/or CM). Un-deferring voids that correction so the charge comes back."""
import re
from collections import defaultdict
from datetime import date, timedelta

from .common import C, post_row, reverse_row

REF = "defer_reversal"
PREFIX = "Deferred week"
ARREARS = re.compile(r"^(Auto-arrears|Partial arrears|Paycheck arrears|Accrued weekly arrears)")
PERIOD = re.compile(r"pay period (\d{4}-\d{2}-\d{2})")
SYS = {"id": None, "name": "System · deferred week"}


def friday(d: date) -> date:
    return d + timedelta(days=(4 - d.weekday()) % 7)


def period_week(desc: str) -> date | None:
    m = PERIOD.search(desc or "")
    return friday(date.fromisoformat(m.group(1))) if m else None


def _part(desc: str, label: str) -> float | None:
    m = re.search(rf"{label} short \$([\d,]+\.?\d*)", desc or "")
    return float(m.group(1).replace(",", "")) if m else None


def wanted(row: dict, rent: bool, cm: bool) -> float:
    """How much of this arrears row the deferral should take back."""
    if row.get("voided"):
        return 0.0
    r, c = _part(row["description"], "Rent"), _part(row["description"], "CM")
    if r is None and c is None:
        return row["amount"] if rent and cm else 0.0
    return round(min(row["amount"], (r or 0) * rent + (c or 0) * cm), 2)


async def sync(db, user, rid: str, weeks: set | None = None, dry: bool = False) -> list:
    """Bring this resident's defer corrections in line with their deferred weeks. Returns the changes."""
    dfr = defaultdict(set)
    async for d in db.fin_dues_deferrals.find({"resident_id": rid}, {"_id": 0, "week": 1, "kind": 1}):
        dfr[date.fromisoformat(d["week"])].add(d["kind"])
    rows, revs = [], defaultdict(list)
    async for t in db[C["transactions"]].find({"resident_id": rid, "bucket": "loan", "excluded_from_balance": {"$ne": True}}, {"_id": 0}):
        if t.get("reference_type") == REF and not t.get("voided") and t["direction"] == "credit":
            revs[t["original_txn_id"]].append(t)
        elif t["direction"] == "debit" and ARREARS.match(t.get("description") or ""):
            rows.append(t)
    out = []
    for t in rows:
        w = period_week(t["description"])
        if not w or (weeks and w not in weeks):
            continue
        want, have = wanted(t, "rent" in dfr[w], "cm" in dfr[w]), revs.get(t["id"], [])
        if round(sum(x["amount"] for x in have), 2) == want:
            continue
        out.append({"resident_id": rid, "week": w.isoformat(), "txn_id": t["id"], "was": round(sum(x["amount"] for x in have), 2), "now": want, "description": t["description"]})
        if dry:
            continue
        for x in have:
            await reverse_row(db, user, x, "Week no longer deferred", f"Re-opened · {x['description']}")
        if want > 0:
            kinds = " & ".join(k for k, on in (("rent", "rent" in dfr[w]), ("CM", "cm" in dfr[w])) if on)
            await post_row(db, user, resident_id=rid, type="correction", bucket="loan", amount=want, direction="credit",
                           description=f"{PREFIX} · {kinds} deferred · pay period {PERIOD.search(t['description']).group(1)} · takes back arrears",
                           reference_id=t.get("reference_id"), reference_type=REF, reason="Week deferred", original_txn_id=t["id"])
    return out


async def sweep(db, dry: bool = False) -> list:
    """Everyone with deferred weeks (one-time on startup)."""
    out = []
    for rid in await db.fin_dues_deferrals.distinct("resident_id"):
        out += await sync(db, SYS, rid, dry=dry)
    return out


async def startup(db) -> None:
    key = "defer_loc_sweep_v1"
    if await db.sys_migrations.find_one({"key": key}):
        return
    done = await sweep(db)
    await db.sys_migrations.insert_one({"key": key, "changes": len(done), "total": round(sum(x["now"] - x["was"] for x in done), 2)})
