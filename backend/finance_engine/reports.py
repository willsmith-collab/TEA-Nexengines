"""Read-only finance reports. Every report returns {columns, rows, totals}; rows may carry _subtotal / _tone.
No writes to any collection. CSV export renders the same view."""
import csv
import io
from collections import defaultdict
from datetime import date
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import Response

from .clearinghouse import _enrich as clearinghouse_enrich
from .common import BUCKETS, C, RESIDENTS, require_super
from .obligations import derive as obligation_derive, paid_map

PEN_LABEL = {"issued": "open", "paid": "paid", "waived": "waived", "voided": "voided"}


def _cols(*pairs):
    return [{"key": k, "label": lbl} for k, lbl in pairs]


def _range(date_from: str, date_to: str) -> dict:
    return {"$gte": date_from, "$lte": f"{date_to}T23:59:59.999999+00:00"}


def _r2(v) -> float:
    return round(v or 0, 2)


async def _resident_names(db, ids) -> dict:
    return {x["id"]: f"{x.get('first_name', '')} {x.get('last_name', '')}".strip() async for x in db[RESIDENTS].find(
        {"id": {"$in": [i for i in ids if i]}}, {"_id": 0, "id": 1, "first_name": 1, "last_name": 1})}


async def _staff_names(db, ids) -> dict:
    return {u["id"]: u.get("name") or u.get("email") async for u in db.users.find(
        {"id": {"$in": [i for i in ids if i]}}, {"_id": 0, "id": 1, "name": 1, "email": 1})}


async def period_summary(db, f, t, **_):
    agg = defaultdict(lambda: {"inflow": 0.0, "outflow": 0.0, "count": 0})
    async for x in db[C["transactions"]].find({"created_at": _range(f, t), "excluded_from_balance": {"$ne": True}}, {"_id": 0, "type": 1, "bucket": 1,
                                                                             "amount": 1, "direction": 1}):
        g = agg[(x["type"], x["bucket"])]
        g["inflow" if x["direction"] == "credit" else "outflow"] += x["amount"]
        g["count"] += 1
    rows = [{"type": k[0], "bucket": k[1], "count": v["count"], "inflow": _r2(v["inflow"]), "outflow": _r2(v["outflow"]),
             "net": _r2(v["inflow"] - v["outflow"])} for k, v in sorted(agg.items())]
    tin, tout = sum(r["inflow"] for r in rows), sum(r["outflow"] for r in rows)
    from .vendor_checks import waiting_summary  # noqa: PLC0415
    w = await waiting_summary(db)  # its own line: expected, not yet received — not in the totals
    rows.append({"type": "Waiting on vendor payment (expected, not yet received)", "bucket": "—", "count": w["count"], "inflow": w["amount"], "outflow": 0, "net": 0, "_tone": "amber"})
    return {"columns": _cols(("type", "Type"), ("bucket", "Bucket"), ("count", "Rows"), ("inflow", "Inflows"),
                             ("outflow", "Outflows"), ("net", "Net")),
            "rows": rows, "totals": {"count": sum(r["count"] for r in rows), "inflow": _r2(tin), "outflow": _r2(tout),
                                     "net": _r2(tin - tout)}}


