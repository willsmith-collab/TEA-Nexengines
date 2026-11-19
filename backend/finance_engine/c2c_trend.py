"""NCN Compliance Analysis: a daily snapshot of every resident's NCN-board pills (red / green), what flipped since yesterday,
trend arrows and a progress line. Snapshots are taken each morning at 6 AM ET by the 15-minute SMS cron; the 30 days before
tracking started were rebuilt from history (rent & PACT and employment can't be dated, so those days leave them out)."""
import asyncio
import logging
from datetime import date, datetime, time, timedelta
from typing import Optional
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Depends, HTTPException

from .common import C, RESIDENTS

ET, UTC = ZoneInfo("America/New_York"), ZoneInfo("UTC")
SNAP = "fin_c2c_daily"
AREAS = ["employed", "schedule", "paycheck", "rent_pact", "loc", "checkin", "session", "documents", "baseline", "ncn"]
LABEL = {"employed": "Employed", "schedule": "Schedule", "paycheck": "Paycheck", "rent_pact": "Rent & PACT", "loc": "LOC", "checkin": "Check-in",
         "session": "CM session", "documents": "Docs", "baseline": "Baseline", "ncn": "No NCN"}
log = logging.getLogger("c2c_trend")
_BG: set = set()


def _utc(d: date, end=False) -> str:
    return datetime.combine(d + timedelta(days=1) if end else d, time.min, ET).astimezone(UTC).isoformat()


def prev_friday(day: date) -> date:
    """The Friday before `day` (a Friday looks back a full week)."""
    return day - timedelta(days=((day.weekday() - 4) % 7) or 7)


async def paid_prev_friday(db, rids: list, day: date) -> set:
    """Residents with a paycheck or an invoice line paid in the week ending the previous Friday (Sat→Fri). Never looks at the LOC."""
    from .pay_source import _pc_day  # noqa: PLC0415
    fri = prev_friday(day)
    ws, we = (fri - timedelta(days=6)).isoformat(), fri.isoformat()
    pay = set()
    async for p in db[C["paychecks"]].find({"resident_id": {"$in": rids}, "status": {"$ne": "voided"}, "archived": {"$ne": True}},
                                           {"_id": 0, "resident_id": 1, "pay_date": 1, "for_week": 1, "source_info": 1, "self_reported_at": 1, "created_at": 1,
                                            "invoice_week": 1, "pay_period_end": 1}):
        d = (p.get("invoice_week") or "")[:10] or _pc_day(p)  # the ledger week it counts for (any paycheck, incl. outside income)
        if d and ws <= d <= we:
            pay.add(p["resident_id"])
    inv = [i["id"] async for i in db[C["invoices"]].find({"status": {"$ne": "voided"}, "voided": {"$ne": True}, "archived": {"$ne": True}, "$or": [
        {"pay_date": {"$gte": ws, "$lte": we}}, {"pay_week_override": {"$gte": ws, "$lte": we}}, {"period_end": {"$gte": ws, "$lte": we}}]}, {"_id": 0, "id": 1})]
    pay.update(await db[C["invoice_lines"]].distinct("resident_id", {"invoice_id": {"$in": inv}, "resident_id": {"$in": rids}}))
    return pay


