"""Financial Statement PDF for a bank, lender or investor: the Finance Report's month / week / all time, aggregate only (no resident names)."""
import asyncio
import io
import json
import os
import uuid
from datetime import datetime, timezone

from reportlab.lib import colors
from reportlab.lib.pagesizes import letter
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import inch
from reportlab.platypus import PageBreak, Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

from .bank_report import LIGHT, LINE, Numbered, _d, r2, usd
from .cash_ledger import REG
from .invoice_pdf import GOLD, INK, MUTED

ORG = "The Exchange Alliance"
MODEL = ("anthropic", "claude-sonnet-5-5")
BUCKET = {"savings": "Resident savings (held in trust)", "escrow": "Rent collected, not yet paid to landlords"}


async def cash_at(db, end: str) -> list:
    """Each register account's balance on the period end date (opening lines reset the running total)."""
    out = []
    for acct in await db[REG].distinct("account_id"):
        a = await db.bank_accounts.find_one({"id": acct}, {"_id": 0, "name": 1, "nickname": 1, "last4": 1, "kind": 1})
        run = 0.0
        async for y in db[REG].find({"account_id": acct, "archived": {"$ne": True}, "date": {"$lte": end}}, {"_id": 0, "amount": 1, "kind": 1}).sort([("date", 1), ("at", 1)]):
            run = r2(y["amount"] if y["kind"] in ("opening_balance", "opening_deposit") else run + y["amount"])
        nm = (a or {}).get("nickname") or (a or {}).get("name") or acct
        out.append([nm + (f" ...{a['last4']}" if a and a.get("last4") else ""), run])
    return out


def _int(o: dict | None, key: str) -> float | None:
    return None if o is None else next((x["amount"] for x in o.get("internal") or [] if x["key"] == key), 0.0)


def _part(o: dict | None, key: str) -> float | None:
    return None if o is None else next((x["amount"] for x in (o.get("summary") or {}).get("out_parts") or [] if x["key"] == key), 0.0)


def _chg(a: float, b: float) -> str:
    if not b:
        return "—" if not a else "new"
    p = (a - b) / abs(b) * 100
    return f"{'+' if p >= 0 else ''}{p:,.0f}%"


async def summary_text(facts: dict) -> str:
    from emergentintegrations.llm.chat import LlmChat, UserMessage  # noqa: PLC0415
    sysm = ("You write the executive summary of a financial statement for a faith-based transitional housing and workforce nonprofit, The Exchange Alliance (TEA). "
            "Readers are bankers, lenders and investors. From the JSON facts write 4 short paragraphs (max 280 words total): performance this period vs the previous period; "
            "program impact (residents served, wages earned by residents, rent and fees collected); cash position and resident funds held in trust; outlook and the two or three "
            "most important things to watch. If org_registers_start is after the period start, say the organization's own accounts are tracked from that date only. Professional, confident, factual. Use only numbers in the data, no markdown, no bullet symbols, no headings, never name residents.")
    chat = LlmChat(api_key=os.environ["EMERGENT_LLM_KEY"], session_id=f"stmt-{uuid.uuid4().hex}", system_message=sysm).with_model(*MODEL)
    return (await asyncio.wait_for(chat.send_message(UserMessage(text=json.dumps(facts, default=str))), timeout=90)).strip()