async def resident_ledger(db, f, t, resident_id: Optional[str] = None, **_):
    if not resident_id:
        raise HTTPException(status_code=422, detail="resident_id is required for this report")
    if not await db[RESIDENTS].find_one({"id": resident_id}, {"_id": 1}):
        raise HTTPException(status_code=404, detail="Resident not found")
    run = {b: 0.0 for b in BUCKETS}
    async for x in db[C["transactions"]].find({"resident_id": resident_id, "created_at": {"$lt": f}, "excluded_from_balance": {"$ne": True}},
                                              {"_id": 0, "bucket": 1, "amount": 1, "direction": 1}):
        run[x["bucket"]] += x["amount"] if x["direction"] == "credit" else -x["amount"]
    opening = {b: _r2(v) for b, v in run.items()}
    rows = []
    async for x in db[C["transactions"]].find(
            {"$or": [{"resident_id": resident_id}, {"resident_ref": resident_id}], "created_at": _range(f, t), "excluded_from_balance": {"$ne": True}},
            {"_id": 0}).sort("created_at", 1):
        own = x.get("resident_id") == resident_id
        if own:
            run[x["bucket"]] += x["amount"] if x["direction"] == "credit" else -x["amount"]
        rows.append({"date": x["created_at"][:10], "type": x["type"], "bucket": x["bucket"],
                     "direction": x["direction"], "amount": x["amount"], "description": x.get("description") or "",
                     "scope": "resident" if own else "org (ref)",
                     "running_balance": _r2(run[x["bucket"]]) if own else None,
                     **({"_tone": "muted"} if x.get("voided") or x["type"] == "correction" else {})})
    return {"columns": _cols(("date", "Date"), ("type", "Type"), ("bucket", "Bucket"), ("direction", "Direction"),
                             ("amount", "Amount"), ("description", "Description"), ("scope", "Scope"),
                             ("running_balance", "Running bucket balance")),
            "rows": rows, "totals": {"rows": len(rows)}, "opening": opening,
            "closing": {b: _r2(v) for b, v in run.items()}}


async def staff_payroll(db, f, t, **_):
    lines = []
    async for run in db[C["payroll"]].find({"period_start": {"$lte": t}, "period_end": {"$gte": f},
                                            "status": {"$ne": "voided"}}, {"_id": 0}):
        for li in run["line_items"]:
            lines.append({"staff_id": li["staff_id"], "source": "payroll", "date": run["pay_date"],
                          "detail": f"{run['period_start']}→{run['period_end']} · {li.get('role') or 'staff'}",
                          "status": run["status"], "gross": li["gross"], "net": li["net"]})
    async for p in db[C["session_payouts"]].find({"session_date": {"$gte": f, "$lte": t}, "status": {"$ne": "voided"}},
                                                 {"_id": 0}):
        lines.append({"staff_id": p["staff_id"], "source": "session payout", "date": p["session_date"],
                      "detail": p["session_type"].replace("_", " "), "status": p["status"], "gross": p["gross_amount"],
                      "net": p["gross_amount"]})
    names = await _staff_names(db, {x["staff_id"] for x in lines})
    rows, by = [], defaultdict(list)
    for x in lines:
        by[names.get(x["staff_id"], "—")].append(x)
    for staff in sorted(by):
        items = sorted(by[staff], key=lambda x: x["date"])
        rows += [{"staff": staff, **{k: v for k, v in x.items() if k != "staff_id"}} for x in items]
        rows.append({"staff": staff, "source": "SUBTOTAL", "gross": _r2(sum(x["gross"] for x in items)),
                     "net": _r2(sum(x["net"] for x in items)), "_subtotal": True})
    return {"columns": _cols(("staff", "Staff"), ("source", "Source"), ("date", "Date"), ("detail", "Detail"),
                             ("status", "Status"), ("gross", "Gross"), ("net", "Net")),
            "rows": rows, "totals": {"gross": _r2(sum(x["gross"] for x in lines)), "net": _r2(sum(x["net"] for x in lines))}}


async def penalty_report(db, f, t, **_):
    by = defaultdict(lambda: {"count": 0, "amount": 0.0})
    async for p in db[C["penalties"]].find({"issued_at": _range(f, t)}, {"_id": 0, "penalty_type": 1, "status": 1,
                                                                       "amount": 1}):
        g = by[(p["penalty_type"], PEN_LABEL.get(p["status"], p["status"]))]
        g["count"] += 1
        g["amount"] += p["amount"]
    rows = []
    for ptype in sorted({k[0] for k in by}):
        items = [(s, by[(ptype, s)]) for s in PEN_LABEL.values() if (ptype, s) in by]
        rows += [{"penalty_type": ptype, "status": s, "count": g["count"], "amount": _r2(g["amount"])} for s, g in items]
        rows.append({"penalty_type": ptype, "status": "SUBTOTAL", "count": sum(g["count"] for _, g in items),
                     "amount": _r2(sum(g["amount"] for _, g in items)), "_subtotal": True})
    status_totals = {s: _r2(sum(g["amount"] for k, g in by.items() if k[1] == s)) for s in PEN_LABEL.values()}
    return {"columns": _cols(("penalty_type", "Type"), ("status", "Status"), ("count", "Count"), ("amount", "Amount")),
            "rows": rows, "totals": {"count": sum(g["count"] for g in by.values()),
                                     "amount": _r2(sum(g["amount"] for g in by.values())), **status_totals}}


