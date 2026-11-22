"""Resident Labor Invoice: TEA bills a labor vendor for residents' reg/OT hours at the vendor's saved bill rate, with the old-platform PDF."""
import asyncio
import hashlib
import io
import json
from datetime import date, datetime, timedelta, timezone
from typing import List, Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from reportlab.lib.colors import HexColor
from reportlab.lib.pagesizes import letter
from reportlab.lib.utils import simpleSplit
from reportlab.pdfgen import canvas

from documents import APP_NAME, put_object

from .common import C, ENGINE, RESIDENTS, actor, get_or_404, new_id, now, pay_friday

OT_X = 1.5
BILLED_BY_DEFAULT = ["Learning Institute for Empowerment LLC", "South Carolina LLC", "Exchange Alliance Program", "7433 Springside Drive",
             "Myrtle Beach, SC 29588", "Tax ID: EIN #92-1652917", "Email: will.smith@hoh2life.com", "Phone: (843) 424-2655",
             "William Oscar Smith, Managing Member / Senior Member"]
REMIT_DEFAULT = [("REMIT CHECKS TO", "Learning Institute for Empowerment LLC\n7433 Springside Drive Myrtle Beach, SC 29588"),
         ("ENTITY TYPE", "South Carolina LLC"), ("FEDERAL TAX ID (EIN)", "EIN #92-1652917"),
         ("FINANCIAL OPS EMAIL", "will.smith@hoh2life.com"), ("BILLING PHONE", "(843) 424-2655"),
         ("ACH / WIRE", "Provided upon written request will.smith@hoh2life.com"),
         ("MANAGING MEMBER", "William Oscar Smith, Managing Member / Senior Member")]
NAVY, CREAM, INK, DIM = HexColor("#0f1e3d"), HexColor("#f6efd9"), HexColor("#111111"), HexColor("#555555")


class HoursIn(BaseModel):
    resident_id: str
    two_weeks: bool = False  # staff ticked "Covers 2 weeks": the line is split in half across this and the previous pay week
    reg_hours: float = Field(ge=0, le=168)
    ot_hours: float = Field(default=0, ge=0, le=168)
    pay_rate: float = Field(default=0, ge=0, le=500)
    bill_rate: float = Field(ge=0, le=500)
    exact_pay: Optional[float] = Field(default=None, ge=0, le=100000)  # typed resident pay: replaces hours × pay rate


class LaborInvoiceIn(BaseModel):
    vendor_id: str
    period_start: str
    period_end: str
    invoice_date: str
    lines: List[HoursIn]


def _name(r: dict) -> str:
    return f"{r.get('preferred_name') or r.get('first_name', '')} {r.get('last_name', '')}".strip()


def _hrs(h: float) -> str:
    return f"{h:.2f}" if h else "—"


def _remit_rows(m: dict) -> tuple[list, list]:
    """BILLED BY + REMITTANCE blocks from the super-admin remit-to settings."""
    addr = ", ".join(v for v in (m.get("address"), m.get("city_state_zip")) if v)
    billed = [v for v in (m.get("legal_name"), m.get("entity_type"), "Exchange Alliance Program", m.get("address"), m.get("city_state_zip"),
                          f"Tax ID: EIN #{m['ein']}" if m.get("ein") else "", f"Email: {m['email']}" if m.get("email") else "",
                          f"Phone: {m['phone']}" if m.get("phone") else "", m.get("managing_member")) if v]
    remit = [(k, v) for k, v in (("REMIT PAYMENT TO", "\n".join(x for x in (m.get("legal_name"), addr) if x)), ("ENTITY TYPE", m.get("entity_type")),
                                 ("FEDERAL TAX ID (EIN)", f"EIN #{m['ein']}" if m.get("ein") else ""), ("FINANCIAL OPS EMAIL", m.get("email")),
                                 ("BILLING PHONE", m.get("phone")), ("PAYMENT INSTRUCTIONS", "\n".join(simpleSplit(m.get("instructions") or "", "Helvetica", 9.5, 370))),
                                 ("MANAGING MEMBER", m.get("managing_member"))) if v]
    return billed, remit


