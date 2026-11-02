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

Horizon = Literal["eom", "eonm", "eoy", "3y", "5y"]
LABELS = {"eom": "End of This Month", "eonm": "End of Next Month", "eoy": "End of Year", "3y": "3 Years Out", "5y": "5 Years Out"}
RECENT = 12  # weeks in the "recent average"
PHI = 0.98  # trend damping per week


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


def _project(weeks: list, n_weeks: float) -> dict:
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
        return min(cap, max(0.0, avg + slope * PHI * (1 - PHI ** k) / (1 - PHI)))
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

    async def compute(h: str) -> dict:
        today = datetime.now(timezone.utc).date()
        end = _end(h, today)
        n_weeks = max(0.0, (end - today).days / 7)
        gaps, sections = [], []

        def money_metric(key, label, points, note=""):
            weeks = _series(points, today)
            p = _project(weeks, n_weeks)
            to_date = round(sum(a for d, a in points if d and d <= today), 2)
            ytd = round(sum(a for d, a in points if d and d.year == today.year and d <= today), 2)
            if not points:
                gaps.append(f"{label}: no records yet, so nothing can be projected.")
            elif p["history_weeks"] < 4:
                gaps.append(f"{label}: only {p['history_weeks']} week(s) of history — the growth trend is not reliable yet.")
            return {"key": key, "label": label, "kind": "money", "to_date": to_date, "ytd": ytd, **p, "note": note}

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
        for _ in range(int(round(n_weeks))):
            occ = max(0.0, occ + per_wk - rate * occ)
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

        # Resident money (ledger)
        rent_c = await tx_points({"bucket": "escrow", "direction": "credit", "type": {"$nin": ["correction", "archive_sweep", "adjustment"]}})
        rent_a = await tx_points({"bucket": "escrow", "direction": "debit", "type": "assessment"})
        pact_c = await tx_points({"bucket": "program_fee", "direction": "credit", "type": {"$nin": ["correction", "archive_sweep", "adjustment"]}})
        pact_a = await tx_points({"bucket": "program_fee", "direction": "debit", "type": "assessment"})
        loc_out = await tx_points({"bucket": "loan", "direction": "debit", "type": "loan_taken"})
        loc_in = await tx_points({"bucket": "loan", "direction": "credit", "type": {"$in": ["loan_repaid"]}})
        loc_net_all = await db.fin_transactions.aggregate([{"$match": {"voided": {"$ne": True}, "void_of": None, "bucket": "loan"}},
                                                          {"$group": {"_id": "$direction", "s": {"$sum": "$amount"}}}]).to_list(5)
        loc_bal = round(sum(g["s"] for g in loc_net_all if g["_id"] == "debit") - sum(g["s"] for g in loc_net_all if g["_id"] == "credit"), 2)
        gaps.append("Line of credit: outstanding balance is the net of all loan ledger rows (draws minus repayments and corrections); "
                    "the per-resident line-of-credit engine isn't summed here yet.")
        sections.append({"title": "Rent & PACT Fee", "rows": [
            money_metric("rent_collected", "Rent collected", rent_c), money_metric("rent_charged", "Rent charged (weekly assessments)", rent_a),
            money_metric("pact_collected", "PACT Fee collected", pact_c), money_metric("pact_charged", "PACT Fee charged (weekly assessments)", pact_a)]})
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
        ll_rows, ll_due = inv_rows("payable", "Landlord invoices")
        sections.append({"title": "Employer Invoices", "rows": emp_rows})
        sections.append({"title": "Landlord Invoices", "rows": ll_rows})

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
        pact_proj = sections[1]["rows"][2].get("projected") or 0
        rent_proj = sections[1]["rows"][0].get("projected") or 0
        proj_cash = round(cash + pact_proj + rent_proj - (ll_due or 0) - bills_by - (exp_m["projected"] or 0) - (dist_m["projected"] or 0), 2)
        gaps.append("Cash projection: line-of-credit draws are credit given to residents (not cash paid out), so they aren't subtracted; "
                    "with no operating expenses recorded yet, the long-range cash figure is likely too high.")
        sections.append({"title": "Cash Position", "rows": [*[{"label": f"{a.get('nickname')} ··{a.get('last4') or ''}", "kind": "money_bal", "now": round(float(a.get('balance') or 0), 2)} for a in accts],
                                                           {"label": "Total cash (all bank accounts)", "kind": "money_bal", "now": cash, "projected_value": proj_cash,
                                                            "note": "now + projected PACT Fee and rent collected − landlord invoices due − bills due − projected expenses − projected distributions"}]})
        gaps.append("Cash projection: employer paycheck money is left out because most of it passes through to residents; "
                    "only PACT Fee and rent stay with TEA. The platform doesn't yet tag which share of each deposit is TEA's own money.")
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
    if row.get("kind") == "money":
        return (row["label"], f"${row['to_date']:,.2f}", f"${row['weekly_avg']:,.2f}/wk" if row.get("weekly_avg") is not None else "—",
                f"{row['trend_per_week']:+,.2f}" if row.get("trend_per_week") is not None else "—", f"${row['projected']:,.2f}" if row.get("projected") is not None else "—")
    now = _fmt(row, "now") + (f" (${row['amount']:,.2f})" if row.get("amount") is not None else "")
    proj = _fmt(row, "projected_value") if "projected_value" in row else (f"{row['projected']:,.1f}" if row.get("projected") is not None else "")
    trend = f"{row['trend_per_week']:+,.2f}" if row.get("trend_per_week") is not None else ""
    return (row["label"], now, "", trend, proj)


