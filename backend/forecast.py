"""Forecast Report (Program Stats): where every tracked figure stands now, projected to a chosen horizon from history
(12-week average + full-history growth trend + money already in the pipeline). Super admins and every partner see all of it.
Gaps — figures with no data or that the platform can't yet calculate — are listed so they can be fixed."""
import calendar
import io
from collections import defaultdict
from datetime import date, datetime, timedelta, timezone
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import Response

from finance_engine.dues import CM, LANDLORD_START, RENT, due, _deferred, _paid, _residents, apply_moves

Horizon = Literal["eom", "eonm", "eoy", "3y", "5y"]
LABELS = {"eom": "End of This Month", "eonm": "End of Next Month", "eoy": "End of Year", "3y": "3 Years Out", "5y": "5 Years Out"}
RECENT = 12  # weeks in the "recent average"
PHI = 0.98  # trend damping per week
FLOOR = 0.5  # resident activity never projects below half its recent weekly average


def _end(h: str, today: date) -> date:
    if h == "eom":
        return today.replace(day=calendar.monthrange(today.year, today.month)[1])
    if h == "eonm":
        y, m = (today.year + 1, 1) if today.month == 12 else (today.year, today.month + 1)
        return date(y, m, calendar.monthrange(y, m)[1])
    if h == "eoy":
        return date(today.year, 12, 31)
    yrs = 3 if h == "3y" else 5
    return today.replace(year=today.year + yrs) if not (today.month == 2 and today.day == 29) else date(today.year + yrs, 2, 28)


def _day(v) -> date | None:
    try:
        return datetime.fromisoformat(str(v).replace("Z", "+00:00")[:19]).date() if v else None
    except ValueError:
        try:
            return date.fromisoformat(str(v)[:10])
        except ValueError:
            return None


def _monday(d: date) -> date:
    return d - timedelta(days=d.weekday())


def _series(points: list, today: date) -> list:
    """Weekly totals (oldest → newest, through this week) from (date, amount) points."""
    by = defaultdict(float)
    for d, a in points:
        if d and d <= today:
            by[_monday(d)] += a
    if not by:
        return []
    start, end = min(by), _monday(today)
    weeks = []
    while start <= end:
        weeks.append(round(by.get(start, 0.0), 2))
        start += timedelta(days=7)
    return weeks


def _project(weeks: list, n_weeks: float, floor: float = 0.0) -> dict:
    """Recent average + least-squares weekly trend over the whole history, summed over the horizon (never below zero per week)."""
    if not weeks:
        return {"weekly_avg": None, "trend_per_week": None, "projected": None, "history_weeks": 0}
    recent = weeks[-RECENT:]
    avg = sum(recent) / len(recent)
    n = len(weeks)
    slope = 0.0
    if n >= 4:
        mx, my = (n - 1) / 2, sum(weeks) / n
        den = sum((i - mx) ** 2 for i in range(n))
        slope = sum((i - mx) * (w - my) for i, w in enumerate(weeks)) / den if den else 0.0
    full = int(n_weeks)
    cap = 3 * max(max(weeks), avg, 0.0)  # a projected week never exceeds 3× the best week on record
    def wk(k):  # damped trend (φ=0.98): growth slows over time instead of compounding forever
        return min(cap, max(floor * avg, 0.0, avg + slope * PHI * (1 - PHI ** k) / (1 - PHI)))
    total = sum(wk(k) for k in range(1, full + 1)) + wk(full + 1) * (n_weeks - full)
    return {"weekly_avg": round(avg, 2), "trend_per_week": round(slope, 2), "projected": round(total, 2), "history_weeks": n}


