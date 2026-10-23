"""Read-only finance snapshot for all time, a month or a week: balances at the end of the period, inflow/outflow trend,
open items, recent transactions."""
from datetime import date, timedelta
from typing import Optional

from fastapi import APIRouter, Depends

from .common import BUCKETS, C, require_super
from .obligations import summarize_obligations
from .workflow import count_sum


async def _balances(db, upto: str) -> list:
    from .flow import bucket_balances  # noqa: PLC0415
    bal = await bucket_balances(db, upto)
    return [{"bucket": b, "org": bal.get(b, {}).get("org", 0.0), "all": bal.get(b, {}).get("all", 0.0)} for b in BUCKETS]


def _slots(start: date, end: date, step: str) -> list:
    out, d = [], start
    while d <= end:
        e = d if step == "day" else min(d + timedelta(days=6 - d.weekday()), end) if step == "week" else min((d.replace(day=28) + timedelta(days=4)).replace(day=1) - timedelta(days=1), end)
        out.append({"week_start": d.isoformat(), "week_end": e.isoformat(), "inflow": 0.0, "outflow": 0.0, "internal": 0.0})
        d = e + timedelta(days=1)
    return out


async def _trend(rows: list, start: date, end: date, step: str) -> list:
    """Money in / out per slot — the same rules as the Finance Report cards (locked statements included)."""
    from .flow import CAT_KEYS, FLOW  # noqa: PLC0415
    slots = _slots(start, end, step)
    for w in slots:
        agg = {k: {"in": 0.0, "out": 0.0, "count": 0} for k in CAT_KEYS}
        for x in rows:
            if w["week_start"] <= x["effective_date"] <= w["week_end"]:
                agg[x["category"]]["in" if x["direction"] == "credit" else "out"] += x["amount"]
        sm = FLOW["summary"](agg)
        w["inflow"], w["outflow"], w["internal"] = sm["in"], sm["out"], sm["internal"]
    return slots


async def _open_items(db, upto: str) -> list:
    """Still-open items that existed by the end of the period."""
    by = {"created_at": {"$lte": f"{upto}T23:59:59.999999+00:00"}}
    pen = await count_sum(db, "penalties", {"status": "issued", **by}, "amount")
    invs = await db[C["invoices"]].find({"status": {"$in": ["submitted", "approved"]}, **by},
                                        {"_id": 0, "total_amount": 1, "paid_amount": 1}).to_list(20000)
    fee = await summarize_obligations(db, "program_fees", "program_fee", "fee", by)
    rows = [("penalties", "Open penalties", "fin_penalties", pen["count"], pen["amount"]),
            ("invoices", "Pending invoices", "fin_invoicing", len(invs),
             round(sum(i["total_amount"] - i["paid_amount"] for i in invs), 2)),
            ("program_fees", "Open program fees", "fin_program_fees", fee["open_count"], fee["open_balance"])]
    for key, label, kind, coll, st, fld in (
            ("fund_requests", "Pending fund requests", "fin_fund_requests", "fund_requests", "pending", "amount_requested"),
            ("staff_expenses", "Submitted staff expenses", "fin_staff_expenses", "staff_expenses", "submitted", "amount"),
            ("payroll", "Pending payroll runs", "fin_payroll", "payroll", {"$in": ["draft", "approved"]}, "total_net")):
        s = await count_sum(db, coll, {"status": st, **by}, fld)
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
        from .flow import FLOW  # noqa: PLC0415
        rows = await FLOW["card_rows"](start.isoformat(), end.isoformat(), {"voided": {"$ne": True}, "void_of": None})
        recent = sorted(rows, key=lambda x: (x["effective_date"], x["created_at"]), reverse=True)[:20]
        trend = await _trend(rows, start, end, step)
        return {"as_of": end.isoformat(), "label": label, "scope": "week" if week else "month" if month else "all", "step": step,
                "date_from": start.isoformat(), "date_to": end.isoformat(), "balances": await _balances(db, end.isoformat()), "trend": trend,
                "totals": {"inflow": round(sum(w["inflow"] for w in trend), 2), "outflow": round(sum(w["outflow"] for w in trend), 2), "internal": round(sum(w["internal"] for w in trend), 2)},
                "open_items": await _open_items(db, end.isoformat()), "recent": recent}

    return r
