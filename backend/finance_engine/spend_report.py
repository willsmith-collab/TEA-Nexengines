"""Spending Report: itemized money in / out across the bank (...1403), Petty Cash and the Ministry Card, with budgets and AI notes."""
import asyncio
import io
import json
import os
import re
import uuid
from collections import defaultdict
from datetime import date, datetime, timedelta, timezone

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field
from reportlab.lib import colors
from reportlab.lib.pagesizes import letter
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import inch
from reportlab.platypus import PageBreak, Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

from .bank_report import LIGHT, LINE, ORG, Numbered, _d, r2, usd
from .cash_ledger import OPERATING, PETTY, REG
from .invoice_pdf import GOLD, INK, MUTED

BUDGETS = "fin_spend_budgets"
_BUDGETS_NONE: dict = {}
DAY = r"^\d{4}-\d{2}-\d{2}$"
MODEL = ("anthropic", "claude-sonnet-5-5")
SRC = {OPERATING: "Bank ...1403", PETTY: "Petty Cash"}
CARD = "Ministry Card ...4933"
SKIP = ("opening_balance", "opening_deposit", "imprest_open")
TRANSFER = ("petty_replenish", "ministry_card_payment")
KIND_CAT = {"check_deposit": "Resident paychecks deposited", "employer_payment": "Employer invoice payments", "invoice_cash_payment": "Invoice paid in cash", "digital_payment": "Resident Zelle / Cash App", "cash_receipt": "Resident cash received",
            "loc_repayment": "Line of Credit repayments", "cash_back": "Cash paid to residents", "payroll_float": "Payday floats (pay fronted)",
            "landlord_escrow": "Landlord rent (escrow)", "manual_deposit": "Deposits", "fin_admin_pay": "Financial Admin pay", "fin_admin_pay_reversal": "Financial Admin pay"}
BILL_CAT = {"operating_overhead": "Operating overhead", "debt_service": "Debt service"}
TEST = re.compile(r"(^|[\s·_])TEST([\s_]|$)", re.I)


def _label(s: str) -> str:
    t = (s or "Other").replace("_", " ").strip().capitalize()
    return re.sub(r"\b(Cogs|Pmc|Tea|Loc)\b", lambda m: m.group(1).upper(), re.sub(r"\b(cogs|pmc|tea|loc)\b", lambda m: m.group(1).upper(), t))


async def gather(db, start: str, end: str) -> list:
    users = {u["email"]: u.get("name") or u["email"] async for u in db.users.find({}, {"_id": 0, "email": 1, "name": 1}) if u.get("email")}
    res = {x["id"]: f"{x.get('first_name', '')} {x.get('last_name', '')}".strip() async for x in db.re_residents.find({}, {"_id": 0, "id": 1, "first_name": 1, "last_name": 1})}
    bills = {b["id"]: b async for b in db.bills.find({}, {"_id": 0, "id": 1, "vendor_name": 1, "category": 1})}
    out = []
    rows = await db[REG].find({"account_id": {"$in": list(SRC)}, "archived": {"$ne": True}, "date": {"$gte": start, "$lte": end}, "kind": {"$nin": list(SKIP)}},
                              {"_id": 0}).sort([("date", 1), ("at", 1)]).to_list(20000)
    btx = {t["id"]: t async for t in db.fin_bank_transactions.find({"id": {"$in": [x.get("transaction_id") for x in rows if x.get("transaction_id")]}}, {"_id": 0})}
    for x in rows:
        if TEST.search(str(x.get("memo") or "")) or TEST.search(res.get(x.get("resident_id"), "")):
            continue
        base, memo = x["kind"].replace("_reversal", ""), x.get("memo") or ""
        payee, cat = "", KIND_CAT.get(base)
        if base == "bill_payment":
            b = bills.get(x.get("bill_id") or x.get("ref")) or {}
            payee, cat = b.get("vendor_name") or "", BILL_CAT.get(b.get("category") or x.get("category"), _label(b.get("category") or x.get("category")))
        elif base == "manual_tx":
            t = btx.get(x.get("transaction_id")) or {}
            payee, cat = t.get("name") or memo.split(" · ")[0], _label(t.get("category") or "Other recorded")
        flow = "transfer" if base in TRANSFER or "ministry card payment" in memo.lower() else ("in" if x["amount"] > 0 else "out")
        if base in ("cash_back", "payroll_float"):
            payee = payee or res.get(x.get("resident_id"), "")
        who = ", ".join(filter(None, [res.get(r) for r in (x.get("resident_ids") or ([x["resident_id"]] if x.get("resident_id") else []))]))
        out.append({"date": x["date"], "source": SRC[x["account_id"]], "flow": flow, "category": cat or _label(base), "payee": payee or memo.split(" · ")[0][:60],
                    "who": who, "by": users.get(x.get("by"), x.get("by") or ""), "memo": memo, "amount": r2(x["amount"]), "reversal": x["kind"].endswith("_reversal")})
    async for c in db.fin_ministry_card_tx.find({"date": {"$gte": start, "$lte": end}, "voided": {"$ne": True}}, {"_id": 0}):
        if TEST.search(c.get("merchant") or "") or TEST.search((c.get("person") or {}).get("name", "")):
            continue
        if c["kind"] == "charge":
            out.append({"date": c["date"], "source": CARD, "flow": "out", "category": c.get("category") or "Other", "payee": c.get("merchant") or "",
                        "who": (c.get("person") or {}).get("name", ""), "by": (c.get("by") or {}).get("name", ""), "memo": c.get("note") or "",
                        "amount": -r2(c["amount"]), "reversal": False, "on_loc": bool(c.get("charge_resident"))})
    return sorted(out, key=lambda r: (r["date"], r["source"]))