def build(db, get_user) -> APIRouter:
    r = APIRouter(prefix="/forecast", tags=["forecast"])

    def allowed(user) -> None:
        if user.get("role") == "super_admin" or (user.get("role") == "partner_user" and user.get("partner_id")):
            return
        raise HTTPException(status_code=403, detail="The Forecast Report is for super admins and partners")

    async def tx_points(match: dict) -> list:
        return [(_day(t.get("created_at")), float(t.get("amount") or 0))
                async for t in db.fin_transactions.find({"voided": {"$ne": True}, "void_of": None, **match}, {"_id": 0, "created_at": 1, "amount": 1})]

    async def dues_weeks(today: date) -> dict:
        """(week Friday, amount) points for rent / PACT Fee owed and paid, from the weekly dues board."""
        res = await _residents(db)
        paid, dfr = await _paid(db), await _deferred(db)
        from finance_engine.statements import statement_paid  # noqa: PLC0415
        await statement_paid(db, paid)
        await apply_moves(db, paid)
        out = {"rent_due": [], "cm_due": [], "rent_paid": [], "cm_paid": [], "rent_pending": [], "cm_pending": [], "rent_deferred": [], "cm_deferred": []}
        for x in res:
            dx = dfr.get(x["id"], set())
            for w in x["weeks"]:
                for k, rate in (("rent", RENT), ("cm", CM)):
                    if w <= today:
                        out[f"{k}_due" if (w, k) not in dx else f"{k}_deferred"].append((w, rate if (w, k) in dx else due((paid.get(x["id"]) or {}).get(w), k)))
        for wp in paid.values():  # same totals as the dues board: every settled week, rent from the landlord start date
            for w, v in wp.items():
                for k in ("rent", "cm"):
                    if w <= today and not (k == "rent" and w < LANDLORD_START):
                        out[f"{k}_paid"].append((w, float(v[k] or 0)))
                        out[f"{k}_pending"].append((w, float(v[f"{k}_pending"] or 0)))
        return out

    async def compute(h: str) -> dict:
        today = datetime.now(timezone.utc).date()
        end = _end(h, today)
        n_weeks = max(0.0, (end - today).days / 7)
        gaps, sections = [], []
        done = today - timedelta(days=today.weekday() + 1)  # last complete week (ends Sunday) — the week in progress would drag averages down

        def money_metric(key, label, points, note="", upto=None, kind="money"):
            weeks = _series(points, upto or done)
            p = _project(weeks, n_weeks, FLOOR if kind == "flow" else 0.0)
            if kind == "flow" and p["projected"] is not None:
                p["projected"] = float(round(p["projected"]))
            to_date = round(sum(a for d, a in points if d and d <= today), 2)
            ytd = round(sum(a for d, a in points if d and d.year == today.year and d <= today), 2)
            if not points:
                gaps.append(f"{label}: no records yet, so nothing can be projected.")
            elif p["history_weeks"] < 4:
                gaps.append(f"{label}: only {p['history_weeks']} week(s) of history — the growth trend is not reliable yet.")
            return {"key": key, "label": label, "kind": kind, "to_date": to_date, "ytd": ytd, **p, "note": note}

        # Residents
        res = [x async for x in db.re_residents.find({}, {"_id": 0, "status": 1, "intake_date": 1, "created_at": 1, "archived_at": 1})]
        active = sum(1 for x in res if x.get("status") == "active")
        ins = [(_day(x.get("intake_date") or x.get("created_at")), 1.0) for x in res]
        outs = [(_day(x.get("archived_at")), 1.0) for x in res if x.get("status") == "archived"]
        missing_out = sum(1 for x in res if x.get("status") == "archived" and not x.get("archived_at"))
        if missing_out:
            gaps.append(f"Residents: {missing_out} archived resident(s) have no move-out date, so turnover is understated.")
        pin, pout = _project(_series(ins, today), n_weeks), _project(_series(outs, today), n_weeks)
        rate = (pout["weekly_avg"] or 0) / active if active else 0  # share of residents who move out each week
        occ, per_wk = float(active), (pin["projected"] or 0) / n_weeks if n_weeks else 0
        occ_path = []  # projected residents living there in each week ahead
        for _ in range(int(round(n_weeks))):
            occ = max(0.0, occ + per_wk - rate * occ)
            occ_path.append(occ)
        proj_active = round(occ)
        pout = {**pout, "projected": round(max(0.0, active + (pin["projected"] or 0) - occ), 2)}
        gaps.append("Residents: no bed capacity is recorded, so projected occupancy isn't capped at the number of beds.")
        stays = [(_day(x.get("archived_at")) - _day(x.get("intake_date") or x.get("created_at"))).days for x in res
                 if x.get("status") == "archived" and _day(x.get("archived_at")) and _day(x.get("intake_date") or x.get("created_at"))]
        turnover = round((pout["weekly_avg"] or 0) * 52 / active * 100, 1) if active else None
        sections.append({"title": "Residents", "rows": [
            {"label": "Active residents (occupancy)", "kind": "count", "now": active, "projected_value": proj_active},
            {"label": "Move-ins (avg per week now · total by horizon)", "kind": "rate", "now": pin["weekly_avg"], "trend_per_week": pin["trend_per_week"], "projected": pin["projected"]},
            {"label": "Move-outs (avg per week now · total by horizon)", "kind": "rate", "now": pout["weekly_avg"], "trend_per_week": pout["trend_per_week"], "projected": pout["projected"]},
            {"label": "Annualized turnover", "kind": "pct", "now": turnover},
            {"label": "Average stay (days)", "kind": "count", "now": round(sum(stays) / len(stays)) if stays else None}]})
        if not stays:
            gaps.append("Residents: no completed stays with both move-in and move-out dates — average stay can't be calculated.")

        # Rent & PACT Fee — read from the weekly dues board (same source staff use)
        dues_rows = await dues_weeks(today)
        loc_out = await tx_points({"bucket": "loan", "direction": "debit", "type": "loan_taken"})
        loc_in = await tx_points({"bucket": "loan", "direction": "credit", "type": {"$in": ["loan_repaid"]}})
        loc_net_all = await db.fin_transactions.aggregate([{"$match": {"voided": {"$ne": True}, "void_of": None, "bucket": "loan"}},
                                                          {"$group": {"_id": "$direction", "s": {"$sum": "$amount"}}}]).to_list(5)
        loc_bal = round(sum(g["s"] for g in loc_net_all if g["_id"] == "debit") - sum(g["s"] for g in loc_net_all if g["_id"] == "credit"), 2)
        gaps.append("Line of credit: outstanding balance is the net of all loan ledger rows (draws minus repayments and corrections); "
                    "the per-resident line-of-credit engine isn't summed here yet.")
        dues_out, last_fri = [], today - timedelta(days=(today.weekday() - 4) % 7)  # dues weeks end Friday: count complete weeks only
        for k, name, rate in (("rent", "Rent", RENT), ("cm", "PACT Fee", CM)):
            charged = money_metric(f"{'pact' if k == 'cm' else k}_charged", f"{name} charged (${rate:,.0f} × residents each week)", dues_rows[f"{k}_due"], upto=last_fri)
            collected = money_metric(f"{'pact' if k == 'cm' else k}_collected", f"{name} collected", dues_rows[f"{k}_paid"], upto=last_fri)
            due_w = _series(dues_rows[f"{k}_due"], last_fri)[-RECENT:]
            paid_w = _series(dues_rows[f"{k}_paid"] + dues_rows[f"{k}_pending"], last_fri)[-RECENT:]  # pending = employer money already on its way
            dfr_w = sum(a for d, a in dues_rows[f"{k}_deferred"] if d and d <= last_fri and _monday(d) >= _monday(last_fri) - timedelta(weeks=len(due_w) - 1))
            share = sum(due_w) / (sum(due_w) + dfr_w) if sum(due_w) else 1.0  # recent share of resident-weeks not deferred
            coll_rate = min(1.0, sum(paid_w) / sum(due_w)) if sum(due_w) else 0.0
            path = occ_path + [occ_path[-1] if occ_path else float(active)] * (n_weeks > len(occ_path))
            frac = [1.0] * len(occ_path) + [n_weeks - len(occ_path)] * (n_weeks > len(occ_path))
            charged["projected"] = round(sum(o * f * rate * min(share, 1.0) for o, f in zip(path, frac)), 2)
            last = due_w[-1] if due_w else 0.0
            charged["note"] = (f"latest week: {round(last / rate)} residents × ${rate:,.0f} = ${last:,.0f} · recent avg is the last {len(due_w)} weeks; "
                               f"projected = projected residents each week × ${rate:,.0f} (deferred weeks excluded)")
            collected["projected"] = round(charged["projected"] * coll_rate, 2)
            collected["note"] = f"projected charged × {coll_rate * 100:.1f}% recent collection rate (last {len(due_w)} weeks, settled + pending employer pay)"
            dues_out += [collected, charged]
        sections.append({"title": "Rent & PACT Fee", "rows": dues_out})
        loc_draw, loc_rep = money_metric("loc_draw", "Line of credit drawn", loc_out), money_metric("loc_repaid", "Line of credit repaid", loc_in)
        loc_proj = round(max(0.0, loc_bal + (loc_draw["projected"] or 0) - (loc_rep["projected"] or 0)), 2)
        sections.append({"title": "Line of Credit", "rows": [{"label": "Outstanding balance", "kind": "money_bal", "now": loc_bal, "projected_value": loc_proj}, loc_draw, loc_rep]})

        # Paychecks
        pcs = [x async for x in db.fin_paychecks.find({"status": {"$ne": "voided"}, "archived": {"$ne": True}},
                                                      {"_id": 0, "status": 1, "gross_amount": 1, "vendor_received_at": 1, "created_at": 1, "for_week": 1})]
        ver = [(_day(x.get("vendor_received_at") or x.get("for_week") or x.get("created_at")), float(x.get("gross_amount") or 0)) for x in pcs if x.get("status") == "verified"]
        pend = [x for x in pcs if x.get("status") in ("pending_verification", "flagged")]
        sections.append({"title": "Paychecks", "rows": [money_metric("pc_verified", "Verified paychecks (gross)", ver),
                         {"label": "Waiting for verification / flagged", "kind": "count", "now": len(pend), "amount": round(sum(float(x.get("gross_amount") or 0) for x in pend), 2)}]})

        # Employer invoices (receivable) and landlord invoices (payable)
        inv = [x async for x in db.fin_invoices.find({"status": {"$ne": "voided"}}, {"_id": 0, "flow": 1, "status": 1, "total_amount": 1, "paid_amount": 1, "invoice_date": 1, "pay_date": 1})]
        def inv_rows(flow, label):
            xs = [x for x in inv if (x.get("flow") or "receivable") == flow]
            appr = [x for x in xs if x.get("status") == "approved"]
            out_bal = round(sum((x.get("total_amount") or 0) - (x.get("paid_amount") or 0) for x in xs if x.get("status") != "paid"), 2)
            due_by = round(sum((x.get("total_amount") or 0) - (x.get("paid_amount") or 0) for x in xs if x.get("status") != "paid" and (_day(x.get("pay_date")) or today) <= end), 2)
            billed = money_metric(f"{flow}_billed", f"{label} billed", [(_day(x.get("invoice_date")), float(x.get("total_amount") or 0)) for x in xs])
            paid = money_metric(f"{flow}_paid", f"{label} paid", [(_day(x.get("pay_date") or x.get("invoice_date")), float(x.get("paid_amount") or 0)) for x in xs if x.get("paid_amount")])
            if paid.get("projected") is not None:  # can't collect more than is owed now plus what will be billed
                paid["projected"] = round(min(paid["projected"], out_bal + (billed.get("projected") or 0)), 2)
            return [{"label": f"{label}: approved, not yet paid", "kind": "count", "now": len(appr), "amount": round(sum((x.get('total_amount') or 0) - (x.get('paid_amount') or 0) for x in appr), 2)},
                    {"label": f"{label}: paid", "kind": "count", "now": sum(1 for x in xs if x.get("status") == "paid")},
                    {"label": f"{label}: outstanding balance (pipeline)", "kind": "money_bal", "now": out_bal, "projected_value": due_by, "note": "due on or before the horizon"},
                    billed, paid], due_by
        emp_rows, emp_due = inv_rows("receivable", "Employer invoices")
        ll_rows, _ = inv_rows("payable", "Landlord invoices")
        # Landlord money: same source as the Rent page — rent charged to residents vs every landlord check since the landlord start date
        ll_ids = [v["id"] async for v in db.fin_vendors.find({"type": "landlord"}, {"_id": 0, "id": 1})]
        checks = [(_day(e.get("occurred_at")), float(e.get("amount") or 0)) async for e in db.fin_landlord_escrow.find(
            {"kind": "debit", "voided": {"$ne": True}, "archived": {"$ne": True}, "occurred_at": {"$gte": LANDLORD_START.isoformat()},
             "$or": [{"vendor_id": {"$in": ll_ids}}, {"vendor_id": None}]}, {"_id": 0, "amount": 1, "occurred_at": 1})]
        rent_c_row, rent_a_row = dues_out[0], dues_out[1]
        ll_billed = money_metric("payable_billed", "Rent owed to landlord ($175 × residents each week)", [x for x in dues_rows["rent_due"] if x[0] >= LANDLORD_START], upto=last_fri)
        ll_billed.update(projected=rent_a_row["projected"], note=f"since {LANDLORD_START.isoformat()} · projected = projected rent charged")
        ll_paid = money_metric("payable_paid", "Paid to landlord (checks, same as the Rent page)", checks)
        owed_now = round(rent_c_row["to_date"] - ll_paid["to_date"], 2)
        ll_due = round(max(owed_now, 0.0) + (rent_c_row["projected"] or 0), 2)
        ll_paid.update(projected=ll_due, note="projected = rent collected not yet paid out now + projected rent collected")
        ll_rows = [*ll_rows[:2], {"label": "Rent collected not yet paid to landlord", "kind": "money_bal", "now": owed_now, "projected_value": 0.0,
                                 "note": "rent received from residents − landlord checks; projected assumes all collected rent is paid out by the horizon"}, ll_billed, ll_paid]
        sections.append({"title": "Employer Invoices", "rows": emp_rows})
        sections.append({"title": "Landlord Rent", "rows": ll_rows})

        # Expenses, distributions, bills, cash
        exp = [(_day(x.get("date") or x.get("created_at")), float(x.get("amount") or 0)) async for x in db.fin_expenses.find({"status": {"$nin": ["rejected", "removed"]}}, {"_id": 0})]
        dist = [(_day(x.get("paid_at") or x.get("created_at")), float(x.get("amount") or 0)) async for x in db.fin_distributions.find({"archived": {"$ne": True}}, {"_id": 0})]
        exp_m, dist_m = money_metric("expenses", "Operating expenses", exp), money_metric("distributions", "Partner distributions", dist)
        sections.append({"title": "Operating Expenses & Distributions", "rows": [exp_m, dist_m]})
        bills = [x async for x in db.bills.find({"status": "pending"}, {"_id": 0, "amount": 1, "due_date": 1})]
        bills_now = round(sum(float(x.get("amount") or 0) for x in bills), 2)
        bills_by = round(sum(float(x.get("amount") or 0) for x in bills if (_day(x.get("due_date")) or today) <= end), 2)
        bills_overdue = sum(1 for x in bills if (_day(x.get("due_date")) or today) < today)
        sections.append({"title": "Bills Due", "rows": [{"label": "Unpaid bills", "kind": "count", "now": len(bills), "amount": bills_now},
                                                       {"label": "Overdue bills", "kind": "count", "now": bills_overdue},
                                                       {"label": "Bills due by the horizon", "kind": "money_bal", "now": bills_now, "projected_value": bills_by}]})
        accts_all = [x async for x in db.bank_accounts.find({"archived": {"$ne": True}}, {"_id": 0, "nickname": 1, "balance": 1, "last4": 1})]
        accts = [a for a in accts_all if not str(a.get("nickname") or "").upper().startswith("TEST")]
        if len(accts) < len(accts_all):
            gaps.append(f"Cash position: {len(accts_all) - len(accts)} test bank account(s) were left out of the cash total — remove them if they aren't real.")
        cash = round(sum(float(x.get("balance") or 0) for x in accts), 2)
        if not accts:
            gaps.append("Cash position: no bank accounts are set up.")
        pact_proj = dues_out[2].get("projected") or 0
        rent_proj = dues_out[0].get("projected") or 0
        proj_cash = round(cash + pact_proj + rent_proj - (ll_due or 0) - bills_by - (exp_m["projected"] or 0) - (dist_m["projected"] or 0), 2)
        gaps.append("Cash projection: line-of-credit draws are credit given to residents (not cash paid out), so they aren't subtracted; "
                    "with no operating expenses recorded yet, the long-range cash figure is likely too high.")
        sections.append({"title": "Cash Position", "rows": [*[{"label": f"{a.get('nickname')} ··{a.get('last4') or ''}", "kind": "money_bal", "now": round(float(a.get('balance') or 0), 2)} for a in accts],
                                                           {"label": "Total cash (all bank accounts)", "kind": "money_bal", "now": cash, "projected_value": proj_cash,
                                                            "note": "now + projected PACT Fee and rent collected − projected rent paid to landlord − bills due − projected expenses − projected distributions"}]})
        gaps.append("Cash projection: employer paycheck money is left out because most of it passes through to residents; "
                    "only PACT Fee and rent stay with TEA. The platform doesn't yet tag which share of each deposit is TEA's own money.")
        def level(weeks):
            if not weeks:
                return None
            p = _project(weeks, 0)
            k = round(n_weeks)
            return max(FLOOR * p["weekly_avg"], 0.0, p["weekly_avg"] + p["trend_per_week"] * PHI * (1 - PHI ** k) / (1 - PHI))

        def rate(key, label, num, den):
            nb, db_ = defaultdict(float), defaultdict(float)
            for d, a in num:
                if d and d <= done:
                    nb[_monday(d)] += a
            for d, a in den:
                if d and d <= done:
                    db_[_monday(d)] += a
            ws = sorted(w for w in db_ if db_[w])
            series = [min(100.0, nb[w] / db_[w] * 100) for w in ws]
            recent = ws[-RECENT:]
            lv = level(series) if series else None
            if not den:
                gaps.append(f"{label}: no records yet, so the rate can't be calculated.")
            elif len(series) < 8:
                gaps.append(f"{label}: only {len(series)} week(s) of history — the projected rate is not reliable yet.")
            return {"key": key, "label": label, "kind": "pct", "now": round(min(100.0, sum(nb.values()) / sum(db_.values()) * 100), 1) if sum(db_.values()) else None,
                    "weekly_avg": round(min(100.0, sum(nb[w] for w in recent) / sum(db_[w] for w in recent) * 100), 1) if recent else None,
                    "trend_per_week": _project(series, 0)["trend_per_week"] if series else None,
                    "projected_value": round(min(100.0, lv), 1) if lv is not None else None,
                    "note": "now = all time · recent avg = last 12 weeks · trend in % points per week · projected = weekly rate at the horizon (avg + slowing trend)"}

        from resident_forecast import resident_sections  # noqa: PLC0415
        sections[1:1] = await resident_sections(db, {"today": today, "n_weeks": n_weeks, "day": _day, "flow": money_metric, "rate": rate, "level": level,
                                                     "series": lambda pts_, _t: _series(pts_, done), "slope": lambda w: _project(w, 0)["trend_per_week"] if w else None,
                                                     "gaps": gaps, "active": active, "proj_active": proj_active})
        return {"horizon": h, "horizon_label": LABELS[h], "as_of": today.isoformat(), "end": end.isoformat(), "weeks_ahead": round(n_weeks, 1),
                "method": f"{RECENT}-week average + growth trend from all history + current pipeline", "sections": sections, "gaps": gaps}

    @r.get("")
    async def forecast(horizon: Horizon = Query("eom"), user=Depends(get_user)):
        allowed(user)
        return await compute(horizon)

    @r.get("/pdf")
    async def forecast_pdf(horizon: Horizon = Query("eom"), user=Depends(get_user)):
        allowed(user)
        import asyncio  # noqa: PLC0415
        data = await asyncio.to_thread(_pdf, await compute(horizon))
        return Response(content=data, media_type="application/pdf", headers={"Content-Disposition": f'attachment; filename="TEA-Forecast-{horizon}.pdf"'})

    return r


