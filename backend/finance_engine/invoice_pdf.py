"""Clean one-page PDF of an invoice: vendor, number, date, period, linked residents, total, paid, balance due (Print / Download PDF)."""
import io
import re
from datetime import datetime, timezone
from pathlib import Path

from reportlab.lib import colors
from reportlab.lib.pagesizes import letter
from reportlab.lib.units import inch
from reportlab.lib.utils import ImageReader, simpleSplit
from reportlab.pdfgen import canvas

LOGO = Path(__file__).resolve().parent.parent / "brand" / "tea-medallion.png"

GOLD = colors.HexColor("#B8860B")
INK = colors.HexColor("#111827")
MUTED = colors.HexColor("#6B7280")


OT_X = 1.5
HRS = re.compile(r"([\d.]+)\s*hrs(?:\s*\(\+([\d.]+)\s*OT\))?")


def resident_rows(lines: list, names: dict, resident_ids: list) -> list:
    """Per-resident line: hours (regular + overtime), bill rate per hour, line total. Hours come from the line, or its description on older imports."""
    out = []
    for ln in lines:
        desc = ln.get("description") or ""
        reg, ot = ln.get("reg_hours"), ln.get("ot_hours")
        exact = bool(ln.get("exact_pay"))  # exact amount: no hours or rate, the item reads "exact amount"
        if exact:
            reg = ot = None
        elif reg is None and (m := HRS.search(desc)):
            reg, ot = float(m.group(1)), float(m.group(2) or 0)
        total = round(float(ln.get("line_total") or 0), 2)
        rate = None if exact else ln.get("bill_rate")
        if rate is None and reg:
            rate = round(total / (reg + OT_X * (ot or 0)), 2)
        name = ln.get("resident_name") or names.get(ln.get("resident_id")) or desc.split(" · ")[0]
        item = "" if reg is not None else " · ".join(desc.split(" · ")[1:])
        out.append({"line_id": ln.get("id"), "resident_id": ln.get("resident_id"), "name": name, "item": item, "reg_hours": reg, "ot_hours": ot or 0 if reg is not None else None,
                    "rate": rate, "total": total})
    seen = {r["resident_id"] for r in out}
    out += [{"resident_id": i, "name": names.get(i, "Unknown resident"), "item": "", "reg_hours": None, "ot_hours": None, "rate": None, "total": None}
            for i in resident_ids if i not in seen]
    return out


def _hours(r: dict) -> str:
    if r["reg_hours"] is None:
        return "—"
    return f"{r['reg_hours']:g}" + (f" + {r['ot_hours']:g} OT" if r.get("ot_hours") else "")


def _money(v) -> str:
    return f"${(v or 0):,.2f}"


def _date(v) -> str:
    if not v:
        return "—"
    try:
        return datetime.fromisoformat(str(v)[:10]).strftime("%b %d, %Y")
    except ValueError:
        return str(v)


def _remit_lines(remit: dict, bw: float) -> tuple[list, float]:
    lines = [(remit.get("legal_name") or "", "Helvetica-Bold", 10)]
    lines += [(v, "Helvetica", 9) for v in (remit.get("address"), remit.get("city_state_zip")) if v]
    meta = " · ".join(v for v in (f"EIN {remit['ein']}" if remit.get("ein") else "", remit.get("entity_type")) if v)
    lines += [(v, "Helvetica", 9) for v in (meta, " · ".join(v for v in (remit.get("phone"), remit.get("email")) if v)) if v]
    for t in simpleSplit(remit.get("instructions") or "", "Helvetica-Oblique", 8, bw - 24)[:6]:
        lines.append((t, "Helvetica-Oblique", 8))
    return lines, 10 + sum(12 if sz < 10 else 14 for _, _, sz in lines)


