"""Bank Report (super admin): a bank-ready PDF for loan applications, cash-flow verification and account activity review.
Built from the real cash registers (TEA-First Reliance ...1403 and the Petty Cash drawer), the debt schedule and resident balances."""
import io
import re
from collections import defaultdict
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import StreamingResponse
from reportlab.lib import colors
from reportlab.lib.enums import TA_CENTER
from reportlab.lib.pagesizes import letter
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import inch
from reportlab.pdfgen import canvas as rl_canvas
from reportlab.platypus import Image, KeepTogether, PageBreak, Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

from .cash_ledger import OPERATING, PETTY, REG, savings_held
from .invoice_pdf import GOLD, INK, LOGO, MUTED

ORG = "The Learning Institute for Empowerment, LLC"
ACCTS = [(OPERATING, "TEA-First Reliance ...1403 · Operating"), (PETTY, "Petty Cash Clearing Drawer")]
OPENING = ("opening_balance", "opening_deposit", "imprest_open")
TRANSFER = ("petty_replenish",)
LABEL = {"check_deposit": "Resident paycheck deposited", "check_deposit_reversal": "Paycheck deposit reversed", "cash_back": "Cash paid to resident",
         "cash_back_reversal": "Cash paid to resident · reversed", "payroll_float": "Payday float", "payroll_float_reversal": "Payday float · returned",
         "employer_payment": "Employer invoice payment", "employer_payment_reversal": "Employer invoice payment · reversed", "invoice_cash_payment": "Invoice paid in cash", "invoice_cash_payment_reversal": "Invoice cash payment · reversed", "digital_payment": "Resident Zelle / Cash App", "manual_deposit": "Deposit",
         "manual_tx": "Recorded transaction", "manual_tx_reversal": "Recorded transaction · reversed", "bill_payment": "Bill / vendor payment",
         "petty_replenish": "Transfer between TEA accounts", "opening_balance": "Opening balance", "opening_deposit": "Opening deposit", "imprest_open": "Drawer float opened"}
PAYROLL = ("check_deposit", "check_deposit_reversal", "cash_back", "cash_back_reversal", "payroll_float", "payroll_float_reversal")
VENDOR = ("bill_payment",)
SOURCE = {"check_deposit": "Resident paychecks (employer checks deposited)", "employer_payment": "Employer invoice payments (staffing)",
          "manual_deposit": "Deposits", "manual_tx": "Other recorded income"}
LIGHT = colors.HexColor("#F3F4F6")
LINE = colors.HexColor("#D1D5DB")


def usd(v: float) -> str:
    return f"-${abs(v):,.2f}" if v < -0.004 else f"${v:,.2f}"


def r2(x: float) -> float:
    return round(x + 1e-9, 2)


def _d(s: str) -> str:
    try:
        return datetime.fromisoformat(s[:10]).strftime("%m/%d/%Y")
    except ValueError:
        return s