def _sum(items, key):
    g = defaultdict(lambda: [0, 0.0])
    for x in items:
        g[x[key] or "—"][0] += 1
        g[x[key] or "—"][1] += x["amount"]
    return sorted(([k, n, r2(v)] for k, (n, v) in g.items()), key=lambda r: r[2])


def summarize(items: list, start: str, end: str, budgets: dict) -> dict:
    days = (date.fromisoformat(end) - date.fromisoformat(start)).days + 1
    ins, outs, xfer = ([x for x in items if x["flow"] == f] for f in ("in", "out", "transfer"))
    cats = _sum(outs, "category")
    scale = days / 30.4375
    bud = []
    for k, n, v in cats:
        b = budgets.get(k)
        bud.append({"category": k, "count": n, "spent": -v, "budget": r2(b * scale) if b else None, "over": r2(-v - b * scale) if b else None})
    for k, b in budgets.items():
        if k not in {c[0] for c in cats} and b:
            bud.append({"category": k, "count": 0, "spent": 0.0, "budget": r2(b * scale), "over": -r2(b * scale)})
    return {"start": start, "end": end, "days": days, "money_in": r2(sum(x["amount"] for x in ins)), "money_out": r2(-sum(x["amount"] for x in outs)),
            "net": r2(sum(x["amount"] for x in ins + outs)), "transfers": r2(sum(abs(x["amount"]) for x in xfer if x["amount"] < 0)),
            "by_source": {s: {"in": r2(sum(x["amount"] for x in ins if x["source"] == s)), "out": r2(-sum(x["amount"] for x in outs if x["source"] == s))} for s in [*SRC.values(), CARD]},
            "income": [[k, n, v] for k, n, v in reversed(_sum(ins, "category"))], "categories": sorted(bud, key=lambda r: -r["spent"]),
            "payees": [[k, n, -v] for k, n, v in _sum(outs, "payee")][:25], "people": [[k, n, -v] for k, n, v in _sum([x for x in outs if x["who"]], "who")][:25],
            "entered_by": [[k, n, -v] for k, n, v in _sum(outs, "by")]}


async def analysis(s: dict) -> str:
    from emergentintegrations.llm.chat import LlmChat, UserMessage  # noqa: PLC0415
    sysm = ("You are the CFO advisor for a faith-based transitional housing nonprofit (TEA). Read the spending summary JSON and write a plain-English analysis "
            "for leadership: 1) a 2-sentence overview of money in vs out; 2) the biggest costs and what drives them; 3) specific places to cut back with estimated "
            "monthly savings; 4) gaps: categories over budget, income shortfalls, or spending with no budget set; 5) three concrete next steps. "
            "Use short bullet points, real numbers from the data, no markdown headings or bold, max 300 words. Never invent numbers.")
    chat = LlmChat(api_key=os.environ["EMERGENT_LLM_KEY"], session_id=f"spend-{uuid.uuid4().hex}", system_message=sysm).with_model(*MODEL)
    data = {k: s[k] for k in ("start", "end", "days", "money_in", "money_out", "net", "by_source", "income", "categories", "payees", "people")}
    return (await asyncio.wait_for(chat.send_message(UserMessage(text=json.dumps(data))), timeout=90)).strip()