async def invoice_aging(db, f, t, **_):
    today = date.today()
    invs = await db[C["invoices"]].find({"status": {"$in": ["submitted", "approved"]}}, {"_id": 0}).to_list(20000)
    vendors = {v["id"]: v["name"] async for v in db[C["vendors"]].find({}, {"_id": 0, "id": 1, "name": 1})}
    by = defaultdict(list)
    for i in invs:
        start = (i.get("submitted_at") or i["invoice_date"])[:10]
        by[vendors.get(i["vendor_id"], "—")].append({
            "invoice_number": i["invoice_number"], "invoice_date": i["invoice_date"], "pay_date": i["pay_date"],
            "status": i["status"], "total_amount": i["total_amount"], "paid_amount": i["paid_amount"],
            "balance_due": _r2(i["total_amount"] - i["paid_amount"]),
            "days_outstanding": (today - date.fromisoformat(start)).days})
    rows = []
    for v in sorted(by):
        items = sorted(by[v], key=lambda x: -x["days_outstanding"])
        rows += [{"vendor": v, **x, **({"_tone": "red"} if x["days_outstanding"] > 30 else {})} for x in items]
        rows.append({"vendor": v, "invoice_number": "SUBTOTAL", "balance_due": _r2(sum(x["balance_due"] for x in items)),
                     "_subtotal": True})
    return {"columns": _cols(("vendor", "Vendor"), ("invoice_number", "Invoice"), ("invoice_date", "Invoice date"),
                             ("pay_date", "Pay date"), ("status", "Status"), ("total_amount", "Total"),
                             ("paid_amount", "Paid"), ("balance_due", "Balance due"), ("days_outstanding", "Days out")),
            "rows": rows, "totals": {"count": len(invs), "balance_due": _r2(sum(i["total_amount"] - i["paid_amount"]
                                                                                for i in invs))}, "as_of": today.isoformat()}


def _obligation_report(coll: str, ref_type: str, txn_type: str, with_type: bool):
    async def report(db, f, t, **_):
        recs = await db[C[coll]].find({"period_start": {"$lte": t}, "period_end": {"$gte": f}},
                                      {"_id": 0}).sort([("period_start", 1)]).to_list(20000)
        paid = await paid_map(db, ref_type, txn_type, [x["id"] for x in recs])
        recs = [obligation_derive(x, paid.get(x["id"], 0.0)) for x in recs]
        names = await _resident_names(db, {x["resident_id"] for x in recs})
        rows = [{"resident": names.get(x["resident_id"], "—"), "period": f"{x['period_start']}→{x['period_end']}",
                 **({"fee_type": x.get("fee_type")} if with_type else {}), "status": x["status"],
                 "amount_due": x["amount_due"], "amount_paid": x["amount_paid"], "balance_due": x["balance_due"],
                 **({"_tone": "red"} if x["status"] == "overdue" else {})}
                for x in sorted(recs, key=lambda x: (names.get(x["resident_id"], ""), x["period_start"]))]
        counts = defaultdict(int)
        for x in rows:
            counts[x["status"]] += 1
        return {"columns": _cols(("resident", "Resident"), ("period", "Period"),
                                 *((("fee_type", "Fee type"),) if with_type else ()), ("status", "Status"),
                                 ("amount_due", "Due"), ("amount_paid", "Paid"), ("balance_due", "Balance due")),
                "rows": rows, "totals": {"amount_due": _r2(sum(x["amount_due"] for x in rows)),
                                         "amount_paid": _r2(sum(x["amount_paid"] for x in rows)),
                                         "balance_due": _r2(sum(x["balance_due"] for x in rows))},
                "status_counts": dict(counts)}
    return report


