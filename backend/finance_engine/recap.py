"""Read-only finance snapshot: org balances, 30-day weekly trend, open items, recent transactions."""
from collections import defaultdict
from datetime import date, timedelta

from fastapi import APIRouter, Depends

from .common import BUCKETS, C, require_super
from .obligations import summarize_obligations
from .workflow import count_sum


async def _balances(db) -> list:
    agg = defaultdict(lambda: {"org": 0.0, "all": 0.0})
    async for g in db[C["transactions"]].aggregate([
            {"$match": {"excluded_from_balance": {"$ne": True}}},
            {"$group": {"_id": {"b": "$bucket", "org": {"$eq": [{"$ifNull": ["$resident_id", None]}, None]}},
                        "credit": {"$sum": {"$cond": [{"$eq": ["$direction", "credit"]}, "$amount", 0]}},
                        "debit": {"$sum": {"$cond": [{"$eq": ["$direction", "debit"]}, "$amount", 0]}}}}]):
        net = g["credit"] - g["debit"]
        agg[g["_id"]["b"]]["all"] += net
        if g["_id"]["org"]:
            agg[g["_id"]["b"]]["org"] += net
    return [{"bucket": b, "org": round(agg[b]["org"], 2), "all": round(agg[b]["all"], 2)} for b in BUCKETS]


async def _trend(db, today: date) -> list:
    start = today - timedelta(days=29)
    weeks, d = [], start
    while d <= today:
        end = min(d + timedelta(days=6 - d.weekday()), today)
        weeks.append({"week_start": d.isoformat(), "week_end": end.isoformat(), "inflow": 0.0, "outflow": 0.0})
        d = end + timedelta(days=1)
    async for x in db[C["transactions"]].find({"created_at": {"$gte": start.isoformat()}, "excluded_from_balance": {"$ne": True}},
                                              {"_id": 0, "created_at": 1, "amount": 1, "direction": 1}):
        day = x["created_at"][:10]
        w = next((w for w in weeks if w["week_start"] <= day <= w["week_end"]), None)
        if w:
            w["inflow" if x["direction"] == "credit" else "outflow"] += x["amount"]
    return [{**w, "inflow": round(w["inflow"], 2), "outflow": round(w["outflow"], 2)} for w in weeks]


async def _open_items(db) -> list:
    pen = await count_sum(db, "penalties", {"status": "issued"}, "amount")
    invs = await db[C["invoices"]].find({"status": {"$in": ["submitted", "approved"]}},
                                        {"_id": 0, "total_amount": 1, "paid_amount": 1}).to_list(20000)
    rent = await summarize_obligations(db, "rent_roll", "rent_roll", "payment")
    fee = await summarize_obligations(db, "program_fees", "program_fee", "fee")
    rows = [("penalties", "Open penalties", "fin_penalties", pen["count"], pen["amount"]),
            ("invoices", "Pending invoices", "fin_invoicing", len(invs),
             round(sum(i["total_amount"] - i["paid_amount"] for i in invs), 2)),
            ("rent_overdue", "Overdue rent", "fin_rent_roll", rent["overdue_count"], rent["overdue_balance"]),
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
    async def recap(user=Depends(get_user)):
        require_super(user, "view the finance recap")
        today = date.today()
        recent = await db[C["transactions"]].find({}, {"_id": 0}).sort("created_at", -1).to_list(20)
        return {"as_of": today.isoformat(), "balances": await _balances(db), "trend": await _trend(db, today),
                "open_items": await _open_items(db), "recent": recent}

    return r
