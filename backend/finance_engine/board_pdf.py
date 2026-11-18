"""Board PDFs: a printable, all-time copy of the Invoice Funding & Landlord Payables and TEA Organization Ledger boards."""
import io
from datetime import datetime
from zoneinfo import ZoneInfo

from fastapi.responses import StreamingResponse
from reportlab.lib import colors
from reportlab.lib.pagesizes import landscape, letter
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.units import inch
from reportlab.platypus import Image, Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

from .invoice_pdf import GOLD, INK, LOGO, MUTED

H1 = ParagraphStyle("h1", fontName="Helvetica-Bold", fontSize=18, textColor=INK, leading=22)
H2 = ParagraphStyle("h2", fontName="Helvetica-Bold", fontSize=11.5, textColor=GOLD, spaceBefore=14, spaceAfter=5)
SM = ParagraphStyle("sm", fontName="Helvetica", fontSize=8.5, textColor=MUTED, leading=11)
CELL = ParagraphStyle("cell", fontName="Helvetica", fontSize=8, textColor=INK, leading=10)


def money(v) -> str:
    v = round(v or 0, 2)
    return f"-${-v:,.2f}" if v < 0 else f"${v:,.2f}"


def kpis(pairs: list) -> Table:
    t = Table([[Paragraph(k, SM) for k, _ in pairs], [Paragraph(f"<b>{v}</b>", ParagraphStyle("k", fontName="Helvetica-Bold", fontSize=13, textColor=INK)) for _, v in pairs]],
              colWidths=[10 * inch / len(pairs)] * len(pairs))
    t.setStyle(TableStyle([("BOX", (0, 0), (-1, -1), 0.6, GOLD), ("INNERGRID", (0, 0), (-1, -1), 0.3, colors.HexColor("#E5E7EB")),
                           ("BACKGROUND", (0, 0), (-1, -1), colors.HexColor("#FFFBEB")), ("TOPPADDING", (0, 0), (-1, -1), 5), ("BOTTOMPADDING", (0, 0), (-1, -1), 5)]))
    return t


def table(head: list, rows: list, widths: list, money_cols=(), total: list | None = None) -> Table:
    body = [[Paragraph(f"<b>{h}</b>", CELL) for h in head]] + [[Paragraph(str(c if c not in (None, "") else "—"), CELL) for c in r] for r in rows]
    if not rows:
        body.append([Paragraph("Nothing here", SM)] + [""] * (len(head) - 1))
    if total:
        body.append([Paragraph(f"<b>{c}</b>", CELL) for c in total])
    t = Table(body, colWidths=[w * inch for w in widths], repeatRows=1)
    st = [("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#F3F4F6")), ("LINEBELOW", (0, 0), (-1, 0), 0.6, GOLD),
          ("ROWBACKGROUNDS", (0, 1), (-1, -1 if not total else -2), [colors.white, colors.HexColor("#FAFAFA")]),
          ("GRID", (0, 0), (-1, -1), 0.25, colors.HexColor("#E5E7EB")), ("VALIGN", (0, 0), (-1, -1), "TOP")]
    st += [("ALIGN", (c, 0), (c, -1), "RIGHT") for c in money_cols]
    if total:
        st += [("LINEABOVE", (0, -1), (-1, -1), 0.8, INK), ("BACKGROUND", (0, -1), (-1, -1), colors.HexColor("#FFFBEB"))]
    if not rows:
        st.append(("SPAN", (0, 1), (-1, 1)))
    t.setStyle(TableStyle(st))
    return t


def render(title: str, subtitle: str, story: list, filename: str) -> StreamingResponse:
    buf = io.BytesIO()
    stamp = datetime.now(ZoneInfo("America/New_York")).strftime("%b %-d, %Y %-I:%M %p ET")

    def foot(c, doc):
        c.saveState()
        c.setFont("Helvetica", 7.5)
        c.setFillColor(MUTED)
        c.drawString(0.5 * inch, 0.35 * inch, f"The Exchange Alliance · {title} · all time · printed {stamp}")
        c.drawRightString(10.5 * inch, 0.35 * inch, f"Page {doc.page}")
        c.restoreState()
    doc = SimpleDocTemplate(buf, pagesize=landscape(letter), leftMargin=0.5 * inch, rightMargin=0.5 * inch, topMargin=0.5 * inch, bottomMargin=0.6 * inch, title=title)
    head = Table([[Image(str(LOGO), 0.6 * inch, 0.6 * inch) if LOGO.exists() else "", [Paragraph(title, H1), Paragraph(subtitle, SM)]]], colWidths=[0.8 * inch, 9.2 * inch])
    head.setStyle(TableStyle([("VALIGN", (0, 0), (-1, -1), "MIDDLE"), ("LINEBELOW", (0, 0), (-1, 0), 1.2, GOLD), ("BOTTOMPADDING", (0, 0), (-1, -1), 8)]))
    doc.build([head, Spacer(1, 10), *story], onFirstPage=foot, onLaterPages=foot)
    buf.seek(0)
    return StreamingResponse(buf, media_type="application/pdf", headers={"Content-Disposition": f'attachment; filename="{filename}"'})