async def pills_on(db, day: date, live: bool) -> dict:
    """{rid: {area: True/False/None}} for active residents on `day` (None = can't be known for a rebuilt day)."""
    res = await db[RESIDENTS].find({"status": {"$nin": ["archived", "inactive", "discharged"]}, "intake_date": {"$lte": day.isoformat() + "T23:59:59"}},
                                   {"_id": 0, "id": 1, "fin_employed": 1, "fin_employer_id": 1}).to_list(2000)
    rids = [r["id"] for r in res]
    sat = day - timedelta(days=(day.weekday() - 5) % 7)
    lo, hi = _utc(sat), _utc(sat + timedelta(days=6), True)
    work = set()
    async for e in db["sch_events"].find({"category": "work", "status": "active", "start_time": {"$gte": lo, "$lt": hi}}, {"_id": 0, "assigned_resident_ids": 1}):
        work.update(e.get("assigned_resident_ids") or [])
    pay = await paid_prev_friday(db, rids, day)
    since, end = (day - timedelta(days=6)).isoformat(), _utc(day, True)  # end of the ET day, as UTC
    checkin = set(await db["re_checkin_answers"].distinct("resident_id", {"resident_id": {"$in": rids}, "submitted_at": {"$gte": since, "$lte": end}}))
    session = set(await db["re_checkins"].distinct("resident_id", {"resident_id": {"$in": rids}, "checkin_date": {"$gte": since, "$lte": day.isoformat()},
                                                                   "status": {"$in": ["submitted", "reviewed"]}}))
    unsigned = set(await db["doc_requests"].distinct("person_id", {"person_type": "resident", "person_id": {"$in": rids}, "sent_at": {"$lte": end},
                                                                    "$or": [{"status": "pending"}, {"status": "signed", "signed_at": {"$gt": end}}]}))
    base = set(await db["c2c_baseline_records"].distinct("resident_id", {"resident_id": {"$in": rids}, "completed_at": {"$lte": end}}))
    ncn = set(await db["fin_penalties"].distinct("resident_id", {"resident_id": {"$in": rids}, "voided": {"$ne": True}, "archived": {"$ne": True}, "issued_at": {"$lte": end},
                                                                 "$or": [{"status": "issued"}, {"reviewed_at": {"$gt": end}}]}))
    rent = {}
    if live:
        from .c2c_compliance import compliance  # noqa: PLC0415
        comp = await compliance(db, rids)
        rent = {k: v["rent_pact"] for k, v in comp.items()}
        loc = {k: v["loc"] for k, v in comp.items()}
        pay = {k for k, v in comp.items() if v["paycheck"]}
    return {r["id"]: {"employed": bool(r.get("fin_employed") and r.get("fin_employer_id")) if live else None, "schedule": r["id"] in work, "paycheck": r["id"] in pay or (live and not (r.get("fin_employed") and r.get("fin_employer_id"))),
                      "rent_pact": rent.get(r["id"]) if live else None, "loc": loc.get(r["id"]) if live else None, "checkin": r["id"] in checkin, "session": r["id"] in session,
                      "documents": r["id"] not in unsigned, "baseline": r["id"] in base, "ncn": r["id"] not in ncn} for r in res}


async def snapshot(db, day: date, live: bool) -> int:
    pills = await pills_on(db, day, live)
    for rid, p in pills.items():
        known = [v for v in p.values() if v is not None]
        await db[SNAP].update_one({"date": day.isoformat(), "resident_id": rid},
                                  {"$set": {"pills": p, "green": sum(known), "red": len(known) - sum(known), "rebuilt": not live, "at": datetime.now(UTC).isoformat()}}, upsert=True)
    return len(pills)


async def rebuild(db, days: int = 30) -> None:
    today = datetime.now(ET).date()
    for n in range(days, 0, -1):
        d = today - timedelta(days=n)
        if not await db[SNAP].find_one({"date": d.isoformat()}, {"_id": 1}):  # only fill missing days; real 6 AM snapshots are never touched
            await snapshot(db, d, live=False)


async def heal(db) -> None:
    """Fill any of the last 30 days that are missing (e.g. lost in a data copy), in the background, one run at a time."""
    since = (datetime.now(ET).date() - timedelta(days=30)).isoformat()
    if len(await db[SNAP].distinct("date", {"date": {"$gte": since}})) >= 31 or any(not t.done() for t in _BG):
        return
    async def run():
        try:
            await rebuild(db)
        except Exception:  # noqa: BLE001
            log.exception("c2c trend heal failed")
    t = asyncio.create_task(run())
    _BG.add(t)
    t.add_done_callback(_BG.discard)


async def morning(db, now: datetime) -> Optional[int]:
    """Called by the 15-minute cron: once a day, from 6 AM ET, take today's live snapshot."""
    t = now.astimezone(ET)
    if t.hour < 6 or await db[SNAP].find_one({"date": t.date().isoformat(), "rebuilt": False}, {"_id": 1}):
        return None
    n = await snapshot(db, t.date(), live=True)
    await heal(db)
    return n


async def startup(db) -> None:
    await db[SNAP].create_index([("date", 1), ("resident_id", 1)], unique=True)
    if not await db.sys_migrations.find_one({"key": "c2c_trend_v2"}):  # v2: Docs pill read sent_at, ET day ends in UTC — rebuild once
        await db.sys_migrations.insert_one({"key": "c2c_trend_v2", "at": datetime.now(UTC).isoformat()})
        await db[SNAP].delete_many({"rebuilt": True})
        async def first():
            try:
                await rebuild(db)
                await snapshot(db, datetime.now(ET).date(), live=True)
            except Exception:  # noqa: BLE001
                log.exception("c2c trend first build failed")
        t = asyncio.create_task(first())
        _BG.add(t)
        t.add_done_callback(_BG.discard)
    else:
        await heal(db)