def build_pdf(items: list, s: dict, notes: str, by: str) -> bytes:
    ss = getSampleStyleSheet()
    H1 = ParagraphStyle("h1", parent=ss["Heading1"], fontName="Helvetica-Bold", fontSize=14, textColor=INK, spaceAfter=4, spaceBefore=8)
    P = ParagraphStyle("p", parent=ss["BodyText"], fontSize=8.5, textColor=MUTED, leading=11)
    C = ParagraphStyle("c", parent=P, fontSize=7.3, leading=9, textColor=INK)
    N = ParagraphStyle("n", parent=P, fontSize=9, leading=12.5, textColor=INK)
    W = letter[0] - 1.2 * inch

    def table(head, body, widths, money=(), total=None):
        t = Table([head, *body] + ([total] if total else []), colWidths=[w * W for w in widths], repeatRows=1)
        st = [("FONT", (0, 0), (-1, 0), "Helvetica-Bold", 7.5), ("FONT", (0, 1), (-1, -1), "Helvetica", 7.5), ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
              ("BACKGROUND", (0, 0), (-1, 0), INK), ("LINEBELOW", (0, 0), (-1, -1), 0.25, LINE), ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
              ("TOPPADDING", (0, 0), (-1, -1), 2.5), ("BOTTOMPADDING", (0, 0), (-1, -1), 2.5), ("ROWBACKGROUNDS", (0, 1), (-1, -2 if total else -1), [colors.white, LIGHT])]
        st += [("ALIGN", (c, 0), (c, -1), "RIGHT") for c in money]
        if total:
            st += [("FONT", (0, -1), (-1, -1), "Helvetica-Bold", 7.8), ("LINEABOVE", (0, -1), (-1, -1), 1, GOLD), ("BACKGROUND", (0, -1), (-1, -1), colors.HexColor("#FEF9E7"))]
        t.setStyle(TableStyle(st))
        return t

    def esc(v):
        return str(v).replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")

    out = [Paragraph(f"{ORG} · Spending Report", ParagraphStyle("t", parent=H1, fontSize=17)),
           Paragraph(f"<b>{_d(s['start'])} – {_d(s['end'])}</b> · {s['days']} days · Bank ...1403, Petty Cash and Ministry Card ...4933 · prepared "
                     f"{datetime.now(timezone.utc).strftime('%m/%d/%Y')} by {esc(by)}", P), Spacer(1, 6),
           Paragraph("1. Summary", H1),
           table(["", "Money in", "Money out", "Net"], [[k, usd(v["in"]), usd(-v["out"]), usd(v["in"] - v["out"])] for k, v in s["by_source"].items()],
                 [0.4, 0.2, 0.2, 0.2], (1, 2, 3), ["All accounts", usd(s["money_in"]), usd(-s["money_out"]), usd(s["net"])]),
           Paragraph(f"Transfers between TEA's own accounts (drawer refills, Ministry Card payments) total {usd(s['transfers'])} and are not counted as spending.", P)]
    if notes:
        out += [Paragraph("2. Analysis · where to cut back and the gaps", H1)]
        for line in (x.strip() for x in notes.splitlines()):
            if line.startswith(("-", "•", "*")):
                out.append(Paragraph(f"• {esc(line.lstrip('-•* '))}", N))
            elif line:
                out.append(Paragraph(f"<b>{esc(line)}</b>", ParagraphStyle("nh", parent=N, spaceBefore=5)))
    else:
        out += [Paragraph("2. Analysis", H1), Paragraph("AI notes were not included in this run.", P)]
    cats = s["categories"]
    out += [Paragraph("3. Spending by category vs budget", H1),
            table(["Category", "Items", "Spent", "Budget (period)", "Over / under"],
                  [[esc(c["category"]), str(c["count"]), usd(c["spent"]), usd(c["budget"]) if c["budget"] is not None else "No budget",
                    (("OVER " if c["over"] > 0 else "under ") + usd(abs(c["over"]))) if c["over"] is not None else "—"] for c in cats] or [["No spending", "0", usd(0), "", ""]],
                  [0.38, 0.08, 0.16, 0.18, 0.2], (1, 2, 3, 4), ["Total", str(sum(c["count"] for c in cats)), usd(s["money_out"]),
                                                                 usd(sum(c["budget"] or 0 for c in cats)), ""]),
            Paragraph("Budgets are monthly amounts scaled to the length of this period.", P),
            Paragraph("4. Money in by source", H1),
            table(["Source", "Items", "Amount"], [[esc(k), str(n), usd(v)] for k, n, v in s["income"]] or [["No money in", "0", usd(0)]], [0.6, 0.12, 0.28], (1, 2),
                  ["Total", "", usd(s["money_in"])]),
            Paragraph("5. Top payees (who we paid)", H1),
            table(["Paid to", "Items", "Amount"], [[esc(k), str(n), usd(v)] for k, n, v in s["payees"]] or [["—", "0", usd(0)]], [0.6, 0.12, 0.28], (1, 2)),
            Paragraph("6. Spending by person (resident or staff it was for)", H1),
            table(["Person", "Items", "Amount"], [[esc(k), str(n), usd(v)] for k, n, v in s["people"]] or [["No person tagged", "0", usd(0)]], [0.6, 0.12, 0.28], (1, 2)),
            Paragraph("7. Entered by (staff who recorded the spending)", H1),
            table(["Staff", "Items", "Amount"], [[esc(k), str(n), usd(v)] for k, n, v in s["entered_by"]] or [["—", "0", usd(0)]], [0.6, 0.12, 0.28], (1, 2)),
            PageBreak(), Paragraph("8. Every item", H1)]
    body = [[_d(x["date"]), x["source"].split(" ...")[0], {"in": "In", "out": "Out", "transfer": "Transfer"}[x["flow"]], Paragraph(esc(x["category"]), C),
             Paragraph(esc(x["payee"]), C), Paragraph(esc(x["who"]), C), Paragraph(esc(x["by"]), C), Paragraph(esc(x["memo"][:110]), C), usd(x["amount"])] for x in items]
    out.append(table(["Date", "Account", "Type", "Category", "Paid to / from", "For", "By", "Details", "Amount"],
                     body or [["—", "", "", "", "No activity in this period", "", "", "", ""]], [0.075, 0.08, 0.06, 0.12, 0.13, 0.11, 0.1, 0.225, 0.1], (8,),
                     ["", "", "", "", f"{len(items)} items", "", "", "Net (in − out)", usd(s["net"])]))
    buf = io.BytesIO()
    SimpleDocTemplate(buf, pagesize=letter, leftMargin=0.6 * inch, rightMargin=0.6 * inch, topMargin=0.7 * inch, bottomMargin=0.75 * inch,
                      title=f"Spending Report {s['start']} to {s['end']}", author=ORG).build(out, canvasmaker=Numbered)
    return buf.getvalue()