def _pdf(inv: dict, vendor: dict, lines: List[dict], seal: str, generated: str, remit_cfg: dict | None = None) -> bytes:
    BILLED_BY, REMIT = _remit_rows(remit_cfg) if remit_cfg else (BILLED_BY_DEFAULT, REMIT_DEFAULT)  # noqa: N806
    buf = io.BytesIO()
    c = canvas.Canvas(buf, pagesize=letter)
    W, H = letter
    num = inv["invoice_number"]

    def chrome():
        c.setFillColor(NAVY)
        c.rect(0, H - 54, W, 54, fill=1, stroke=0)
        c.setFillColor(HexColor("#ffffff"))
        c.setFont("Helvetica", 8)
        c.drawString(40, H - 32, "THE EXCHANGE ALLIANCE")
        c.setFont("Helvetica-Bold", 10)
        c.drawCentredString(W / 2, H - 32, f"RESIDENT LABOR INVOICE  #{num}")
        c.setFont("Helvetica", 8)
        c.drawRightString(W - 40, H - 32, f"Cycle {inv['cycle']}")
        c.setFillColor(DIM)
        c.setFont("Helvetica", 7)
        c.drawString(40, 28, f"Generated {generated} · Tamper-Seal {seal}")
        c.drawRightString(W - 40, 28, "Confidential · Foundation Internal")

    def block(x, y, title, rows):
        c.setFillColor(INK)
        c.setFont("Helvetica-Bold", 8)
        c.drawString(x, y, title)
        c.setFont("Helvetica", 9)
        for i, t in enumerate(rows):
            c.drawString(x, y - 14 - i * 12, t)

    chrome()
    c.setFillColor(INK)
    c.setFont("Helvetica-Bold", 24)
    c.drawString(40, H - 96, "Resident Labor Invoice")
    c.setFont("Helvetica", 10)
    c.drawString(40, H - 114, f"Invoice #{num}")
    c.drawString(40, H - 128, f"Pay Period: {inv['period_start']} → {inv['period_end']}")
    addr = [a.strip() for a in (vendor.get("address") or "").split(",", 1) if a.strip()]
    to = [vendor["name"], *([vendor["email"]] if vendor.get("email") else []), "Attn: Accounts Payable Dept.", *addr,
          *([f"Tax ID: {vendor['tax_id']}"] if vendor.get("tax_id") else [])]
    block(40, H - 160, "BILLED BY", BILLED_BY)
    block(330, H - 160, "BILLED TO", to)
    y = H - 160 - 14 - len(BILLED_BY) * 12 - 24
    c.setFont("Helvetica-Bold", 9)
    c.drawString(40, y, "RESIDENT LABOR BREAKDOWN · billed at agency rate")
    cols = [(40, "#", "l"), (64, "Resident", "l"), (330, "Reg Hrs", "r"), (390, "OT Hrs", "r"), (470, "Bill Rate", "r"), (W - 40, "Line Bill", "r")]
    y -= 20
    c.setFont("Helvetica-Bold", 8)
    for x, t, a in cols:
        (c.drawRightString if a == "r" else c.drawString)(x, y, t)
    c.setStrokeColor(HexColor("#cccccc"))
    c.line(40, y - 5, W - 40, y - 5)
    c.setFont("Helvetica", 9)
    for i, ln in enumerate(lines, 1):
        y -= 18
        if y < 90:
            c.showPage(); chrome(); y = H - 90; c.setFont("Helvetica", 9); c.setFillColor(INK)
        vals = [str(i), ln["resident_name"], _hrs(ln["reg_hours"]), _hrs(ln["ot_hours"]), "Exact" if ln.get("exact_pay") else f"${ln['bill_rate']:,.2f}", f"${ln['line_bill']:,.2f}"]
        for (x, _, a), v in zip(cols, vals):
            (c.drawRightString if a == "r" else c.drawString)(x, y, v)
    y -= 26
    c.setFillColor(CREAM)
    c.rect(40, y - 6, W - 80, 22, fill=1, stroke=0)
    c.setFillColor(INK)
    c.setFont("Helvetica-Bold", 11)
    c.drawString(48, y + 1, "TOTAL")
    c.drawRightString(W - 48, y + 1, f"${inv['total_amount']:,.2f}")
    c.showPage()

    chrome()
    c.setFillColor(CREAM)
    c.rect(40, H - 130, W - 80, 52, fill=1, stroke=0)
    c.setFillColor(NAVY)
    c.setFont("Helvetica-Bold", 22)
    c.drawString(56, H - 112, f"AMOUNT DUE · ${inv['total_amount']:,.2f}")
    c.setFillColor(INK)
    c.setFont("Helvetica-Bold", 11)
    c.drawString(40, H - 166, "PAYMENT TERMS · NET 15")
    c.setFont("Helvetica", 9.5)
    t = c.beginText(40, H - 184)
    t.setLeading(13)
    for s in (f"All payments are required to be paid within 15 days of the invoice date ({inv['invoice_date']}). Balances",
              "outstanding beyond the 15-day window are considered past due and may accrue collection follow-up."):
        t.textLine(s)
    c.drawText(t)
    c.setFont("Helvetica-Bold", 11)
    c.drawString(40, H - 236, "REMITTANCE & TAX DETAILS")
    y = H - 258
    for label, val in REMIT:
        c.setFont("Helvetica-Bold", 8)
        c.drawString(40, y, label)
        c.setFont("Helvetica", 9.5)
        for j, part in enumerate(val.split("\n")):
            c.drawString(200, y - j * 12, part)
        y -= 12 * max(1, len(val.split("\n"))) + 10
    c.showPage()
    c.save()
    return buf.getvalue()