def _remit_box(c, x, top, bw, remit: dict) -> None:
    """REMIT PAYMENT TO — the legal for-profit entity (set by a super admin in platform settings)."""
    lines, hgt = _remit_lines(remit, bw)
    c.setStrokeColor(GOLD)
    c.setLineWidth(1)
    c.rect(x, top - hgt, bw, hgt + 14, fill=0, stroke=1)
    c.setFont("Helvetica-Bold", 8)
    c.setFillColor(GOLD)
    c.drawString(x + 12, top, "REMIT PAYMENT TO")
    yy = top - 16
    for t, font, sz in lines:
        c.setFont(font, sz)
        c.setFillColor(INK if font == "Helvetica-Bold" else MUTED)
        c.drawString(x + 12, yy, t[:95])
        yy -= 12 if sz < 10 else 14


def invoice_pdf(inv: dict, res_rows: list, remit: dict | None = None) -> bytes:
    remit = remit or {}
    buf = io.BytesIO()
    c = canvas.Canvas(buf, pagesize=letter)
    c.setTitle(f"Invoice {inv.get('invoice_number') or ''}".strip())
    w, h = letter
    x, y = 0.8 * inch, h - 0.9 * inch
    c.setFillColor(GOLD)
    c.rect(0, h - 0.25 * inch, w, 0.25 * inch, fill=1, stroke=0)
    if LOGO.exists():
        c.drawImage(ImageReader(str(LOGO)), x, y - 34, width=0.7 * inch, height=0.7 * inch, mask="auto")
    tx = x + 0.85 * inch
    c.setFillColor(INK)
    c.setFont("Helvetica-Bold", 20)
    c.drawString(tx, y, "The Exchange Alliance")
    c.setFont("Helvetica-Bold", 10)
    c.setFillColor(GOLD)
    c.drawString(tx, y - 15, remit.get("legal_name") or "")
    c.setFont("Helvetica", 8.5)
    c.setFillColor(MUTED)
    sub = " · ".join(v for v in ("Remitting entity", remit.get("entity_type"), f"EIN {remit['ein']}" if remit.get("ein") else "") if v)
    c.drawString(tx, y - 27, sub)
    c.drawString(tx, y - 38, "Landlord & vendor invoice")
    c.setFont("Helvetica-Bold", 22)
    c.setFillColor(INK)
    c.drawRightString(w - x, y, "INVOICE")
    c.setFont("Helvetica", 10)
    c.setFillColor(MUTED)
    c.drawRightString(w - x, y - 16, f"No. {inv.get('invoice_number') or '—'}")

    y -= 0.95 * inch
    rows = [("Vendor", inv.get("vendor_name") or "—"), ("Invoice number", inv.get("invoice_number") or "—"),
            ("Invoice date", _date(inv.get("invoice_date"))),
            ("Period", f"{_date(inv.get('period_start'))}  →  {_date(inv.get('period_end'))}"),
            ("Status", str(inv.get("status") or "—").replace("_", " ").title())]
    for label, val in rows:
        c.setFont("Helvetica", 9)
        c.setFillColor(MUTED)
        c.drawString(x, y, label.upper())
        c.setFont("Helvetica-Bold", 11)
        c.setFillColor(INK)
        c.drawString(x + 1.6 * inch, y, str(val)[:80])
        y -= 20

    y -= 10
    bx, bw = w - x - 3.0 * inch, 3.0 * inch
    rbw = w - 2 * x - bw - 0.25 * inch
    floor = 0.9 * inch + max(_remit_lines(remit, rbw)[1], 92) + 14  # the bottom boxes must clear the footer
    cols = [x, x + 3.5 * inch, x + 5.0 * inch, w - x]  # resident | hours | rate/hr | total (right edge)

    def head(yy):
        c.setFont("Helvetica-Bold", 8.5)
        c.setFillColor(MUTED)
        c.drawString(cols[0] + 4, yy, f"RESIDENTS ({len({r['resident_id'] for r in res_rows})})")
        c.drawRightString(cols[2] - 12, yy, "HOURS")
        c.drawRightString(cols[3] - 1.05 * inch, yy, "COST / HOUR")
        c.drawRightString(cols[3] - 4, yy, "TOTAL")
        c.setStrokeColor(GOLD)
        c.setLineWidth(0.6)
        c.line(x, yy - 5, w - x, yy - 5)
        return yy - 18

    y = head(y)
    if not res_rows:
        c.setFont("Helvetica", 10)
        c.setFillColor(INK)
        c.drawString(x + 4, y, "None")
        y -= 16
    for r in res_rows:
        if y < 1.0 * inch:
            c.showPage()
            c.setFont("Helvetica", 8.5)
            c.setFillColor(MUTED)
            c.drawString(x, h - 0.55 * inch, f"Invoice {inv.get('invoice_number') or ''} · {inv.get('vendor_name') or ''} · continued")
            y = head(h - 0.85 * inch)
        c.setFont("Helvetica", 10)
        c.setFillColor(INK)
        label = r["name"] + (f"  ·  {r['item']}" if r["item"] else "")
        c.drawString(cols[0] + 4, y, label[:58])
        c.drawRightString(cols[2] - 12, y, _hours(r))
        c.drawRightString(cols[3] - 1.05 * inch, y, f"{_money(r['rate'])}/hr" if r["rate"] is not None else "—")
        c.drawRightString(cols[3] - 4, y, _money(r["total"]) if r["total"] is not None else "—")
        c.setStrokeColor(colors.HexColor("#E5E7EB"))
        c.setLineWidth(0.4)
        c.line(x, y - 5, w - x, y - 5)
        y -= 17
    if any(r["reg_hours"] is not None for r in res_rows):
        c.setFont("Helvetica-Bold", 10)
        c.setFillColor(INK)
        reg = sum(r["reg_hours"] or 0 for r in res_rows)
        ot = sum(r["ot_hours"] or 0 for r in res_rows)
        c.drawString(cols[0] + 4, y, "Total hours")
        c.drawRightString(cols[2] - 12, y, f"{reg:g}" + (f" + {ot:g} OT" if ot else ""))
        c.drawRightString(cols[3] - 4, y, _money(sum(r["total"] or 0 for r in res_rows)))
        y -= 17
    for m in inv.get("ministry_breakdown") or []:  # Ministry Work: Rent & PACT covered internally, only the net is cash
        if y < floor + 40:
            c.showPage()
            y = h - 0.85 * inch
        c.setFont("Helvetica-Bold", 9)
        c.setFillColor(INK)
        c.drawString(cols[0] + 4, y - 4, f"{m['name']} · Ministry Work {_money(m['gross'])}")
        c.setFont("Helvetica", 9)
        c.setFillColor(MUTED)
        parts = [f"Rent {_money(m['rent'])} covered by ministry", f"PACT Fee {_money(m['pact'])} covered by ministry"]
        parts += [f"Savings {_money(m['savings'])}"] if m["savings"] else []
        parts += [f"LOC payback {_money(m['loan'])}"] if m["loan"] else []
        parts.append(f"Net pay {_money(m['cash'])} cash disbursed" + (f" from {m['disbursed_from']}" if m.get("disbursed_from") else ""))
        c.setFont("Helvetica", 8)
        c.drawString(cols[0] + 12, y - 16, " · ".join(parts)[:160])
        y -= 30
    if y - 20 < floor:
        c.showPage()
        y = h - 0.75 * inch + 20
    y = max(min(y - 20, 2.4 * inch), floor)
    c.setStrokeColor(GOLD)
    c.setLineWidth(1)
    c.rect(bx, y - 78, bw, 92, fill=0, stroke=1)
    _remit_box(c, x, y, rbw, remit)
    for i, (label, val, bold) in enumerate([("Total", inv.get("total_amount"), False), ("Paid", inv.get("paid_amount"), False),
                                            ("Balance due", max(inv.get("balance_due") or 0, 0), True)]):
        yy = y - i * 26
        c.setFont("Helvetica-Bold" if bold else "Helvetica", 12 if bold else 11)
        c.setFillColor(INK if bold else MUTED)
        c.drawString(bx + 12, yy - 4, label)
        c.setFillColor(INK)
        c.drawRightString(bx + bw - 12, yy - 4, _money(val))
    c.setFont("Helvetica", 8)
    c.setFillColor(MUTED)
    c.drawString(x, 0.6 * inch, f"Generated {datetime.now(timezone.utc).strftime('%b %d, %Y %H:%M UTC')} · The Exchange Alliance · {remit.get('legal_name') or ''}")
    c.showPage()
    c.save()
    return buf.getvalue()