class BudgetIn(BaseModel):
    budgets: dict[str, float] = Field(default_factory=dict, max_length=200)


def build(db, get_user) -> APIRouter:
    r = APIRouter(prefix="/fin/spend-report", tags=["spend-report"])

    async def _budgets() -> dict:
        return {b["category"]: b["monthly"] async for b in db[BUDGETS].find({"monthly": {"$gt": 0}}, {"_id": 0})}

    def _range(a: str, b: str) -> None:
        if a > b:
            raise HTTPException(status_code=422, detail="The start date must be before the end date")

    @r.get("/data")
    async def data(date_from: str = Query(..., pattern=DAY), date_to: str = Query(..., pattern=DAY), user=Depends(get_user)):  # noqa: ARG001
        _range(date_from, date_to)
        items = await gather(db, date_from, date_to)
        return {"summary": summarize(items, date_from, date_to, await _budgets()), "items": items}

    @r.get("/categories")
    async def categories(user=Depends(get_user)):  # noqa: ARG001
        from .ministry_card import CATS  # noqa: PLC0415
        seen = {x["category"] for x in await gather(db, (date.today() - timedelta(days=400)).isoformat(), "2999-12-31") if x["flow"] == "out"}
        b = await _budgets()
        return {"categories": sorted(seen | set(CATS) | set(b)), "budgets": b}

    @r.post("/budgets")
    async def save_budgets(body: BudgetIn, user=Depends(get_user)):
        ts = datetime.now(timezone.utc).isoformat()
        have = set(await _budgets())
        for k, v in list(body.budgets.items())[:200]:
            if not (v and v > 0) and k not in have:
                continue
            await db[BUDGETS].update_one({"category": k}, {"$set": {"category": k, "monthly": round(v, 2) if v and v > 0 else 0, "updated_at": ts, "updated_by": user.get("email")}}, upsert=True)
        return {"budgets": await _budgets()}

    @r.get("/pdf")
    async def pdf(date_from: str = Query(..., pattern=DAY), date_to: str = Query(..., pattern=DAY), ai: bool = True, user=Depends(get_user)):
        _range(date_from, date_to)
        items = await gather(db, date_from, date_to)
        s = summarize(items, date_from, date_to, await _budgets())
        notes = ""
        if ai and items:
            try:
                notes = await analysis(s)
            except Exception:  # noqa: BLE001
                notes = "AI notes could not be written right now · the numbers below are complete."
        body = build_pdf(items, s, notes, user.get("name") or user.get("email") or "TEA")
        return StreamingResponse(io.BytesIO(body), media_type="application/pdf",
                                 headers={"Content-Disposition": f'attachment; filename="TEA_Spending_Report_{date_from}_to_{date_to}.pdf"'})

    return r