def _shared(x: dict, p: Optional[dict]) -> tuple:
    """(green − red today, green − red yesterday) over only the pills known on both days, so a rebuilt day compares fairly."""
    if not p:
        return x["green"] - x["red"], None
    keys = [a for a in AREAS if x["pills"].get(a) is not None and p["pills"].get(a) is not None]
    score = lambda q: sum(1 if q["pills"][a] else -1 for a in keys)  # noqa: E731
    return score(x), score(p)


def _arrow(now: float, before: Optional[float]) -> str:
    return "flat" if before is None or abs(now - before) < 0.005 else ("up" if now > before else "down")


def build(db, get_user) -> APIRouter:
    r = APIRouter(prefix="/fin/c2c-trend", tags=["finance-c2c-trend"])

    @r.get("")
    async def trend(days: int = 7, resident_id: Optional[str] = None, user=Depends(get_user)):
        days = max(2, min(days, 92))
        start = (datetime.now(ET).date() - timedelta(days=days - 1)).isoformat()
        flt = {"date": {"$gte": start}, **({"resident_id": resident_id} if resident_id else {})}
        rows = await db[SNAP].find(flt, {"_id": 0}).sort("date", 1).to_list(100000)
        by_day = {}
        for x in rows:
            d = by_day.setdefault(x["date"], {"date": x["date"], "green": 0, "red": 0, "residents": 0, "rebuilt": x.get("rebuilt"), **{a: 0 for a in AREAS}})
            d["green"] += x["green"]
            d["red"] += x["red"]
            d["residents"] += 1
            for a in AREAS:
                d[a] += 1 if x["pills"].get(a) else 0
        series = [{**d, "pct": round(100 * d["green"] / max(d["green"] + d["red"], 1), 1)} for d in by_day.values()]
        dates = sorted(by_day)
        names = {x["id"]: f"{x.get('first_name', '')} {x.get('last_name', '')}".strip() async for x in db[RESIDENTS].find({"id": {"$in": list({x["resident_id"] for x in rows})}},
                                                                                                                     {"_id": 0, "id": 1, "first_name": 1, "last_name": 1})}
        flips, people = [], []
        if dates:
            last = {x["resident_id"]: x for x in rows if x["date"] == dates[-1]}
            prev = {x["resident_id"]: x for x in rows if len(dates) > 1 and x["date"] == dates[-2]}
            for rid, x in last.items():
                p = prev.get(rid)
                red = [LABEL[a] for a in AREAS if p and p["pills"].get(a) is True and x["pills"].get(a) is False]
                green = [LABEL[a] for a in AREAS if p and p["pills"].get(a) is False and x["pills"].get(a) is True]
                if red or green:
                    flips.append({"resident_id": rid, "name": names.get(rid, ""), "turned_red": red, "turned_green": green})
                people.append({"resident_id": rid, "name": names.get(rid, ""), "green": x["green"], "red": x["red"], "pills": x["pills"],
                               "trend": _arrow(*_shared(x, p))})
        flips.sort(key=lambda f: (-len(f["turned_red"]), f["name"]))
        people.sort(key=lambda y: (-y["red"], y["name"]))
        t, y = (series[-1] if series else None), (series[-2] if len(series) > 1 else None)
        if dates and len(dates) > 1:
            pairs = [_shared(x, prev[rid]) for rid, x in last.items() if rid in prev]
            now_s, was_s = sum(a for a, _ in pairs), sum(b for _, b in pairs)
        program = _arrow(now_s, was_s) if dates and len(dates) > 1 and pairs else "flat"
        return {"series": series, "today": t, "yesterday": y, "trend": program,
                "flips": flips, "residents": people, "areas": [[a, LABEL[a]] for a in AREAS]}

    @r.post("/snapshot")
    async def take_now(user=Depends(get_user)):
        if user.get("role") != "super_admin":
            raise HTTPException(status_code=403, detail="Super Admins only")
        return {"residents": await snapshot(db, datetime.now(ET).date(), live=True)}

    return r