async def gather(db, start: str, end: str) -> dict:
    out = {"accounts": []}
    test_ids = {x["id"] async for x in db.re_residents.find({"$or": [{"is_test": True}, {"first_name": {"$regex": "^TEST", "$options": "i"}},
                                                                    {"last_name": {"$regex": "^TEST", "$options": "i"}}]}, {"_id": 0, "id": 1})}
    is_test = re.compile(r"(^|[\s·])TEST([\s_]|$)")
    for aid, name in ACCTS:
        acct = await db.bank_accounts.find_one({"id": aid}, {"_id": 0, "balance": 1, "nickname": 1, "last4": 1}) or {}
        prev = await db[REG].find({"account_id": aid, "archived": {"$ne": True}, "date": {"$lt": start}}, {"_id": 0, "balance_after": 1}).sort([("date", -1), ("at", -1)]).limit(1).to_list(1)
        rows = await db[REG].find({"account_id": aid, "archived": {"$ne": True}, "date": {"$gte": start, "$lte": end}}, {"_id": 0}).sort([("date", 1), ("at", 1)]).to_list(20000)
        rows = [x for x in rows if x.get("resident_id") not in test_ids and not is_test.search(str(x.get("memo") or ""))]  # QA records never go to a bank
        opening = (prev[0].get("balance_after") or 0.0) if prev else 0.0
        opening = r2(opening + sum(x["amount"] for x in rows if x["kind"] in OPENING))  # an account opened inside the period starts from its opening deposit
        flow = [x for x in rows if x["kind"] not in TRANSFER and x["kind"] not in OPENING]
        out["accounts"].append({"id": aid, "name": name, "current": r2(acct.get("balance") or 0), "opening": r2(opening), "rows": rows,
                                "in": r2(sum(x["amount"] for x in flow if x["amount"] > 0)), "out": r2(-sum(x["amount"] for x in flow if x["amount"] < 0)),
                                "transfers": r2(sum(x["amount"] for x in rows if x["kind"] in TRANSFER)),
                                "closing": r2(rows[-1].get("balance_after") if rows else opening)})
    allrows = [x for a in out["accounts"] for x in a["rows"]]
    out["payroll"] = [x for x in allrows if x["kind"] in PAYROLL]
    out["vendor"] = [x for x in allrows if x["kind"] in VENDOR or (x["kind"] == "manual_tx" and x["amount"] < 0)]
    src = defaultdict(float)
    for x in allrows:
        base = x["kind"].replace("_reversal", "")
        if x["kind"] in OPENING or x["kind"] in TRANSFER or base not in SOURCE or (base == "manual_tx" and x["amount"] < 0 and not x["kind"].endswith("_reversal")):
            continue
        src[SOURCE[base]] += x["amount"]
    out["sources"] = sorted(((k, r2(v)) for k, v in src.items() if abs(v) > 0.004), key=lambda kv: -kv[1])
    out["debts"] = await db.fin_debts.find({"active": True}, {"_id": 0}).sort("order", 1).to_list(200)
    out["savings"] = await savings_held(db)
    from .dues import weeks_for  # noqa: PLC0415
    loc = []
    async for res in db.re_residents.find({"status": "active", "is_test": {"$ne": True}, "first_name": {"$not": {"$regex": "^TEST"}}}, {"_id": 0, "id": 1, "first_name": 1, "last_name": 1}):
        try:
            v = (await weeks_for(db, res["id"])).get("line_of_credit") or 0
        except HTTPException:
            continue
        if v > 0.004:
            loc.append((f"{res.get('first_name', '')} {res.get('last_name', '')}".strip(), r2(v)))
    out["loc"] = sorted(loc, key=lambda kv: -kv[1])
    return out


class Numbered(rl_canvas.Canvas):
    def __init__(self, *a, **k):
        super().__init__(*a, **k)
        self._pages = []

    def showPage(self):  # noqa: N802
        self._pages.append(dict(self.__dict__))
        self._startPage()

    def save(self):
        n = len(self._pages)
        for i, p in enumerate(self._pages, 1):
            self.__dict__.update(p)
            self.setFont("Helvetica", 7.5)
            self.setFillColor(MUTED)
            self.drawString(0.75 * inch, 0.5 * inch, f"{ORG} · Bank Report · Confidential")
            self.drawRightString(letter[0] - 0.75 * inch, 0.5 * inch, f"Page {i} of {n}")
            if i > 1:
                self.setStrokeColor(GOLD)
                self.setLineWidth(0.6)
                self.line(0.75 * inch, letter[1] - 0.55 * inch, letter[0] - 0.75 * inch, letter[1] - 0.55 * inch)
            super().showPage()
        super().save()