def landlord_story(d: dict) -> list:
    p, a = d["payables"], d["awaiting"]
    net = p["net_when_funded"]
    s = [kpis([("Awaiting funding", money(a["total"])), ("Gross landlord payable", money(p["gross_total"])),
               ("Checks written + reimbursements", money(p["checks_written"] + p["reimbursements"])), ("Net once open invoices fund", f"Ahead {money(-net)}" if net < 0 else money(net))])]
    s += [Paragraph(f"Open employer invoices awaiting funding · {a['count']}", H2),
          table(["Employer", "Invoice", "Opened", "Work period", "Days open", "Status", "Awaiting", "Rent share"],
                [[e["employer"], f"#{i['number']}", i["opened"], i["period"], i["days_open"], i["status"], money(i["awaiting"]), money(i["rent"])] for e in a["employers"] for i in e["invoices"]],
                [2.0, 0.9, 0.9, 1.9, 0.8, 0.9, 1.3, 1.3], (6, 7), ["Total", "", "", "", "", "", money(a["total"]), money(sum(e["rent"] for e in a["employers"]))])]
    w = d["write_check"]
    s += [Paragraph(f"Landlord payable · {d['landlord']['name']}", H2),
          table(["Line", "Amount"], [["Rent on funded invoices", money(p["gross_funded"])], ["Rent on invoices still open", money(p["gross_open"])],
                                     ["Less checks already written", money(-p["checks_written"])], ["Less reimbursements owed back", money(-p["reimbursements"])],
                                     ["Net check to write now", money(w["net"])], ["Ahead of the landlord by", money(w["ahead"])]],
                [6.0, 2.0], (1,), ["Net once open invoices fund", f"Ahead {money(-net)}" if net < 0 else money(net)])]
    s += [Paragraph(f"Checks written to the landlord · {len(d['checks'])}", H2),
          table(["Date", "Method", "Check #", "Covers", "Tied to", "Amount"],
                [[c["date"], c["method"], c.get("check_number"), c.get("covers"), c["tied_to"], money(c["amount"])] for c in d["checks"]],
                [0.9, 0.9, 0.9, 1.9, 4.2, 1.2], (5,), ["Total", "", "", "", "", money(p["checks_written"])])]
    s += [Paragraph(f"Reimbursements the landlord owes back · {len(d['reimbursements'])}", H2),
          table(["Date", "Description", "Status", "Amount"], [[x["date"], x.get("description"), x.get("status"), money(x["amount"])] for x in d["reimbursements"]],
                [1.0, 6.0, 1.5, 1.5], (3,), ["Total", "", "", money(p["reimbursements"])])]
    s += [Paragraph(f"Funding log · invoices funded · {len(d['funding_log'])}", H2),
          table(["Received", "Employer", "Invoice", "Method", "Reference", "Received amt", "Rent share", "Net due after"],
                [[f["received_on"], f["employer"], f"#{f['number']}", f.get("method"), f.get("reference"), money(f["received"]), money(f["rent"]), money(f["net_due_after"])] for f in d["funding_log"]],
                [0.9, 2.0, 0.9, 0.9, 1.6, 1.2, 1.2, 1.3], (5, 6, 7))]
    return s


def org_story(d: dict) -> list:
    t, ll = d["totals"], d["landlord"]
    s = [kpis([("Total invoiced to employers", money(t["invoiced"])), ("Total received from employers", money(t["received"])),
               ("Total distributed to residents", money(t["distributed"])), ("Total currently held by TEA", money(t["held"]))])]
    s += [Paragraph(f"By pay week · {len(d['weeks'])} weeks", H2),
          table(["Pay week", "Invoices", "Rows", "Waiting", "Invoice sent", "Received from employer", "Distributed to residents", "TEA net position"],
                [[f"Week ending {w['week']}", len(w["invoices"]), len(w["residents"]), sum(1 for x in w["residents"] if x["status"] == "waiting") or "",
                  money(w["invoiced"]), money(w["received"]), money(w["distributed"]), money(w["net"])] for w in d["weeks"]],
                [1.7, 0.8, 0.7, 0.8, 1.4, 1.5, 1.6, 1.5], (4, 5, 6, 7),
                ["Total", sum(len(w["invoices"]) for w in d["weeks"]), sum(len(w["residents"]) for w in d["weeks"]), "", money(t["invoiced"]), money(t["received"]), money(t["distributed"]), money(t["held"])])]
    s += [Paragraph("Landlord · rent escrow", H2),
          table(["Line", "Amount"], [["Rent owed to the landlord (received)", money(ll["rent_owed"])], ["Paid to the landlord", money(ll["paid"])]], [6.0, 2.0], (1,),
                ["Outstanding", money(ll["outstanding"])])]
    s += [Paragraph("TEA's own money, separate from resident balances. Each amount counts in the month it happened. Distributed is pay minus rent and case management. "
                    "Archived residents are left out.", SM)]
    return s
