"""Read-only finance snapshot for all time, a month or a week: balances at the end of the period, inflow/outflow trend,
open items, recent transactions."""
from collections import defaultdict
from datetime import date, timedelta
from typing import Optional

from fastapi import APIRouter, Depends

from .common import BUCKETS, C, require_super
from .obligations import summarize_obligations
from .workflow import count_sum


async def _balances(db, upto: str) -> list:
    agg = defaultdict(lambda: {"org": 0.0, "all": 0.0})
    async for g in db[C["transactions"]].aggregate([
            {"$match": {"excluded_from_balance": {"$ne": True}, "created_at": {"$lt": upto}}},
            {"$group": {"_id": {"b": "$bucket", "org": {"$eq": [{"$ifNull": ["$resident_id", None]}, None]}},
                        "credit": {"$sum": {"$cond": [{"$eq": ["$direction", "credit"]}, "$amount", 0]}},
                        "debit": {"$sum": {"$cond": [{"$eq": ["$direction", "debit"]}, "$amount", 0]}}}}]):
        net = g["credit"] - g["debit"]
        agg[g["_id"]["b"]]["all"] += net
        if g["_id"]["org"]:
            agg[g["_id"]["b"]]["org"] += net
    return [{"bucket": b, "org": round(agg[b]["org"], 2), "all": round(agg[b]["all"], 2)} for b in BUCKETS]


def _slots(start: date, end: date, step: str) -> list:
    out, d = [], start
    while d <= end:
        e = d if step == "day" else min(d + timedelta(days=6 - d.weekday()), end) if step == "week" else min((d.replace(day=28) + timedelta(days=4)).replace(day=1) - timedelta(days=1), end)
        out.append({"week_start": d.isoformat(), "week_end": e.isoformat(), "inflow": 0.0, "outflow": 0.0})
        d = e + timedelta(days=1)
    return out


async def _trend(db, start: date, end: date, step: str) -> list:
    slots = _slots(start, end, step)
    async for x in db[C["transactions"]].find({"created_at": {"$gte": start.isoformat(), "$lt": (end + timedelta(days=1)).isoformat()}, "excluded_from_balance": {"$ne": True}},
                                              {"_id": 0, "created_at": 1, "amount": 1, "direction": 1}):
        day = x["created_at"][:10]
        w = next((w for w in slots if w["week_start"] <= day <= w["week_end"]), None)
        if w:
            w["inflow" if x["direction"] == "credit" else "outflow"] += x["amount"]
    return [{**w, "inflow": round(w["inflow"], 2), "outflow": round(w["outflow"], 2)} for w in slots]


async def _open_items(db) -> list:
    pen = await count_sum(db, "penalties", {"status": "issued"}, "amount")
    invs = await db[C["invoices"]].find({"status": {"$in": ["submitted", "approved"]}},
                                        {"_id": 0, "total_amount": 1, "paid_amount": 1}).to_list(20000)
    fee = await summarize_obligations(db, "program_fees", "program_fee", "fee")
    rows = [("penalties", "Open penalties", "fin_penalties", pen["count"], pen["amount"]),
            ("invoices", "Pending invoices", "fin_invoicing", len(invs),
             round(sum(i["total_amount"] - i["paid_amount"] for i in invs), 2)),
            ("program_fees", "Open program fees", "fin_program_fees", fee["open_count"], fee["open_balance"])]
    for key, label, kind, coll, st, fld in (
            ("fund_requests", "Pending fund requests", "fin_fund_requests", "fund_requests", "pending", "amount_requested"),
            ("staff_expenses", "Submitted staff expenses", "fin_staff_expenses", "staff_expenses", "submitted", "amount"),
            ("payroll", "Pending payroll runs", "fin_payroll", "payroll", {"$in": ["draft", "approved"]}, "total_net")):
        s = await count_sum(db, coll, {"status": st}, fld)
        rows.append((key, label, kind, s["count"], s["amount"]))
    return [{"key": k, "label": lbl, "window": w, "count": n, "amount": a} for k, lbl, w, n, a in rows]


def build(db, get_user) -> APIRouter:
    r = APIRouter(prefix="/fin/recap", tags=["finance-engine"])

    @r.get("")
    async def recap(month: Optional[str] = None, week: Optional[str] = None, user=Depends(get_user)):
        require_super(user, "view the finance recap")
        from .flow import period  # noqa: PLC0415
        today = date.today()
        if month or week:
            f, t, label, *_ = period(month, week)
            start, end = date.fromisoformat(f), min(date.fromisoformat(t), today)
            step = "day" if week else "week"
        else:
            first = await db[C["transactions"]].find_one({}, {"_id": 0, "created_at": 1}, sort=[("created_at", 1)])
            start, end, label, step = date.fromisoformat(first["created_at"][:10]) if first else today, today, "All time", "month"
        upto = (end + timedelta(days=1)).isoformat()
        q = {"created_at": {"$gte": start.isoformat(), "$lt": upto}} if month or week else {}
        recent = await db[C["transactions"]].find(q, {"_id": 0}).sort("created_at", -1).to_list(20)
        trend = await _trend(db, start, end, step)
        return {"as_of": end.isoformat(), "label": label, "scope": "week" if week else "month" if month else "all", "step": step,
                "date_from": start.isoformat(), "date_to": end.isoformat(), "balances": await _balances(db, upto), "trend": trend,
                "totals": {"inflow": round(sum(w["inflow"] for w in trend), 2), "outflow": round(sum(w["outflow"] for w in trend), 2)},
                "open_items": await _open_items(db), "recent": recent}

    return r
