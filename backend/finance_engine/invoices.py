"""fin_invoices + fin_invoice_lines — landlord/labor invoices: draft → submitted → approved → paid (or voided)."""
import asyncio
from test_accounts import _INCLUDE, include_tests, test_ids
from datetime import date
from collections import defaultdict
from typing import List, Literal, Optional

from fastapi import APIRouter, Depends, File, HTTPException, Query, UploadFile
from fastapi.responses import Response
from pydantic import BaseModel, Field

from documents import APP_NAME, get_object, put_object

from .common import (C, ENGINE, RESIDENTS, actor, get_or_404, new_id, now, pay_friday, post_row,
                     require_super)

LINE_BUCKETS = ("overhead", "program_fee", "payroll", "escrow")
STATUSES = ("draft", "submitted", "approved", "paid", "voided")
REF = "fin_invoices"
MAX_BYTES = 25 * 1024 * 1024


class LineIn(BaseModel):
    description: str
    quantity: float = Field(gt=0)
    unit_amount: float = Field(ge=0)
    bucket: str


class AssignIn(BaseModel):
    resident_id: str
    pay_amount: Optional[float] = Field(default=None, gt=0)


class InvoiceIn(BaseModel):
    vendor_id: str
    resident_ids: List[str] = []
    invoice_number: str = ""
    invoice_date: str
    period_start: str
    period_end: str
    self_reported: bool = False
    ministry: bool = False  # Ministry Work: internal pay — Rent & PACT covered by ministry, only the net is real cash
    lines: List[LineIn] = []


class PayIn(BaseModel):
    paid_amount: Optional[float] = Field(default=None, gt=0)
    method: Literal["cash", "check", "ach", "other"] = "check"


class VoidIn(BaseModel):
    void_reason: str


class ReceiveIn(BaseModel):
    received_on: str
    method: str
    reference: str = ""
    note: str = ""


class ReverseIn(BaseModel):
    reason: str


RECEIVE_METHODS = ("cash", "check", "ach", "other", "wire")


def _view(inv: dict) -> dict:
    out = {k: v for k, v in inv.items() if k != "document_path"}
    out["balance_due"] = round(inv["total_amount"] - inv["paid_amount"], 2)
    return out


def _split_evenly(amount: float, n: int) -> List[float]:
    cents = round(amount * 100)
    base, extra = divmod(cents, n)
    return [(base + (1 if i < extra else 0)) / 100 for i in range(n)]