def build(ov: dict, pov: dict | None, org: dict, porg: dict | None, cash: list, card: dict, notes: str, by: str, org_start: str | None = None) -> bytes:
    ss = getSampleStyleSheet()
    H1 = ParagraphStyle("h1", parent=ss["Heading1"], fontName="Helvetica-Bold", fontSize=13.5, textColor=INK, spaceAfter=5, spaceBefore=12)
    P = ParagraphStyle("p", parent=ss["BodyText"], fontSize=8.5, textColor=MUTED, leading=11.5)
    N = ParagraphStyle("n", parent=P, fontSize=10, leading=14.5, textColor=INK, spaceAfter=7)
    W = letter[0] - 1.3 * inch
    cmp = pov is not None

    def table(head, body, widths, money=(), total=None, bold=()):
        t = Table([head, *body] + ([total] if total else []), colWidths=[w * W for w in widths], repeatRows=1)
        st = [("FONT", (0, 0), (-1, 0), "Helvetica-Bold", 8), ("FONT", (0, 1), (-1, -1), "Helvetica", 8.3), ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
              ("BACKGROUND", (0, 0), (-1, 0), INK), ("LINEBELOW", (0, 0), (-1, -1), 0.25, LINE), ("TOPPADDING", (0, 0), (-1, -1), 3.5), ("BOTTOMPADDING", (0, 0), (-1, -1), 3.5),
              ("ROWBACKGROUNDS", (0, 1), (-1, -2 if total else -1), [colors.white, LIGHT])]
        st += [("ALIGN", (c, 0), (c, -1), "RIGHT") for c in money] + [("FONT", (0, r), (-1, r), "Helvetica-Bold", 8.3) for r in bold]
        if total:
            st += [("FONT", (0, -1), (-1, -1), "Helvetica-Bold", 8.6), ("LINEABOVE", (0, -1), (-1, -1), 1.2, GOLD), ("BACKGROUND", (0, -1), (-1, -1), colors.HexColor("#FEF9E7"))]
        t.setStyle(TableStyle(st))
        return t

    def row3(label, a, b=None):
        return [label, usd(a), usd(b), _chg(a, b)] if cmp else [label, usd(a)]

    head = ["", ov["label"], pov["label"], "Change"] if cmp else ["", ov["label"]]
    wid = [0.46, 0.2, 0.2, 0.14] if cmp else [0.7, 0.3]
    mon = (1, 2, 3) if cmp else (1,)
    s, ps = ov["summary"], (pov or {}).get("summary") or {}
    cats = {c["key"]: c for c in ov["categories"]}
    pcats = {c["key"]: c for c in (pov or {}).get("categories", [])}
    held = s.get("held_by_bucket") or {}
    period = f"{_d(ov['date_from'])} – {_d(ov['date_to'])}" if ov.get("kind") != "all" else f"All time through {_d(ov['date_to'])}"

    out = [Spacer(1, 1.6 * inch), Paragraph(ORG, ParagraphStyle("o", parent=H1, fontSize=26, leading=30, textColor=INK)),
           Paragraph("Financial Statement", ParagraphStyle("t", parent=H1, fontSize=17, textColor=GOLD, spaceBefore=2)),
           Paragraph(f"<b>{ov['label']}</b> · {period}", ParagraphStyle("pl", parent=N, fontSize=12, spaceBefore=10)),
           Spacer(1, 0.25 * inch),
           Paragraph(f"Prepared {datetime.now(timezone.utc).strftime('%B %d, %Y')} by {by}. Internal, unaudited statement prepared on a cash basis from TEA's "
                     "bank, petty cash and Ministry Card registers and its resident program ledger. Resident-level detail is withheld for privacy; all figures are totals.", P),
           PageBreak(), Paragraph("1. Executive summary", H1)]
    out += [Paragraph(p.strip(), N) for p in (notes or "The written summary is not available for this run · all figures below are complete.").split("\n") if p.strip()]

    out += [Paragraph("2. Key figures", H1),
            table(head, [row3("Organization income", org["money_in"], (porg or {}).get("money_in")),
                         row3("Organization expenses", org["money_out"], (porg or {}).get("money_out")),
                         row3("Organization net", org["net"], (porg or {}).get("net")),
                         row3("Wages earned by residents (verified paychecks, by pay period)", ov.get("earned") or 0, (pov or {}).get("earned")),
                         row3("Employer pay received for resident labor (cash in)", s["in"], ps.get("in")),
                         row3("Rent collected from residents", _int(ov, "rent"), _int(pov, "rent")),
                         row3("PACT Fee (case management fee) collected", _int(ov, "cm"), _int(pov, "cm")),
                         row3("Resident payouts (net wages paid to residents)", _part(ov, "payouts"), _part(pov, "payouts")),
                         row3("Landlord rent checks paid", _part(ov, "landlord"), _part(pov, "landlord")),
                         row3("Paid out for residents (payouts, rent, program spending)", s["out"], ps.get("out")),
                         row3("Resident funds held in trust (period end)", s.get("held", 0), ps.get("held")),
                         row3("Line of credit owed by residents (period end)", s.get("loans_out", 0), ps.get("loans_out"))]
                  + ([["Residents served", str(ov.get("residents_active") or 0), str((pov or {}).get("residents_active") or 0), ""]] if cmp else [["Residents served", str(ov.get("residents_active") or 0)]]),
                  wid, mon)]

    def lines(rows, prow):
        pm = {k: v for k, _, v in (prow or [])}
        keys = [k for k, _, _ in rows] + [k for k in pm if k not in {k for k, _, _ in rows}]
        cur = {k: v for k, _, v in rows}
        return [row3(k, cur.get(k, 0.0), pm.get(k, 0.0)) for k in keys]

    inc, pinc = org["income"], (porg or {}).get("income")
    exp = [[c["category"], c["count"], c["spent"]] for c in org["categories"] if c["spent"]]
    pexp = [[c["category"], c["count"], c["spent"]] for c in (porg or {}).get("categories", []) if c["spent"]] if porg else None
    out += [Paragraph("3. Statement of activities · organization accounts", H1),
            Paragraph("Money in and out of TEA's bank, petty cash and Ministry Card. Transfers between TEA's own accounts are excluded.", P), Spacer(1, 4),
            table(head, [["Income", *[""] * (len(head) - 1)], *lines(inc, pinc)], wid, mon, row3("Total income", org["money_in"], (porg or {}).get("money_in")), bold=(1,)),
            Spacer(1, 6),
            table(head, [["Expenses", *[""] * (len(head) - 1)], *lines(exp, pexp)], wid, mon, row3("Total expenses", org["money_out"], (porg or {}).get("money_out")), bold=(1,)),
            Spacer(1, 6),
            table(head, [], wid, mon, row3("Net change in organization cash", org["net"], (porg or {}).get("net")))]

    prog = [row3(f"{c['label']} · {c['in_label'].lower()}", c["in"], (pcats.get(k) or {}).get("in")) for k, c in cats.items() if c["in"] or (pcats.get(k) or {}).get("in")]
    prog += [row3(f"{c['label']} · {c['out_label'].lower()}", c["out"], (pcats.get(k) or {}).get("out")) for k, c in cats.items() if c["out"] or (pcats.get(k) or {}).get("out")]
    out += [Paragraph("4. Program activity · resident ledger", H1),
            Paragraph("How residents' earnings moved through the program: wages, savings, rent, program fees and payouts.", P), Spacer(1, 4),
            table(head, prog or [row3("No program activity", 0, 0)], wid, mon)]

    total_cash = r2(sum(v for _, v in cash))
    out += [Paragraph("5. Cash position", H1),
            table(["Account", f"Balance {_d(ov['date_to'])}"], [[n, usd(v)] for n, v in cash], [0.7, 0.3], (1,), ["Total cash in TEA accounts", usd(total_cash)]),
            Spacer(1, 6),
            table(["Ministry Card ...4933 (current)", "Amount"], [["Balance owed on the card", usd(card.get("owed", 0))], ["Credit limit", usd(card.get("limit", 0))],
                                                               ["Available", usd(card.get("available", 0))]], [0.7, 0.3], (1,)),
            Spacer(1, 6),
            table(["Resident funds held in trust", "Amount"], [[BUCKET.get(k, k), usd(v)] for k, v in held.items()], [0.7, 0.3], (1,), ["Total held for residents", usd(s.get("held", 0))]),
            Spacer(1, 6),
            table(["Receivable from residents", "Amount"], [["Line of credit owed by residents", usd(s.get("loans_out", 0))]], [0.7, 0.3], (1,))]

    out += [Paragraph("6. Notes", H1)] + [Paragraph(f"{i}. {t}", P) for i, t in enumerate([
        *([f"TEA's bank, petty cash and Ministry Card registers begin on {_d(org_start)}. Organization income and expenses before that date are not in this statement; "
           "program activity (section 4) covers the full period."] if org_start and ov["date_from"] < org_start else []),
        "Basis: cash basis. Amounts are recorded when money moves; weekly rent and fee charges that have not been paid are shown as resident line of credit, not income.",
        "Resident funds held in trust are residents' savings plus rent withheld from their pay that has not yet been paid to landlords (all rent withheld to date minus all "
        "landlord rent checks to date). They belong to residents and are not TEA operating funds. Cash already handed to residents is not counted.",
        "Organization income and expenses come from TEA's bank, petty cash and Ministry Card registers; transfers between these accounts are not income or expense.",
        "Program activity comes from TEA's resident ledger, built from verified paychecks and employer invoices. Wages earned count every verified paycheck in its pay period; "
        "employer pay received counts only money employers have actually paid (invoices marked paid), so it can trail wages earned until invoices are collected.",
        "This statement is internal and unaudited. Figures may change if late paychecks, invoices or corrections are recorded for the period.",
        "Resident names and personal details are withheld."], 1)]

    buf = io.BytesIO()
    SimpleDocTemplate(buf, pagesize=letter, leftMargin=0.65 * inch, rightMargin=0.65 * inch, topMargin=0.75 * inch, bottomMargin=0.75 * inch,
                      title=f"{ORG} Financial Statement · {ov['label']}", author=ORG).build(out, canvasmaker=Numbered)
    return buf.getvalue()
