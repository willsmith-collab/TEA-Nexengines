"""Rent & case management dues. Pay-as-you-earn: every week (ending Friday) in which a resident gets a verified paycheck
owes $175 rent + $125 case management, paid from that paycheck's rent / case_management split. A paycheck counts in the
week it was received (reported date, Eastern time). Weeks with no paycheck aren't charged.
Rent collected is held for the landlord; case management is the program's."""
import math
from collections import defaultdict
from datetime import date, timedelta
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Depends, HTTPException

from .common import C, RESIDENTS, require_super
from typing import Optional

from .flow import period, received_on

RENT, CM = 175.0, 125.0
ET = ZoneInfo("America/New_York")


def received(p: dict) -> date | None:
    try:
        return received_on(p)
    except (TypeError, ValueError, KeyError):
        return _d(p.get("pay_period_end"))


def friday(d: date) -> date:
    return d + timedelta(days=(4 - d.weekday()) % 7)


def _d(v) -> date | None:
    try:
        return date.fromisoformat(str(v)[:10]) if v else None
    except ValueError:
        return None


def weeks(start: date, end: date) -> list:
    out, f = [], friday(start)
    while f <= end:
        out.append(f)
        f += timedelta(days=7)
    return out


async def _residents(db) -> list:
    rows = await db[RESIDENTS].find({}, {"_id": 0, "id": 1, "first_name": 1, "last_name": 1, "status": 1, "intake_date": 1, "created_at": 1, "archived_at": 1}).to_list(5000)
    today = date.today()
    for r in rows:
        r["name"] = f"{r.get('first_name', '')} {r.get('last_name', '')}".strip()
        r["move_in"] = _d(r.get("intake_date")) or _d(r.get("created_at")) or today
        r["until"] = min(today, _d(r.get("archived_at")) or today) if r.get("status") == "archived" else today
        r["weeks"] = weeks(r["move_in"], r["until"])
    return rows


async def _paid(db) -> dict:
    """resident_id → week Friday → {rent, cm}"""
    out = defaultdict(lambda: defaultdict(lambda: {"rent": 0.0, "cm": 0.0}))
    async for p in db[C["paychecks"]].find({"status": "verified", "archived": {"$ne": True}}, {"_id": 0, "resident_id": 1, "split": 1, "pay_period_end": 1, "self_reported_at": 1, "created_at": 1, "legacy_import": 1}):
        s, d = p.get("split") or {}, received(p)
        if d:
            w = out[p["resident_id"]][friday(d)]
            w["rent"] += s.get("rent", 0) or 0
            w["cm"] += s.get("case_management", 0) or 0
    return out


def charged(r: dict, paid: dict) -> list:
    return sorted(w for w in paid if w <= friday(r["until"]))


def _line(r: dict, paid: dict) -> dict:
    n = len(charged(r, paid))
    pr = sum(v["rent"] for v in paid.values())
    pc = sum(v["cm"] for v in paid.values())
    br, bc = round(n * RENT - pr, 2), round(n * CM - pc, 2)
    return {"id": r["id"], "name": r["name"], "status": r["status"], "move_in": r["move_in"].isoformat(), "weeks": n,
            "rent_owed": n * RENT, "rent_paid": round(pr, 2), "weeks_in_program": len(r["weeks"]), "rent_behind": max(br, 0), "rent_weeks_behind": math.ceil(round(max(br, 0) / RENT, 4)),
            "cm_owed": n * CM, "cm_paid": round(pc, 2), "cm_behind": max(bc, 0), "cm_weeks_behind": math.ceil(round(max(bc, 0) / CM, 4))}


def build(db, get_user) -> APIRouter:
    r = APIRouter(prefix="/fin/flow/dues", tags=["finance-flow"])

    @r.get("")
    async def dues(month: Optional[str] = None, week: Optional[str] = None, user=Depends(get_user)):
        require_super(user, "view rent and case management dues")
        f, t = (date.fromisoformat(x) for x in period(month, week)[:2])
        res, paid = await _residents(db), await _paid(db)
        m = {"rent_expected": 0.0, "rent_collected": 0.0, "cm_expected": 0.0, "cm_collected": 0.0}
        for x in res:
            n = sum(1 for w in charged(x, paid.get(x["id"], {})) if f <= w <= t)
            m["rent_expected"] += n * RENT
            m["cm_expected"] += n * CM
        for weeks_paid in paid.values():
            for w, v in weeks_paid.items():
                if f <= w <= t:
                    m["rent_collected"] += v["rent"]
                    m["cm_collected"] += v["cm"]
        rent_all = sum(v["rent"] for wp in paid.values() for w, v in wp.items() if w <= t)
        cm_all = sum(v["cm"] for wp in paid.values() for w, v in wp.items() if w <= t)
        landlord_ids = [v["id"] async for v in db[C["vendors"]].find({"type": "landlord"}, {"_id": 0, "id": 1})]
        checks = [{"id": e["id"], "date": e["occurred_at"][:10], "amount": round(e.get("amount") or 0, 2), "notes": e.get("notes") or "", "legacy": bool(e.get("legacy_import"))}
                  async for e in db["fin_landlord_escrow"].find({"kind": "debit", "voided": {"$ne": True}, "occurred_at": {"$lt": (t + timedelta(days=1)).isoformat()}}, {"_id": 0}).sort("occurred_at", -1)]
        landlord_paid = sum(c["amount"] for c in checks)
        lines = [_line(x, paid.get(x["id"], {})) for x in res if x["status"] == "active"]
        return {"month": month, "week": week and t.isoformat(), "rates": {"rent": RENT, "cm": CM}, "month_totals": {k: round(v, 2) for k, v in m.items()},
                "to_date": {"rent_collected": round(rent_all, 2), "landlord_paid": round(landlord_paid, 2), "owed_to_landlord": round(rent_all - landlord_paid, 2),
                            "landlord_tracked": bool(landlord_ids), "landlord_checks": checks, "cm_collected": round(cm_all, 2)},
                "counts": {"active": len(lines), "rent_unpaid": sum(1 for x in lines if x["rent_weeks_behind"] >= 1), "cm_unpaid": sum(1 for x in lines if x["cm_weeks_behind"] >= 1)},
                "residents": sorted(lines, key=lambda x: -(x["rent_behind"] + x["cm_behind"]))}

    @r.get("/{rid}")
    async def resident_weeks(rid: str, user=Depends(get_user)):
        require_super(user, "view rent and case management dues")
        x = next((y for y in await _residents(db) if y["id"] == rid), None)
        if not x:
            raise HTTPException(status_code=404, detail="Resident not found")
        paid = (await _paid(db)).get(rid, {})
        rows, br, bc = [], 0.0, 0.0
        owed = set(charged(x, paid))
        for w in sorted(set(x["weeks"]) | owed):
            due = w in owed
            v = paid.get(w, {"rent": 0.0, "cm": 0.0})
            br += (RENT if due else 0) - v["rent"]
            bc += (CM if due else 0) - v["cm"]
            rows.append({"week_ending": w.isoformat(), "due": due, "rent_paid": round(v["rent"], 2), "cm_paid": round(v["cm"], 2), "rent_balance": round(br, 2), "cm_balance": round(bc, 2)})
        return {**_line(x, paid), "weeks_detail": rows[::-1]}

    return r