async def agency_summary(db, f, t, **_):
    by = defaultdict(lambda: {"count": 0, "processed": 0.0, "pending": 0.0})
    async for d in db[C["agency_distributions"]].find({"distribution_date": {"$gte": f, "$lte": t},
                                                       "status": {"$ne": "voided"}}, {"_id": 0}):
        g = by[(d["agency_name"], d["direction"])]
        g["count"] += 1
        g[d["status"]] += d["amount"]
    rows = [{"agency": k[0], "direction": k[1], "count": v["count"], "processed": _r2(v["processed"]),
             "pending": _r2(v["pending"]), "total": _r2(v["processed"] + v["pending"])} for k, v in sorted(by.items())]
    tot = {d: _r2(sum(r["total"] for r in rows if r["direction"] == d)) for d in ("inbound", "outbound")}
    return {"columns": _cols(("agency", "Agency"), ("direction", "Direction"), ("count", "Count"),
                             ("processed", "Processed"), ("pending", "Pending"), ("total", "Total")),
            "rows": rows, "totals": {**tot, "net": _r2(tot["inbound"] - tot["outbound"])}}


async def clearinghouse_log(db, f, t, **_):
    recs = await clearinghouse_enrich(db, await db[C["clearinghouse"]].find({}, {"_id": 0}).sort("period_start", -1)
                                      .to_list(5000))
    rows = [{"label": x["label"], "period": f"{x['period_start']}→{x['period_end']}", "status": x["status"],
             "total_expected": x["total_expected"], "total_received": x["total_received"],
             "total_variance": x["total_variance"], **({"_tone": "red"} if x["status"] == "flagged" else {})}
            for x in recs]
    live = [r for r in rows if r["status"] != "voided"]
    return {"columns": _cols(("label", "Label"), ("period", "Period"), ("status", "Status"),
                             ("total_expected", "Expected"), ("total_received", "Received"),
                             ("total_variance", "Variance")),
            "rows": rows, "totals": {"total_expected": _r2(sum(r["total_expected"] for r in live)),
                                     "total_received": _r2(sum(r["total_received"] for r in live)),
                                     "total_variance": _r2(sum(r["total_variance"] for r in live))}}