def _fmt(row: dict, field: str) -> str:
    v = row.get(field)
    if v is None:
        return "—"
    if row.get("kind", "").startswith("money"):
        return f"${v:,.2f}"
    if row.get("kind") == "pct":
        return f"{v}%"
    return f"{v:,}" if isinstance(v, int) else f"{v:,.2f}"


def _cells(row: dict) -> tuple:
    if row.get("kind") == "flow":
        return (row["label"], f"{row['to_date']:,.0f}", f"{row['weekly_avg']:,.1f}/wk" if row.get("weekly_avg") is not None else "—",
                f"{row['trend_per_week']:+,.2f}" if row.get("trend_per_week") is not None else "—", f"{row['projected']:,.0f}" if row.get("projected") is not None else "—")
    if row.get("kind") == "money":
        return (row["label"], f"${row['to_date']:,.2f}", f"${row['weekly_avg']:,.2f}/wk" if row.get("weekly_avg") is not None else "—",
                f"{row['trend_per_week']:+,.2f}" if row.get("trend_per_week") is not None else "—", f"${row['projected']:,.2f}" if row.get("projected") is not None else "—")
    now = _fmt(row, "now") + (f" (${row['amount']:,.2f})" if row.get("amount") is not None else "")
    proj = _fmt(row, "projected_value") if "projected_value" in row else (f"{row['projected']:,.1f}" if row.get("projected") is not None else "")
    trend = f"{row['trend_per_week']:+,.2f}" if row.get("trend_per_week") is not None else ""
    avg = _fmt(row, "weekly_avg") if row.get("weekly_avg") is not None else ""
    return (row["label"], now, avg, trend, proj)


