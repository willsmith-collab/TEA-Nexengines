"""Clean one-page PDF of an invoice: vendor, number, date, period, linked residents, total, paid, balance due (Print / Download PDF)."""
import io
from datetime import datetime, timezone

from reportlab.lib import colors
from reportlab.lib.pagesizes import letter
from reportlab.lib.units import inch
from reportlab.pdfgen import canvas

GOLD = colors.HexColor("#B8860B")
INK = colors.HexColor("#111827")
MUTED = colors.HexColor("#6B7280")


def _money(v) -> str:
    return f"${(v or 0):,.2f}"


def _date(v) -> str:
    if not v:
        return "—"
    try:
        return datetime.fromisoformat(str(v)[:10]).strftime("%b %d, %Y")
    except ValueError:
        return str(v)


def invoice_pdf(inv: dict, residents: list) -> bytes:
    buf = io.BytesIO()
    c = canvas.Canvas(buf, pagesize=letter)
    c.setTitle(f"Invoice {inv.get('invoice_number') or ''}".strip())
    w, h = letter
    x, y = 0.8 * inch, h - 0.9 * inch
    c.setFillColor(GOLD)
    c.rect(0, h - 0.25 * inch, w, 0.25 * inch, fill=1, stroke=0)
    c.setFillColor(INK)
    c.setFont("Helvetica-Bold", 20)
    c.drawString(x, y, "The Exchange Alliance")
    c.setFont("Helvetica", 10)
    c.setFillColor(MUTED)
    c.drawString(x, y - 16, "Landlord & vendor invoice")
    c.setFont("Helvetica-Bold", 22)
    c.setFillColor(INK)
    c.drawRightString(w - x, y, "INVOICE")
    c.setFont("Helvetica", 10)
    c.setFillColor(MUTED)
    c.drawRightString(w - x, y - 16, f"No. {inv.get('invoice_number') or '—'}")

    y -= 0.75 * inch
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
    c.setFont("Helvetica", 9)
    c.setFillColor(MUTED)
    c.drawString(x, y, f"LINKED RESIDENTS ({len(residents)})")
    y -= 16
    c.setFont("Helvetica", 11)
    c.setFillColor(INK)
    if not residents:
        c.drawString(x + 0.15 * inch, y, "None")
        y -= 16
    for i, name in enumerate(residents):
        if y < 2.6 * inch:
            c.drawString(x + 0.15 * inch, y, f"… and {len(residents) - i} more")
            y -= 16
            break
        c.drawString(x + 0.15 * inch, y, f"•  {name}")
        y -= 16

    y = min(y - 20, 2.4 * inch)
    bx, bw = w - x - 3.0 * inch, 3.0 * inch
    c.setStrokeColor(GOLD)
    c.setLineWidth(1)
    c.rect(bx, y - 78, bw, 92, fill=0, stroke=1)
    for i, (label, val, bold) in enumerate([("Total", inv.get("total_amount"), False), ("Paid", inv.get("paid_amount"), False),
                                            ("Balance due", inv.get("balance_due"), True)]):
        yy = y - i * 26
        c.setFont("Helvetica-Bold" if bold else "Helvetica", 12 if bold else 11)
        c.setFillColor(INK if bold else MUTED)
        c.drawString(bx + 12, yy - 4, label)
        c.setFillColor(INK)
        c.drawRightString(bx + bw - 12, yy - 4, _money(val))
    c.setFont("Helvetica", 8)
    c.setFillColor(MUTED)
    c.drawString(x, 0.6 * inch, f"Generated {datetime.now(timezone.utc).strftime('%b %d, %Y %H:%M UTC')} · The Exchange Alliance")
    c.showPage()
    c.save()
    return buf.getvalue()