def build(db, get_user) -> APIRouter:
    r = APIRouter(prefix="/fin/labor-invoices", tags=["finance-engine"])

    async def _last_rate(vendor_id: str):
        inv = await db[C["invoices"]].find_one({"vendor_id": vendor_id, "status": {"$ne": "voided"}}, {"_id": 0, "id": 1}, sort=[("invoice_date", -1)])
        ln = inv and await db[C["invoice_lines"]].find_one({"invoice_id": inv["id"], "bill_rate": {"$gt": 0}}, {"_id": 0, "bill_rate": 1})
        return (ln or {}).get("bill_rate")

    @r.get("/prefill")
    async def prefill(vendor_id: str, user=Depends(get_user)):  # noqa: ARG001
        v = await get_or_404(db, "vendors", vendor_id, "Vendor")
        return {"vendor": v, "bill_rate": v.get("bill_rate") or await _last_rate(vendor_id), "pay_rate": v.get("pay_rate")}

    @r.post("", status_code=201)
    async def create(body: LaborInvoiceIn, user=Depends(get_user)):
        v = await get_or_404(db, "vendors", body.vendor_id, "Vendor")
        try:
            ps, pe, idt = (date.fromisoformat(x) for x in (body.period_start, body.period_end, body.invoice_date))
        except ValueError:
            raise HTTPException(status_code=422, detail="Enter real dates for the pay period and invoice date")
        if ps > pe:
            raise HTTPException(status_code=422, detail="Pay period start must be on or before the end")
        rows = [x for x in body.lines if x.reg_hours + x.ot_hours > 0 or x.exact_pay is not None]
        if not rows:
            raise HTTPException(status_code=422, detail="Enter hours or an exact pay amount for at least one resident")
        if any(x.exact_pay is None and x.pay_rate <= 0 for x in rows):
            raise HTTPException(status_code=422, detail="Enter a pay rate, or an exact pay amount, for every resident")
        if any(x.exact_pay is None and x.bill_rate <= 0 for x in rows):
            raise HTTPException(status_code=422, detail="Enter a bill rate for every resident paid by the hour")
        if any(x.exact_pay is not None and x.exact_pay <= 0 for x in rows):
            raise HTTPException(status_code=422, detail="An exact pay amount must be more than $0.00")
        rids = [x.resident_id for x in rows]
        if len(set(rids)) != len(rids):
            raise HTTPException(status_code=422, detail="Each resident can only appear once")
        res = {x["id"]: x async for x in db[RESIDENTS].find({"id": {"$in": rids}}, {"_id": 0, "id": 1, "first_name": 1, "last_name": 1, "preferred_name": 1, "fin_employer_id": 1})}
        if len(res) != len(rids):
            raise HTTPException(status_code=422, detail="One or more residents were not found")
        wk = pay_friday(body.period_end, False)  # 2 invoices in one week only from 2 different employers (2nd job)
        same = [i["id"] async for i in db[C["invoices"]].find({"vendor_id": v["id"], "pay_date": wk, "kind": "resident_labor", "status": {"$ne": "voided"}, "voided": {"$ne": True}, "archived": {"$ne": True}}, {"_id": 0, "id": 1})]
        if same:
            dup = await db[C["invoice_lines"]].find_one({"invoice_id": {"$in": same}, "resident_id": {"$in": rids}}, {"_id": 0, "resident_id": 1})
            if dup:
                raise HTTPException(status_code=409, detail=f"{_name(res[dup['resident_id']])} already has a {v['name']} invoice for the week paid {wk}. A second invoice that week must be from a different employer (2nd job).")
        ts, iid = now(), new_id()
        num = new_id().replace("-", "")[:8].upper()
        lines = []
        for x in rows:
            nm = _name(res[x.resident_id])
            rate, pay_rate = round(x.bill_rate, 2), round(x.pay_rate, 2)
            if x.exact_pay is not None:  # exact amount: the whole amount is the resident's, nothing to the agency
                bill = pay = round(x.exact_pay, 2)
                rate = pay_rate = 0.0
                x.reg_hours = x.ot_hours = 0
            else:
                bill = round(x.reg_hours * rate + x.ot_hours * rate * OT_X, 2)
                pay = round(x.reg_hours * pay_rate + x.ot_hours * pay_rate * OT_X, 2)
            desc = f"{nm} · {x.reg_hours:g} hrs" + (f" (+{x.ot_hours:g} OT)" if x.ot_hours else "") if x.exact_pay is None else f"{nm} · exact amount"
            lines.append({"id": new_id(), "invoice_id": iid, "resident_id": x.resident_id, "resident_name": nm, "description": desc,
                          "quantity": 1, "unit_amount": bill, "line_total": bill, "bucket": "payroll", "bill_rate": rate,
                          "reg_hours": x.reg_hours, "ot_hours": x.ot_hours, "line_bill": bill,
                          "pay_rate": pay_rate, "line_pay": pay, "exact_pay": x.exact_pay is not None, "agency_overhead": round(bill - pay, 2), "engine_recommendation": ENGINE, "created_at": ts,
                          "second_job": bool(res[x.resident_id].get("fin_employer_id")) and res[x.resident_id]["fin_employer_id"] != v["id"]})
        total = round(sum(ln["line_bill"] for ln in lines), 2)
        total_pay = round(sum(ln["line_pay"] for ln in lines), 2)
        inv = {"id": iid, "vendor_id": v["id"], "flow": "receivable", "kind": "resident_labor", "cycle": idt.strftime("%B %Y"),
               "resident_ids": rids, "invoice_number": num, "invoice_date": body.invoice_date, "period_start": body.period_start,
               "period_end": body.period_end, "due_date": (idt + timedelta(days=15)).isoformat(), "pay_date": pay_friday(body.period_end, False), "board_week": pay_friday(body.period_end, False),
               "self_reported": False, "status": "approved", "voided": False, "total_amount": total, "total_pay": total_pay, "agency_margin": round(total - total_pay, 2), "paid_amount": 0.0, "payments": [],
               "memo": "", "submitted_by": actor(user), "submitted_at": ts, "approved_by": actor(user), "approved_at": ts,
               "paid_by": None, "paid_at": None, "void_reason": None, "voided_by": None, "voided_at": None,
               "created_by": actor(user), "engine_recommendation": ENGINE, "created_at": ts, "updated_at": ts}
        seal = hashlib.sha256(json.dumps({"n": num, "v": v["id"], "t": total, "l": [(ln["resident_id"], ln["line_bill"]) for ln in lines]},
                                         sort_keys=True).encode()).hexdigest()
        generated = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
        from platform_settings import get_remit  # noqa: PLC0415
        pdf = _pdf(inv, v, lines, seal[:16], generated, await get_remit(db))
        slug = "-".join(v["name"].lower().split())
        path = f"{APP_NAME}/fin/invoices/{iid}/{new_id()}.pdf"
        await asyncio.to_thread(put_object, path, pdf, "application/pdf")
        inv.update({"tamper_seal": seal, "document_url": f"/api/fin/invoices/{iid}/document", "document_path": path,
                    "document_name": f"{slug}-{body.invoice_date}-{num.lower()}.pdf", "document_content_type": "application/pdf"})
        await db[C["invoices"]].insert_one(dict(inv))
        await db[C["invoice_lines"]].insert_many([dict(ln) for ln in lines])
        keep = {k: lines[0][k] for k in ("bill_rate", "pay_rate") if not v.get(k) and lines[0][k]}
        if keep:
            await db[C["vendors"]].update_one({"id": v["id"]}, {"$set": {**keep, "updated_at": ts}})
        inv.pop("document_path")
        from .expected_paychecks import create_for_invoice  # noqa: PLC0415
        exp = await create_for_invoice(db, inv, lines)
        from .life_llc import sync as life_sync  # noqa: PLC0415
        await life_sync(db, user, iid)
        from .invoice_truth import run as invoice_truth  # noqa: PLC0415
        await invoice_truth(db, user)
        from .invoice_pc_sync import sync as pc_sync  # noqa: PLC0415  every paycheck comes from an invoice: log it right away
        for rid in set(rids):
            await pc_sync(db, rid)
        two = {h.resident_id for h in body.lines if h.two_weeks}
        if two:
            from .two_weeks import split_line  # noqa: PLC0415
            for x in [x for x in lines if x.get("resident_id") in two]:
                await split_line(db, x["id"], user)
            lines = await db[C["invoice_lines"]].find({"invoice_id": iid}, {"_id": 0}).to_list(500)
        return {**inv, "balance_due": total, "lines": lines, "expected_paychecks": exp}

    return r