def _pdf(f: dict) -> bytes:
    from reportlab.lib import colors  # noqa: PLC0415
    from reportlab.lib.pagesizes import letter  # noqa: PLC0415
    from reportlab.lib.styles import getSampleStyleSheet  # noqa: PLC0415
    from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle  # noqa: PLC0415
    buf = io.BytesIO()
    doc = SimpleDocTemplate(buf, pagesize=letter, leftMargin=40, rightMargin=40, topMargin=40, bottomMargin=40, title="TEA Forecast Report")
    ss = getSampleStyleSheet()
    gold = colors.HexColor("#B8860B")
    out = [Paragraph("<b>The Exchange Alliance — Forecast Report</b>", ss["Title"]),
           Paragraph(f"Horizon: <b>{f['horizon_label']}</b> ({f['end']}, {f['weeks_ahead']} weeks ahead) · as of {f['as_of']}", ss["Normal"]),
           Paragraph(f"Method: {f['method']}. Baseline = where things stand right now.", ss["Normal"]), Spacer(1, 10)]
    for s in f["sections"]:
        out.append(Paragraph(f"<b>{s['title']}</b>", ss["Heading3"]))
        data = [("Figure", "Now / to date", "Recent avg", "Trend/wk", f"Projected by {f['end']}")] + [_cells(x) for x in s["rows"]]
        t = Table(data, colWidths=[190, 110, 80, 60, 92], repeatRows=1)
        t.setStyle(TableStyle([("BACKGROUND", (0, 0), (-1, 0), gold), ("TEXTCOLOR", (0, 0), (-1, 0), colors.white), ("FONTSIZE", (0, 0), (-1, -1), 8),
                               ("GRID", (0, 0), (-1, -1), 0.3, colors.HexColor("#D1D5DB")), ("ALIGN", (1, 1), (-1, -1), "RIGHT"), ("VALIGN", (0, 0), (-1, -1), "TOP")]))
        out += [t, Spacer(1, 8)]
    out.append(Paragraph("<b>Gaps to fix</b> — figures with missing data or that the platform can't yet calculate", ss["Heading3"]))
    out += [Paragraph(f"• {g}", ss["Normal"]) for g in f["gaps"]] or [Paragraph("None found.", ss["Normal"])]
    doc.build(out)
    return buf.getvalue()