def build(db, get_user) -> APIRouter:
    r = APIRouter(prefix="/fin/invoices", tags=["finance-engine"])
    inv_c, line_c = C["invoices"], C["invoice_lines"]

    def _check_line(line: LineIn) -> None:
        if line.bucket not in LINE_BUCKETS:
            raise HTTPException(status_code=422, detail=f"bucket must be one of {list(LINE_BUCKETS)}")
        if not line.description.strip():
            raise HTTPException(status_code=422, detail="Line description is required")

    async def _insert_line(invoice_id: str, line: LineIn) -> dict:
        doc = {"id": new_id(), "invoice_id": invoice_id, "description": line.description.strip(),
               "quantity": line.quantity, "unit_amount": round(line.unit_amount, 2),
               "line_total": round(line.quantity * line.unit_amount, 2), "bucket": line.bucket,
               "engine_recommendation": ENGINE, "created_at": now()}
        await db[line_c].insert_one(dict(doc))
        return doc

    async def _lines(invoice_id: str) -> List[dict]:
        return await db[line_c].find({"invoice_id": invoice_id}, {"_id": 0}).sort("created_at", 1).to_list(1000)

    async def _retotal(invoice_id: str) -> None:
        tok = include_tests(True)  # the stored total always covers every line; test lines are only hidden on read
        try:
            total = round(sum(x["line_total"] for x in await _lines(invoice_id)), 2)
        finally:
            _INCLUDE.reset(tok)
        await db[inv_c].update_one({"id": invoice_id}, {"$set": {"total_amount": total, "updated_at": now()}})

    async def _move(inv: dict, frm: str, to: str, fields: dict) -> dict:
        res = await db[inv_c].update_one({"id": inv["id"], "status": frm},
                                         {"$set": {"status": to, **fields, "updated_at": now()}})
        if not res.modified_count:
            raise HTTPException(status_code=409, detail="Invoice changed — reload and try again")
        return await get_or_404(db, "invoices", inv["id"], "Invoice")

    async def _require(iid: str, status: str) -> dict:
        inv = await get_or_404(db, "invoices", iid, "Invoice")
        if inv.get("legacy_import"):
            raise HTTPException(status_code=409, detail="Imported from the old platform · read-only")
        if inv["status"] != status:
            raise HTTPException(status_code=409, detail=f"Invoice is {inv['status']}, expected {status}")
        return inv

    async def _with_vendor(invs: List[dict]) -> List[dict]:
        ids = list({i["vendor_id"] for i in invs})
        vendors = {v["id"]: v async for v in db[C["vendors"]].find({"id": {"$in": ids}}, {"_id": 0, "id": 1, "name": 1,
                                                                                        "type": 1})}
        hidden = {}
        if test_ids() and hasattr(db, "_raw"):  # test residents' lines are left out of every invoice total shown
            async for g in db._raw[line_c].aggregate([{"$match": {"invoice_id": {"$in": [i["id"] for i in invs]}, "resident_id": {"$in": list(test_ids())}}},
                                                      {"$group": {"_id": "$invoice_id", "amt": {"$sum": "$line_total"}, "n": {"$sum": 1}}}]):
                hidden[g["_id"]] = g
        invs = [{**i, "total_amount": round(i["total_amount"] - hidden[i["id"]]["amt"], 2), "test_lines_hidden": hidden[i["id"]]["n"]} if i["id"] in hidden else i for i in invs]
        return [{**_view(i), "vendor_name": vendors.get(i["vendor_id"], {}).get("name", "—"),
                 "vendor_type": vendors.get(i["vendor_id"], {}).get("type")} for i in invs]

    @r.post("", status_code=201)
    async def create_invoice(body: InvoiceIn, user=Depends(get_user)):
        await get_or_404(db, "vendors", body.vendor_id, "Vendor")
        if body.period_start > body.period_end:
            raise HTTPException(status_code=422, detail="Period start must be on or before the end")
        rids = list(dict.fromkeys(body.resident_ids))
        if rids and await db[RESIDENTS].count_documents({"id": {"$in": rids}}) != len(rids):
            raise HTTPException(status_code=422, detail="One or more linked residents were not found")
        for line in body.lines:
            _check_line(line)
        ts, iid = now(), new_id()
        doc = {"id": iid, "vendor_id": body.vendor_id, "resident_ids": rids,
               "invoice_number": body.invoice_number.strip() or f"INV-{ts[:10].replace('-', '')}-{iid[:4].upper()}",
               "invoice_date": body.invoice_date, "period_start": body.period_start, "period_end": body.period_end,
               "pay_date": pay_friday(body.period_end, body.self_reported), "board_week": pay_friday(body.period_end, body.self_reported), "self_reported": body.self_reported, "ministry": body.ministry,
               "status": "draft", "voided": False, "total_amount": 0.0, "paid_amount": 0.0, "payments": [],
               "document_url": None, "submitted_by": None, "submitted_at": None, "approved_by": None,
               "approved_at": None, "paid_by": None, "paid_at": None, "void_reason": None,
               "created_by": actor(user), "engine_recommendation": ENGINE, "created_at": ts, "updated_at": ts}
        from .pay_timing import TIMINGS, expected_week, turned_in  # noqa: PLC0415
        from .selflog_undo import pay_week  # noqa: PLC0415
        tim = {x.get("fin_pay_timing") async for x in db[RESIDENTS].find({"id": {"$in": rids}}, {"_id": 0, "fin_pay_timing": 1})} if rids else set()
        want = expected_week(next(iter(tim)), turned_in(ts)) if len(tim) == 1 else None
        if want and pay_week(doc) != want:  # the resident's pay timing decides the week this invoice pays (moved automatically, noted on the invoice)
            doc["pay_week_override"] = want.isoformat()
            doc["history"] = [{"at": ts, "by": actor(user), "action": "pay_week_moved", "from": None, "to": want.isoformat(), "note": f"Resident is {TIMINGS[next(iter(tim))]}"}]
        await db[inv_c].insert_one(dict(doc))
        for line in body.lines:
            await _insert_line(iid, line)
        await _retotal(iid)
        return {**_view(await get_or_404(db, "invoices", iid, "Invoice")), "lines": await _lines(iid)}

    @r.get("")
    async def list_invoices(vendor_id: Optional[str] = None, status: Optional[str] = None,
                            resident_id: Optional[str] = None, date_from: Optional[str] = None,
                            date_to: Optional[str] = None, limit: int = Query(1000, ge=1, le=5000),
                            user=Depends(get_user)):  # noqa: ARG001
        if status and status not in STATUSES:
            raise HTTPException(status_code=422, detail=f"status must be one of {list(STATUSES)}")
        flt = {"archived": {"$ne": True}, **{k: v for k, v in {"vendor_id": vendor_id, "status": status, "resident_ids": resident_id}.items() if v}}
        if date_from or date_to:
            flt["pay_date"] = {**({"$gte": date_from} if date_from else {}), **({"$lte": date_to} if date_to else {})}
        invs = await db[inv_c].find(flt, {"_id": 0}).sort([("pay_date", 1), ("created_at", 1)]).to_list(limit)
        lab = [i["id"] for i in invs if i.get("kind") == "resident_labor"]
        if lab:
            cnt = {}
            async for e in db.fin_expected_paychecks.find({"invoice_id": {"$in": lab}}, {"_id": 0, "invoice_id": 1, "status": 1}):
                c = cnt.setdefault(e["invoice_id"], [0, 0])
                c[0] += e["status"] == "posted"
                c[1] += 1
            for i in invs:
                if i["id"] in cnt:
                    i["expected_posted"], i["expected_total"] = cnt[i["id"]]
        return {"invoices": await _with_vendor(invs)}

    @r.get("/summary")
    async def invoice_summary(user=Depends(get_user)):
        require_super(user, "view the invoice summary")
        vtypes = {v["id"]: v["type"] async for v in db[C["vendors"]].find({}, {"_id": 0, "id": 1, "type": 1})}
        by = defaultdict(lambda: defaultdict(lambda: {"count": 0, "total_amount": 0.0, "paid_amount": 0.0}))
        async for inv in db[inv_c].find({}, {"_id": 0, "status": 1, "vendor_id": 1, "total_amount": 1, "paid_amount": 1}):
            cell = by[inv["status"]][vtypes.get(inv["vendor_id"], "unknown")]
            cell["count"] += 1
            cell["total_amount"] = round(cell["total_amount"] + inv["total_amount"], 2)
            cell["paid_amount"] = round(cell["paid_amount"] + inv["paid_amount"], 2)
        totals = {s: {"count": sum(c["count"] for c in by[s].values()),
                      "total_amount": round(sum(c["total_amount"] for c in by[s].values()), 2)} for s in STATUSES}
        return {"by_status": {s: dict(by[s]) for s in STATUSES}, "totals": totals}

    @r.get("/{iid}")
    async def get_invoice(iid: str, user=Depends(get_user)):  # noqa: ARG001
        inv = await get_or_404(db, "invoices", iid, "Invoice")
        lines = await _lines(iid)
        hidden = await db._raw[line_c].count_documents({"invoice_id": iid}) - len(lines) if hasattr(db, "_raw") else 0
        real = round(sum(x["line_total"] for x in lines), 2)
        extra = {"test_lines_hidden": hidden, "total_amount": real, "balance_due": round(real - (inv.get("paid_amount") or 0), 2)} if hidden else {"test_lines_hidden": 0}
        ids = inv.get("resident_ids") or []
        need = list({*ids, *(x.get("resident_id") for x in lines if x.get("resident_id"))})
        names = {x["id"]: f"{x.get('first_name', '')} {x.get('last_name', '')}".strip()
                 async for x in db[RESIDENTS].find({"id": {"$in": need}}, {"_id": 0, "id": 1, "first_name": 1, "last_name": 1})}
        from .invoice_pdf import resident_rows  # noqa: PLC0415
        mb = []
        if inv.get("ministry"):
            pcs = {p["id"]: p async for p in db[C["paychecks"]].find({"id": {"$in": [x["paycheck_id"] for x in lines if x.get("paycheck_id")]}, "status": {"$ne": "voided"}}, {"_id": 0})}
            for x in lines:
                p = pcs.get(x.get("paycheck_id"))
                if p:
                    sp = p.get("split") or {}
                    mb.append({"resident_id": p["resident_id"], "name": names.get(p["resident_id"]) or x.get("resident_name") or "—", "paycheck_id": p["id"], "gross": p["gross_amount"],
                               "rent": sp.get("rent") or 0, "pact": sp.get("case_management") or 0, "savings": sp.get("savings") or 0, "loan": sp.get("loan") or 0,
                               "cash": round((sp.get("checking") or 0) + (sp.get("tithe") or 0), 2), "disbursed": bool(p.get("cash_handed_at")),
                               "disbursed_from": {"bank": "the bank", "petty": "Petty Cash"}.get(p.get("disbursed_from"))})
        return {**(await _with_vendor([inv]))[0], "lines": lines, "resident_breakdown": resident_rows(lines, names, ids), "ministry_breakdown": mb, **extra}

    @r.post("/{iid}/lines", status_code=201)
    async def add_line(iid: str, body: LineIn, user=Depends(get_user)):  # noqa: ARG001
        await _require(iid, "draft")
        _check_line(body)
        line = await _insert_line(iid, body)
        await _retotal(iid)
        return line

    @r.post("/{iid}/lines/{lid}/assign")
    async def assign_line(iid: str, lid: str, body: AssignIn, user=Depends(get_user)):
        """Make an invoice line a resident's pay: their paycheck is created and linked from it (no void, same invoice number)."""
        require_super(user, "assign invoice lines")
        inv = await get_or_404(db, "invoices", iid, "Invoice")
        if inv["status"] == "voided" or inv.get("voided"):
            raise HTTPException(status_code=409, detail="Invoice is voided")
        ln = await db[line_c].find_one({"id": lid, "invoice_id": iid}, {"_id": 0})
        if not ln:
            raise HTTPException(status_code=404, detail="Line not found")
        if ln.get("paycheck_id"):
            raise HTTPException(status_code=409, detail="This line already has a paycheck")
        r_ = await db[RESIDENTS].find_one({"id": body.resident_id}, {"_id": 0, "id": 1, "first_name": 1, "last_name": 1})
        if not r_:
            raise HTTPException(status_code=404, detail="Resident not found")
        nm, bill = f"{r_.get('first_name', '')} {r_.get('last_name', '')}".strip(), round(float(ln.get("line_total") or 0), 2)
        pay = round(body.pay_amount if body.pay_amount else bill, 2)
        if pay <= 0:
            raise HTTPException(status_code=422, detail="This line has no amount to pay")
        ts = now()
        await db[line_c].update_one({"id": lid}, {"$set": {"resident_id": r_["id"], "resident_name": nm, "bucket": "payroll", "line_bill": bill, "line_pay": pay,
                                                          "agency_overhead": round(bill - pay, 2), "assigned_by": actor(user), "assigned_at": ts}})
        fix = {"updated_at": ts, "flow": "receivable", "kind": inv.get("kind") or "resident_labor"}
        await db[inv_c].update_one({"id": iid}, {"$set": fix, "$addToSet": {"resident_ids": r_["id"]}})
        from .invoice_pc_sync import sync  # noqa: PLC0415
        res = await sync(db, r_["id"])
        await db.fin_audit_log.insert_one({"id": new_id(), "action": "invoice_line_assigned", "at": ts, "by": actor(user), "invoice_id": iid, "line_id": lid,
                                           "resident_id": r_["id"], "pay": pay, "sync": res})
        return {"assigned": True, "resident": nm, "pay": pay, **res}

    @r.post("/{iid}/document", status_code=201)
    async def upload_document(iid: str, file: UploadFile = File(...), user=Depends(get_user)):  # noqa: ARG001
        inv = await get_or_404(db, "invoices", iid, "Invoice")
        if inv["status"] == "voided":
            raise HTTPException(status_code=409, detail="Invoice is voided")
        if inv.get("legacy_import"):
            raise HTTPException(status_code=409, detail="Imported from the old platform · the original PDF is kept")
        data = await file.read()
        if not data:
            raise HTTPException(status_code=422, detail="File is empty")
        if len(data) > MAX_BYTES:
            raise HTTPException(status_code=413, detail="File is larger than 25 MB")
        name = file.filename or "invoice"
        ext = name.rsplit(".", 1)[-1].lower() if "." in name else "bin"
        path = f"{APP_NAME}/fin/invoices/{iid}/{new_id()}.{ext}"
        ctype = file.content_type or "application/octet-stream"
        await asyncio.to_thread(put_object, path, data, ctype)
        await db[inv_c].update_one({"id": iid}, {"$set": {
            "document_url": f"/api/fin/invoices/{iid}/document", "document_name": name,
            "document_content_type": ctype, "document_path": path, "updated_at": now()}})
        return _view(await get_or_404(db, "invoices", iid, "Invoice"))

    @r.get("/{iid}/pdf")
    async def invoice_pdf(iid: str, user=Depends(get_user)):
        """Print / Download PDF: a clean one-page summary of this invoice."""
        from .invoice_pdf import invoice_pdf as build_pdf  # noqa: PLC0415
        inv = await get_invoice(iid, user)
        from platform_settings import get_remit  # noqa: PLC0415
        data = await asyncio.to_thread(build_pdf, inv, inv["resident_breakdown"], await get_remit(db))
        name = f"Invoice-{inv.get('invoice_number') or iid[:8]}.pdf".replace('"', "").replace("/", "-")
        return Response(content=data, media_type="application/pdf", headers={"Content-Disposition": f'attachment; filename="{name}"'})

    @r.get("/{iid}/document")
    async def download_document(iid: str, user=Depends(get_user)):  # noqa: ARG001
        inv = await get_or_404(db, "invoices", iid, "Invoice")
        if not inv.get("document_path"):
            raise HTTPException(status_code=404, detail="No document attached")
        data, ctype = await asyncio.to_thread(get_object, inv["document_path"])
        name = (inv.get("document_name") or "invoice").replace('"', "")
        return Response(content=data, media_type=inv.get("document_content_type") or ctype,
                        headers={"Content-Disposition": f'inline; filename="{name}"'})

    @r.patch("/{iid}/submit")
    async def submit_invoice(iid: str, user=Depends(get_user)):
        inv = await _require(iid, "draft")
        if inv["total_amount"] <= 0:
            raise HTTPException(status_code=422, detail="Add at least one line with an amount before submitting")
        return _view(await _move(inv, "draft", "submitted", {"submitted_by": actor(user), "submitted_at": now()}))

    @r.patch("/{iid}/approve")
    async def approve_invoice(iid: str, user=Depends(get_user)):
        require_super(user, "approve invoices")
        inv = await _require(iid, "submitted")
        paid_rids = {x["resident_id"] for x in await _lines(iid) if x.get("resident_id") and (x.get("line_pay") or 0) > 0}
        if missing := [r for r in inv.get("resident_ids") or [] if r not in paid_rids]:
            nm = {x["id"]: f"{x.get('first_name', '')} {x.get('last_name', '')}".strip() async for x in db[RESIDENTS].find({"id": {"$in": missing}}, {"_id": 0, "id": 1, "first_name": 1, "last_name": 1})}
            raise HTTPException(status_code=422, detail=f"No pay line for {', '.join(nm.get(r, 'a resident') for r in missing)} · use 'Assign to resident' on the line that is their pay, so their paycheck is created")
        if inv.get("ministry"):  # nobody pays this invoice: Rent & PACT are covered by ministry, the net is paid out from each paycheck
            ts = now()
            pay = {"amount": inv["total_amount"], "txn_ids": [], "paid_by": actor(user), "paid_at": ts, "received_on": ts[:10], "method": "ministry",
                   "memo": "Ministry Work · Rent & PACT covered by ministry · no money in"}
            return _view(await _move(inv, "submitted", "paid", {"approved_by": actor(user), "approved_at": ts, "paid_by": actor(user), "paid_at": ts,
                                                                 "paid_amount": inv["total_amount"], "payments": [pay]}))
        return _view(await _move(inv, "submitted", "approved", {"approved_by": actor(user), "approved_at": now()}))

    @r.patch("/{iid}/pay")
    async def pay_invoice(iid: str, body: Optional[PayIn] = None, user=Depends(get_user)):
        require_super(user, "pay invoices")
        inv = await _require(iid, "approved")
        due = round(inv["total_amount"] - inv["paid_amount"], 2)
        amount = round(body.paid_amount, 2) if body and body.paid_amount else due
        method = body.method if body else "check"
        how = {"cash": "Cash", "check": "Check", "ach": "ACH", "other": "Other"}[method]
        if amount > due:
            raise HTTPException(status_code=422, detail=f"Payment exceeds the balance due (${due:,.2f})")
        weights = defaultdict(float)
        for line in await _lines(iid):
            weights[line["bucket"]] += line["line_total"]
        bucket = max(weights, key=weights.get)
        new_paid = round(inv["paid_amount"] + amount, 2)
        ts = now()
        claim = await db[inv_c].update_one(
            {"id": iid, "status": "approved", "paid_amount": inv["paid_amount"]},
            {"$set": {"paid_amount": new_paid, "paid_by": actor(user), "paid_at": ts, "updated_at": ts,
                      "status": "paid" if new_paid >= inv["total_amount"] else "approved"}})
        if not claim.modified_count:
            raise HTTPException(status_code=409, detail="Invoice changed — reload and try again")
        rids = inv.get("resident_ids") or [None]
        txn_ids = []
        for rid, part in zip(rids, _split_evenly(amount, len(rids))):
            row = await post_row(db, user, resident_id=rid, type="payment", bucket=bucket, amount=part,
                                 direction="debit", description=f"Invoice {inv['invoice_number']} payment · {how}",
                                 reference_id=iid, reference_type=REF)
            txn_ids.append(row["id"])
        await db[inv_c].update_one({"id": iid}, {"$push": {"payments": {
            "amount": amount, "txn_ids": txn_ids, "paid_by": actor(user), "paid_at": ts, "method": method}}, "$set": {"paid_method": method}})
        from .cash_ledger import on_invoice_payment  # noqa: PLC0415
        await on_invoice_payment(db, inv, len(inv.get("payments") or []), amount, ts, user.get("email"), method)
        from .funding import evaluate_invoice  # noqa: PLC0415
        await evaluate_invoice(db, user, iid, "invoice payment recorded")
        return _view(await get_or_404(db, "invoices", iid, "Invoice"))

    @r.post("/{iid}/receive")
    async def receive_payment(iid: str, body: ReceiveIn, user=Depends(get_user)):
        """Employer paid a labor invoice TEA billed: full amount only, no resident ledger rows."""
        require_super(user, "record employer payments")
        inv = await get_or_404(db, "invoices", iid, "Invoice")
        if inv.get("ministry"):
            raise HTTPException(status_code=409, detail="Ministry Work invoices aren't paid by anyone · Rent & PACT are covered by ministry and the net is paid out from each paycheck")
        if inv.get("flow") != "receivable" or inv["status"] != "approved":
            raise HTTPException(status_code=409, detail="Only labor invoices awaiting payment can be marked paid")
        if body.method not in RECEIVE_METHODS:
            raise HTTPException(status_code=422, detail=f"method must be one of {list(RECEIVE_METHODS)}")
        try:
            got = date.fromisoformat(body.received_on).isoformat()
        except ValueError:
            raise HTTPException(status_code=422, detail="Enter a real date for when the payment was received")
        if got > now()[:10] or got < (inv.get("invoice_date") or "0000"):
            raise HTTPException(status_code=422, detail="The received date must be between the invoice date and today")
        due = round(inv["total_amount"] - inv["paid_amount"], 2)
        ts = now()
        pay = {"amount": due, "txn_ids": [], "paid_by": actor(user), "paid_at": ts, "received_on": body.received_on,
               "method": body.method, "reference": body.reference.strip(), "memo": body.note.strip() or "Employer payment received"}
        res = await db[inv_c].update_one({"id": iid, "status": "approved", "paid_amount": inv["paid_amount"]}, {
            "$set": {"status": "paid", "paid_amount": inv["total_amount"], "paid_by": actor(user), "paid_at": ts,
                     "pay_date": body.received_on, "paid_method": body.method, "updated_at": ts}, "$push": {"payments": pay}})
        if not res.modified_count:
            raise HTTPException(status_code=409, detail="Invoice changed — reload and try again")
        from .cash_ledger import on_invoice_payment  # noqa: PLC0415
        await on_invoice_payment(db, inv, len(inv.get("payments") or []), due, body.received_on, user.get("email"), body.method)
        from .funding import evaluate_invoice  # noqa: PLC0415
        await evaluate_invoice(db, user, iid, "employer paid invoice")
        return _view(await get_or_404(db, "invoices", iid, "Invoice"))

    @r.post("/{iid}/payments/{idx}/reverse")
    async def reverse_payment(iid: str, idx: int, body: ReverseIn, user=Depends(get_user)):
        """Reverse a recorded payment (e.g. a duplicate receipt). The payment stays on file, marked reversed."""
        require_super(user, "reverse payments")
        reason = body.reason.strip()
        if not reason:
            raise HTTPException(status_code=422, detail="A note explaining the reversal is required")
        inv = await get_or_404(db, "invoices", iid, "Invoice")
        pays = inv.get("payments") or []
        if not 0 <= idx < len(pays):
            raise HTTPException(status_code=404, detail="Payment not found")
        p = pays[idx]
        if inv["status"] == "voided":
            raise HTTPException(status_code=409, detail="Invoice is voided")
        if p.get("reversed"):
            raise HTTPException(status_code=409, detail="This payment is already reversed")
        if p.get("txn_ids"):
            raise HTTPException(status_code=409, detail="This payment posted ledger rows — void the invoice instead")
        paid = round(inv["paid_amount"] - p["amount"], 2)
        ts = now()
        status = inv["status"]
        if status == "paid" and paid < inv["total_amount"]:
            status = "approved"
        live = [x for j, x in enumerate(pays) if j != idx and not x.get("reversed")]
        last = live[-1] if live else None
        res = await db[inv_c].update_one({"id": iid, "paid_amount": inv["paid_amount"], f"payments.{idx}.reversed": {"$ne": True}}, {"$set": {
            "paid_amount": paid, "status": status, "updated_at": ts, "paid_by": last and last.get("paid_by"),
            "paid_at": last and last.get("paid_at"),
            "pay_date": (last.get("received_on") or (last.get("paid_at") or "")[:10]) if last else (inv.get("board_week") or pay_friday(inv["period_end"], bool(inv.get("self_reported")))), f"payments.{idx}.reversed": True,
            f"payments.{idx}.reversed_by": actor(user), f"payments.{idx}.reversed_at": ts, f"payments.{idx}.reverse_reason": reason}})
        if not res.modified_count:
            raise HTTPException(status_code=409, detail="Invoice changed — reload and try again")
        from .cash_ledger import reverse as cash_reverse  # noqa: PLC0415
        await cash_reverse(db, "employer_payment", f"{iid}:{idx}", user.get("email"), f"invoice payment reversed · {reason}")
        await cash_reverse(db, "invoice_cash_payment", f"{iid}:{idx}", user.get("email"), f"invoice payment reversed · {reason}")
        from .funding import evaluate_invoice  # noqa: PLC0415
        await evaluate_invoice(db, user, iid, "invoice payment reversed")
        return _view(await get_or_404(db, "invoices", iid, "Invoice"))

    @r.delete("/{iid}")
    async def delete_draft(iid: str, user=Depends(get_user)):  # noqa: ARG001
        inv = await _require(iid, "draft")
        if (await db[inv_c].delete_one({"id": iid, "status": "draft"})).deleted_count != 1:
            raise HTTPException(status_code=409, detail="Invoice changed — reload and try again")
        await db[line_c].delete_many({"invoice_id": iid})
        return {"deleted": True, "id": inv["id"]}

    @r.patch("/{iid}/void")
    async def void_invoice(iid: str, body: VoidIn, user=Depends(get_user)):
        require_super(user, "void invoices")
        reason = body.void_reason.strip()
        if not reason:
            raise HTTPException(status_code=422, detail="A void reason is required")
        inv = await get_or_404(db, "invoices", iid, "Invoice")
        if inv.get("legacy_import"):
            raise HTTPException(status_code=409, detail="Imported from the old platform · read-only")
        if inv["status"] == "voided":
            raise HTTPException(status_code=409, detail="Invoice is already voided")
        if inv["status"] == "draft":
            raise HTTPException(status_code=409, detail="Drafts are deleted, not voided")
        inv = await _move(inv, inv["status"], "voided", {"voided": True, "void_reason": reason,
                                                         "voided_by": actor(user), "voided_at": now()})
        from .life_llc import sync as life_sync  # noqa: PLC0415
        await life_sync(db, user, iid)
        async for txn in db[C["transactions"]].find({"reference_type": REF, "reference_id": iid, "type": "payment",
                                                     "voided": {"$ne": True}}, {"_id": 0}):
            row = await post_row(db, user, resident_id=txn["resident_id"], type="correction", bucket=txn["bucket"],
                                 amount=txn["amount"], direction="credit",
                                 description=f"Invoice {inv['invoice_number']} voided", reference_id=iid,
                                 reference_type=REF, reason=reason, original_txn_id=txn["id"], void_of=txn["id"])
            await db[C["transactions"]].update_one({"id": txn["id"]},
                                                   {"$set": {"voided": True, "voided_by_txn": row["id"]}})
        from .funding import evaluate_invoice  # noqa: PLC0415
        await evaluate_invoice(db, user, iid, "invoice voided")
        return _view(inv)

    return r