async def category_detail(db, f, t, category: Optional[str] = None, **_):
    from .flow import BUCKET_CAT, CATS, cat_of  # noqa: PLC0415
    if category not in BUCKET_CAT.values() and category != "archive":
        raise HTTPException(status_code=422, detail="Pick a category for this report")
    rows = [x async for x in db[C["transactions"]].find({"created_at": _range(f, t), "excluded_from_balance": {"$ne": True}}, {"_id": 0}).sort("created_at", 1)
            if cat_of(x) == category]
    names = await _resident_names(db, {x["resident_id"] for x in rows})
    pay = category == "paychecks"
    if pay:  # vendor status column, plus new-portal paychecks (no employer-pay ledger row) from their own record
        from .flow import received_map  # noqa: PLC0415
        recv = await received_map(db)
        for x in rows:
            x["_vs"] = "waiting on vendor" if x.get("reference_id") in recv.waiting else "received"
        has = set(x.get("reference_id") for x in rows)
        async for p in db[C["paychecks"]].find({"status": "verified", "archived": {"$ne": True}, "created_at": _range(f, t),
                                                "$or": [{"vendor_status": "waiting"}, {"vendor_check_id": {"$nin": [None, ""]}}]}, {"_id": 0}):
            if p["id"] not in has and not await db[C["transactions"]].count_documents({"reference_id": p["id"], "bucket": "payroll"}, limit=1):
                rows.append({"created_at": p["created_at"], "resident_id": p["resident_id"], "type": "paycheck", "bucket": "payroll", "amount": round(p.get("gross_amount") or 0, 2),
                             "direction": "credit", "description": f"{p.get('employer') or 'Paycheck'} · {p.get('pay_period_start')}→{p.get('pay_period_end')}",
                             "_vs": "waiting on vendor" if p.get("vendor_status") == "waiting" else f"received {p.get('vendor_received_at') or ''}".strip()})
        names = await _resident_names(db, {x["resident_id"] for x in rows})
    out = [{"date": x["created_at"][:10], "resident": names.get(x["resident_id"], "—"), "type": x["type"], "bucket": x["bucket"],
            "description": x.get("description") or "", "in": x["amount"] if x["direction"] == "credit" else None,
            "out": x["amount"] if x["direction"] == "debit" else None, "status": "voided" if x.get("voided") else ("correction" if x.get("void_of") else x.get("_vs", "")),
            **({"_tone": "red"} if x.get("voided") else {})} for x in rows]
    tin, tout = sum(r["in"] or 0 for r in out), sum(r["out"] or 0 for r in out)
    if pay:
        wait = sum(r["in"] or 0 for r in out if r["status"] == "waiting on vendor")
        return {"columns": _cols(("date", "Date"), ("resident", "Resident"), ("type", "Type"), ("bucket", "Bucket"), ("description", "Description"),
                                 ("in", "In"), ("out", "Out"), ("status", "Vendor status")),
                "rows": out, "totals": {"in": _r2(tin - wait), "out": _r2(tout), "status": f"Received (Money in) {_r2(tin - wait)} · Waiting on vendor {_r2(wait)}"},
                "title_extra": dict((c[0], c[1]) for c in CATS)[category]}
    return {"columns": _cols(("date", "Date"), ("resident", "Resident"), ("type", "Type"), ("bucket", "Bucket"), ("description", "Description"),
                             ("in", "In"), ("out", "Out"), ("status", "Status")),
            "rows": out, "totals": {"in": _r2(tin), "out": _r2(tout), "status": f"net {_r2(tin - tout)}"},
            "title_extra": dict((c[0], c[1]) for c in CATS)[category]}


REPORTS = {
    "category": category_detail,
    "period_summary": period_summary, "resident_ledger": resident_ledger, "staff_payroll": staff_payroll,
    "penalties": penalty_report, "invoice_aging": invoice_aging,
    "rent_roll": _obligation_report("rent_roll", "rent_roll", "payment", False),
    "program_fees": _obligation_report("program_fees", "program_fee", "fee", True),
    "agency_distributions": agency_summary, "clearinghouse": clearinghouse_log,
}


def to_csv(report: dict) -> str:
    buf = io.StringIO()
    w = csv.writer(buf)
    cols = report["columns"]
    w.writerow([c["label"] for c in cols])
    for r in report["rows"]:
        w.writerow(["" if r.get(c["key"]) is None else r.get(c["key"]) for c in cols])
    if report.get("totals"):
        w.writerow(["TOTAL"] + ["" if report["totals"].get(c["key"]) is None else report["totals"][c["key"]]
                                for c in cols[1:]])
    return buf.getvalue()


TITLES = {"category": "Category detail", "period_summary": "Month summary", "resident_ledger": "Resident statement", "staff_payroll": "Staff payroll",
          "penalties": "Penalties", "invoice_aging": "Invoice aging", "rent_roll": "Rent roll status", "program_fees": "Program fee status",
          "agency_distributions": "Agency distributions", "clearinghouse": "Clearinghouse variance"}