def _pdf(f: dict) -> bytes:
    from reportlab.lib import colors  # noqa: PLC0415
    from reportlab.lib.pagesizes import letter  # noqa: PLC0415
    from reportlab.lib.styles import getSampleStyleSheet  # noqa: PLC0415
    from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle  # noqa: PLC0415
    buf = io.BytesIO()
    doc = SimpleDocTemplate(buf, pagesize=letter, leftMargin=40, rightMargin=40, topMargin=40, bottomMargin=40, title="TEA Forecast Report")
    ss = getSampleStyleSheet()
    gold = colors.HexColor("#B8860B")
    cell = ss["Normal"].clone("cell", fontSize=8, leading=10)
    out = [Paragraph("<b>The Exchange Alliance — Forecast Report</b>", ss["Title"]),
           Paragraph(f"Horizon: <b>{f['horizon_label']}</b> ({f['end']}, {f['weeks_ahead']} weeks ahead) · as of {f['as_of']}", ss["Normal"]),
           Paragraph(f"Method: {f['method']}. Baseline = where things stand right now.", ss["Normal"]), Spacer(1, 10)]
    for s in f["sections"]:
        out.append(Paragraph(f"<b>{s['title']}</b>", ss["Heading3"]))
        data = [("Figure", "Now / to date", "Recent avg", "Trend/wk", f"Projected by {f['end']}")] + [(Paragraph(c[0], cell), *c[1:]) for c in (_cells(x) for x in s["rows"])]
        t = Table(data, colWidths=[190, 110, 80, 60, 92], repeatRows=1)
        t.setStyle(TableStyle([("BACKGROUND", (0, 0), (-1, 0), gold), ("TEXTCOLOR", (0, 0), (-1, 0), colors.white), ("FONTSIZE", (0, 0), (-1, -1), 8),
                               ("GRID", (0, 0), (-1, -1), 0.3, colors.HexColor("#D1D5DB")), ("ALIGN", (1, 1), (-1, -1), "RIGHT"), ("VALIGN", (0, 0), (-1, -1), "TOP")]))
        out += [t, Spacer(1, 8)]
    out.append(Paragraph("<b>Gaps to fix</b> — figures with missing data or that the platform can't yet calculate", ss["Heading3"]))
    out += [Paragraph(f"• {g}", ss["Normal"]) for g in f["gaps"]] or [Paragraph("None found.", ss["Normal"])]
    doc.build(out)
    return buf.getvalue()
