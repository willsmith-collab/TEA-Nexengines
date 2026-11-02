"""Clean one-page PDF of an invoice: vendor, number, date, period, linked residents, total, paid, balance due (Print / Download PDF)."""
import io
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


def invoice_pdf(inv: dict, residents: list, remit: dict | None = None) -> bytes:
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
    c.setFont("Helvetica", 9)
    c.setFillColor(MUTED)
    c.drawString(x, y, f"LINKED RESIDENTS ({len(residents)})")
    y -= 16
    c.setFont("Helvetica", 11)
    c.setFillColor(INK)
    if not residents:
        c.drawString(x + 0.15 * inch, y, "None")
        y -= 16
    bx, bw = w - x - 3.0 * inch, 3.0 * inch
    rbw = w - 2 * x - bw - 0.25 * inch
    floor = 0.9 * inch + max(_remit_lines(remit, rbw)[1], 92) + 14  # the bottom boxes must clear the footer
    for i, name in enumerate(residents):
        if y < floor + 36:
            c.drawString(x + 0.15 * inch, y, f"… and {len(residents) - i} more")
            y -= 16
            break
        c.drawString(x + 0.15 * inch, y, f"•  {name}")
        y -= 16

    y = max(min(y - 20, 2.4 * inch), floor)
    c.setStrokeColor(GOLD)
    c.setLineWidth(1)
    c.rect(bx, y - 78, bw, 92, fill=0, stroke=1)
    _remit_box(c, x, y, rbw, remit)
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
    c.drawString(x, 0.6 * inch, f"Generated {datetime.now(timezone.utc).strftime('%b %d, %Y %H:%M UTC')} · The Exchange Alliance · {remit.get('legal_name') or ''}")
    c.showPage()
    c.save()
    return buf.getvalue()