def to_pdf(report: dict, subtitle: str) -> bytes:
    from reportlab.lib import colors  # noqa: PLC0415
    from reportlab.lib.pagesizes import landscape, letter  # noqa: PLC0415
    from reportlab.lib.styles import getSampleStyleSheet  # noqa: PLC0415
    from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle  # noqa: PLC0415
    buf = io.BytesIO()
    doc = SimpleDocTemplate(buf, pagesize=landscape(letter), leftMargin=36, rightMargin=36, topMargin=36, bottomMargin=36)
    st = getSampleStyleSheet()
    small = st["BodyText"].clone("s", fontSize=7.5, leading=9)
    cols = report["columns"]
    fmt = lambda v: "" if v is None else (f"{v:,.2f}" if isinstance(v, float) else str(v))  # noqa: E731
    data = [[c["label"] for c in cols]] + [[Paragraph(fmt(r.get(c["key"])), small) for c in cols] for r in report["rows"]]
    if report.get("totals"):
        data.append(["TOTAL"] + [fmt(report["totals"].get(c["key"])) for c in cols[1:]])
    tbl = Table(data, repeatRows=1)
    style = [("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#0b0f19")), ("TEXTCOLOR", (0, 0), (-1, 0), colors.HexColor("#d4a017")),
             ("FONTSIZE", (0, 0), (-1, -1), 7.5), ("GRID", (0, 0), (-1, -1), 0.25, colors.HexColor("#cbd5e1")), ("VALIGN", (0, 0), (-1, -1), "TOP")]
    for i, r in enumerate(report["rows"], start=1):
        if r.get("_subtotal"):
            style.append(("BACKGROUND", (0, i), (-1, i), colors.HexColor("#f1f5f9")))
    if report.get("totals"):
        style.append(("BACKGROUND", (0, len(data) - 1), (-1, len(data) - 1), colors.HexColor("#fef3c7")))
    tbl.setStyle(TableStyle(style))
    doc.build([Paragraph("The Exchange Alliance · Finance report", st["Title"]), Paragraph(subtitle, st["Normal"]), Spacer(1, 12), tbl])
    return buf.getvalue()


def build(db, get_user) -> APIRouter:
    r = APIRouter(prefix="/fin/reports", tags=["finance-engine"])

    async def _run(name: str, date_from: str, date_to: str, resident_id: Optional[str], user: dict, category: Optional[str] = None) -> dict:
        require_super(user, "view finance reports")
        if name not in REPORTS:
            raise HTTPException(status_code=404, detail="Unknown report")
        for v in (date_from, date_to):
            try:
                date.fromisoformat(v)
            except ValueError:
                raise HTTPException(status_code=422, detail="Dates must be YYYY-MM-DD") from None
        if date_from > date_to:
            raise HTTPException(status_code=422, detail="date_from must be on or before date_to")
        return {"report": name, "date_from": date_from, "date_to": date_to,
                **await REPORTS[name](db, date_from, date_to, resident_id=resident_id, category=category)}

    @r.get("")
    async def list_reports(user=Depends(get_user)):
        require_super(user, "view finance reports")
        return {"reports": list(REPORTS)}

    @r.get("/{name}")
    async def run_report(name: str, date_from: str, date_to: str, resident_id: Optional[str] = None, category: Optional[str] = None,
                         user=Depends(get_user)):
        return await _run(name, date_from, date_to, resident_id, user, category)

    @r.get("/{name}/pdf")
    async def export_pdf(name: str, date_from: str, date_to: str, resident_id: Optional[str] = None, category: Optional[str] = None,
                         user=Depends(get_user)):
        rep = await _run(name, date_from, date_to, resident_id, user, category)
        who = ""
        if resident_id:
            x = await db[RESIDENTS].find_one({"id": resident_id}, {"_id": 0, "first_name": 1, "last_name": 1}) or {}
            who = f" · {x.get('first_name', '')} {x.get('last_name', '')}"
        sub = f"{TITLES.get(name, name)}{' · ' + rep['title_extra'] if rep.get('title_extra') else ''}{who} · {date_from} → {date_to}"
        return Response(content=to_pdf(rep, sub), media_type="application/pdf", headers={
            "Content-Disposition": f'attachment; filename="tea_{name}_{date_from}_{date_to}.pdf"'})

    @r.get("/{name}/csv")
    async def export_csv(name: str, date_from: str, date_to: str, resident_id: Optional[str] = None, category: Optional[str] = None,
                         user=Depends(get_user)):
        rep = await _run(name, date_from, date_to, resident_id, user, category)
        return Response(content=to_csv(rep), media_type="text/csv", headers={
            "Content-Disposition": f'attachment; filename="tea_{name}_{date_from}_{date_to}.csv"'})

    return r