def build_pdf(d: dict, start: str, end: str, by: str) -> bytes:
    ss = getSampleStyleSheet()
    H1 = ParagraphStyle("h1", parent=ss["Heading1"], fontName="Helvetica-Bold", fontSize=15, textColor=INK, spaceAfter=4, spaceBefore=6)
    H2 = ParagraphStyle("h2", parent=ss["Heading2"], fontName="Helvetica-Bold", fontSize=11, textColor=INK, spaceAfter=4, spaceBefore=10)
    P = ParagraphStyle("p", parent=ss["BodyText"], fontSize=8.5, textColor=MUTED, leading=11)
    C = ParagraphStyle("c", parent=P, fontSize=7.5, leading=9, textColor=INK)
    W = letter[0] - 1.5 * inch

    def table(head, body, widths, total=None, money_cols=()):
        data = [head, *body] + ([total] if total else [])
        t = Table(data, colWidths=[w * W for w in widths], repeatRows=1)
        st = [("FONT", (0, 0), (-1, 0), "Helvetica-Bold", 7.5), ("FONT", (0, 1), (-1, -1), "Helvetica", 7.5),
              ("TEXTCOLOR", (0, 0), (-1, 0), colors.white), ("BACKGROUND", (0, 0), (-1, 0), INK),
              ("LINEBELOW", (0, 0), (-1, -1), 0.25, LINE), ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
              ("TOPPADDING", (0, 0), (-1, -1), 3), ("BOTTOMPADDING", (0, 0), (-1, -1), 3),
              ("ROWBACKGROUNDS", (0, 1), (-1, -1 if not total else -2), [colors.white, LIGHT])]
        for c in money_cols:
            st.append(("ALIGN", (c, 0), (c, -1), "RIGHT"))
        if total:
            st += [("FONT", (0, -1), (-1, -1), "Helvetica-Bold", 7.8), ("LINEABOVE", (0, -1), (-1, -1), 1, GOLD), ("BACKGROUND", (0, -1), (-1, -1), colors.HexColor("#FEF9E7"))]
        t.setStyle(TableStyle(st))
        return t

    s = []
    # cover
    s.append(Spacer(1, 1.2 * inch))
    if LOGO.exists():
        s.append(Image(str(LOGO), width=1.3 * inch, height=1.3 * inch))
    cov = ParagraphStyle("cov", parent=H1, alignment=TA_CENTER, fontSize=20, leading=24)
    s += [Spacer(1, 0.3 * inch), Paragraph(ORG, cov), Spacer(1, 0.1 * inch),
          Paragraph("Bank Report · Cash Flow &amp; Account Activity", ParagraphStyle("cs", parent=cov, fontSize=13, textColor=GOLD)),
          Spacer(1, 0.35 * inch), Paragraph(f"Reporting period: <b>{_d(start)} – {_d(end)}</b>", ParagraphStyle("cp", parent=P, alignment=TA_CENTER, fontSize=11, textColor=INK)),
          Spacer(1, 0.1 * inch), Paragraph("Accounts covered: TEA-First Reliance ...1403 (operating) · Petty Cash Clearing Drawer", ParagraphStyle("ca", parent=P, alignment=TA_CENTER)),
          Spacer(1, 1.6 * inch),
          Paragraph(f"Prepared {datetime.now(timezone.utc).strftime('%B %d, %Y')} by {by} · figures come from TEA's recorded cash registers, debt schedule and resident ledgers.", ParagraphStyle("cf", parent=P, alignment=TA_CENTER, fontSize=8)),
          PageBreak()]
    A = d["accounts"]
    tin, tout = sum(a["in"] for a in A), sum(a["out"] for a in A)
    # 1. cash flow summary
    s += [Paragraph("1. Cash Flow Summary", H1), Paragraph("Money in and out of TEA's accounts during the period. Transfers between TEA's own accounts (drawer replenishments) are shown apart and are not counted as money in or out.", P), Spacer(1, 6)]
    rows = [["Opening balance", *[usd(a["opening"]) for a in A], usd(sum(a["opening"] for a in A))],
            ["Money in", *[usd(a["in"]) for a in A], usd(tin)],
            ["Money out", *[usd(-a["out"]) for a in A], usd(-tout)],
            ["Net cash flow (in − out)", *[usd(a["in"] - a["out"]) for a in A], usd(tin - tout)],
            ["Transfers between TEA accounts", *[usd(a["transfers"]) for a in A], usd(sum(a["transfers"] for a in A))]]
    s.append(table(["", "...1403 Operating", "Petty Cash", "Combined"], rows, [0.4, 0.2, 0.2, 0.2],
                   ["Closing balance", *[usd(a["closing"]) for a in A], usd(sum(a["closing"] for a in A))], (1, 2, 3)))
    # 2. balances + history
    s += [Paragraph("2. Bank Account Balances", H1)]
    s.append(table(["Account", "Opening", "Money in", "Money out", "Closing", "Balance today"],
                   [[a["name"], usd(a["opening"]), usd(a["in"]), usd(-a["out"]), usd(a["closing"]), usd(a["current"])] for a in A], [0.32, 0.136, 0.136, 0.136, 0.136, 0.136],
                   ["Total", usd(sum(a["opening"] for a in A)), usd(tin), usd(-tout), usd(sum(a["closing"] for a in A)), usd(sum(a["current"] for a in A))], (1, 2, 3, 4, 5)))
    s.append(Paragraph("3. Transaction History", H1))
    for a in A:
        body = [[_d(x["date"]), Paragraph((x.get("memo") or "")[:140], C), LABEL.get(x["kind"], x["kind"].replace("_", " ").title()),
                 usd(x["amount"]) if x["amount"] > 0 else "", usd(-x["amount"]) if x["amount"] < 0 else "", usd(x.get("balance_after") or 0)] for x in a["rows"]]
        s += [Paragraph(a["name"], H2), table(["Date", "Description", "Type", "In", "Out", "Balance"], body or [["—", "No activity in this period", "", "", "", ""]],
                                              [0.1, 0.38, 0.2, 0.1, 0.1, 0.12],
                                              ["", f"{len(a['rows'])} transactions", "Totals", usd(sum(x['amount'] for x in a['rows'] if x['amount'] > 0)),
                                               usd(-sum(x['amount'] for x in a['rows'] if x['amount'] < 0)), usd(a["closing"])], (3, 4, 5))]
    # 4. payroll + vendor
    s.append(Paragraph("4. Payroll &amp; Vendor Payments", H1))
    for title, xs in (("Payroll activity (resident paychecks, cash paid out, payday floats)", d["payroll"]), ("Vendor &amp; bill payments", d["vendor"])):
        by_type = defaultdict(lambda: [0, 0.0])
        for x in xs:
            by_type[LABEL.get(x["kind"], x["kind"])][0] += 1
            by_type[LABEL.get(x["kind"], x["kind"])][1] += x["amount"]
        body = [[k, str(n), usd(v)] for k, (n, v) in sorted(by_type.items())]
        s += [Paragraph(title, H2), table(["Type", "Count", "Net amount"], body or [["No activity in this period", "0", usd(0)]], [0.6, 0.15, 0.25],
                                          ["Total", str(len(xs)), usd(sum(x["amount"] for x in xs))], (1, 2))]
        if xs and title.startswith("Vendor"):
            s.append(Spacer(1, 4))
            s.append(table(["Date", "Paid to / description", "Account", "Amount"],
                           [[_d(x["date"]), Paragraph((x.get("memo") or "")[:120], C), "...1403" if x["account_id"] == OPERATING else "Petty Cash", usd(-x["amount"])] for x in xs],
                           [0.12, 0.56, 0.14, 0.18], ["", "", "Total paid", usd(-sum(x["amount"] for x in xs))], (3,)))
    # 5. income by source
    s += [Paragraph("5. Income by Source", H1), Paragraph("Money received during the period, by where it came from (reversals netted). Opening balances and internal transfers are excluded.", P), Spacer(1, 4)]
    tot = sum(v for _, v in d["sources"])
    s.append(table(["Source", "Amount", "Share"], [[k, usd(v), f"{(v / tot * 100) if tot else 0:.1f}%"] for k, v in d["sources"]] or [["No income recorded in this period", usd(0), "—"]],
                   [0.6, 0.22, 0.18], ["Total income", usd(tot), "100%" if tot else "—"], (1, 2)))
    # 6. liabilities
    s += [Paragraph("6. Liabilities", H1), Paragraph("Balances as of the date this report was prepared.", P)]
    debts = d["debts"]
    s += [Paragraph("6a. Business credit lines &amp; loans", H2),
          table(["Lender", "Account", "Schedule", "Monthly payment", "Balance", "As of"],
                [[x.get("lender") or "", x.get("account_ref") or "", Paragraph(x.get("exhibit_label") or "", C), usd(x.get("amount") or 0), usd(x.get("current_balance") or 0), _d(x.get("balance_as_of") or "")] for x in debts]
                or [["No active debts on file", "", "", "", usd(0), ""]], [0.22, 0.12, 0.24, 0.14, 0.15, 0.13],
                ["Total", "", "", usd(sum(x.get("amount") or 0 for x in debts)), usd(sum(x.get("current_balance") or 0 for x in debts)), ""], (3, 4))]
    sv = d["savings"]
    s += [Paragraph("6b. Resident savings held (owed to residents)", H2),
          table(["Held for", "Account", "Amount"], [["Resident savings deposits held on residents' behalf", "TEA-First Reliance ...1403", usd(sv["total"])]], [0.55, 0.25, 0.2],
                ["Total held", "", usd(sv["total"])], (2,)),
          Paragraph(f"Usable ...1403 balance after savings held: <b>{usd(A[0]['current'] - sv['total'])}</b>", P)]
    loc = d["loc"]
    s += [KeepTogether([Paragraph("6c. Residents' Line of Credit (amounts residents owe TEA)", H2),
                        Paragraph("Shown for completeness: this is money owed <i>to</i> TEA by current residents for program fees advanced on credit — a receivable, not a debt TEA owes.", P), Spacer(1, 4)]),
          table(["Resident", "Line of Credit balance"], [[n, usd(v)] for n, v in loc] or [["No open resident balances", usd(0)]], [0.7, 0.3],
                ["Total owed to TEA", usd(sum(v for _, v in loc))], (1,))]
    buf = io.BytesIO()
    SimpleDocTemplate(buf, pagesize=letter, leftMargin=0.75 * inch, rightMargin=0.75 * inch, topMargin=0.75 * inch, bottomMargin=0.75 * inch,
                      title=f"Bank Report {start} to {end}", author=ORG).build(s, canvasmaker=Numbered)
    return buf.getvalue()


def build(db, get_user) -> APIRouter:
    r = APIRouter(prefix="/fin/bank-report", tags=["bank-report"])

    @r.get("/pdf")
    async def pdf(date_from: str = Query(..., pattern=r"^\d{4}-\d{2}-\d{2}$"), date_to: str = Query(..., pattern=r"^\d{4}-\d{2}-\d{2}$"), user=Depends(get_user)):
        if user.get("role") != "super_admin":
            raise HTTPException(status_code=403, detail="Only a super admin can generate the Bank Report")
        if date_from > date_to:
            raise HTTPException(status_code=422, detail="The start date must be before the end date")
        body = build_pdf(await gather(db, date_from, date_to), date_from, date_to, user.get("name") or user.get("email") or "TEA")
        return StreamingResponse(io.BytesIO(body), media_type="application/pdf",
                                 headers={"Content-Disposition": f'attachment; filename="TEA_Bank_Report_{date_from}_to_{date_to}.pdf"'})

    return r
