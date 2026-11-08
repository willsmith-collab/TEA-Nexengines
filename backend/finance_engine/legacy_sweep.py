"""Old-portal sweep: labor invoices made on the old site that never reached this one (e.g. created after the import).
Lists them by reading the old site's export; a super admin imports any of them the same way the original import did."""
import asyncio
import base64
import os
import uuid
from typing import List

import requests
from bson import json_util
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel

from documents import APP_NAME, put_object

from .common import C, now

SRC = "legacy exchange-landing"


class ImportIn(BaseModel):
    ids: List[str]


def _fetch(name: str) -> list:
    base, tok = os.environ.get("LEGACY_EXPORT_URL"), os.environ.get("LEGACY_EXPORT_TOKEN")
    if not base or not tok:
        raise HTTPException(status_code=503, detail="The old site's export isn't connected here")
    docs, page = [], 1
    while True:
        r = requests.get(f"{base}/api/legacy-export/{name}", headers={"X-Export-Token": tok}, params={"page": page, "limit": 100}, timeout=90)
        if not r.ok:
            raise HTTPException(status_code=502, detail=f"Old site export failed ({r.status_code})")
        d = json_util.loads(r.text)
        docs += d["documents"]
        page += 1
        if not d.get("has_more") or not d["documents"]:
            return docs


def _person(email):
    return {"id": None, "name": email, "email": email} if email else None


def build(db, get_user) -> APIRouter:
    r = APIRouter(prefix="/fin/legacy-sweep", tags=["finance-engine"])

    def _sa(user):
        if user.get("role") != "super_admin":
            raise HTTPException(status_code=403, detail="Only a super admin can run the old-portal sweep")

    async def _missing():
        rows = await asyncio.to_thread(_fetch, "landlord_labor_invoices")
        have = set(await db[C["invoices"]].distinct("legacy.source_id", {"legacy.collection": "landlord_labor_invoices"}))
        return [x for x in rows if x["id"] not in have], len(rows)

    @r.get("")
    async def sweep(user=Depends(get_user)):
        _sa(user)
        miss, total = await _missing()
        vn = {v["id"]: v["name"] async for v in db[C["vendors"]].find({}, {"_id": 0, "id": 1, "name": 1})}
        return {"old_total": total, "missing": [{
            "id": x["id"], "invoice_number": x["id"][:8].upper(), "vendor_name": vn.get(x.get("vendor_id"), (x.get("payee") or {}).get("name", "")),
            "period_start": x.get("pay_period_start"), "period_end": x.get("pay_period_end"), "status": x.get("status"), "total": x.get("total"),
            "lines": len(x.get("lines") or []), "created_at": x.get("created_at"), "created_by": x.get("created_by_email")} for x in miss]}

    @r.post("/import")
    async def import_missing(body: ImportIn, user=Depends(get_user)):
        _sa(user)
        miss, _ = await _missing()
        pick = [x for x in miss if x["id"] in set(body.ids)]
        if not pick:
            raise HTTPException(status_code=409, detail="Nothing to import — those invoices are already here")
        rcpts = {}
        for rc in await asyncio.to_thread(_fetch, "landlord_labor_receipts"):
            rcpts.setdefault(rc.get("invoice_id"), []).append(rc)
        vids = set(await db[C["vendors"]].distinct("id"))
        smap = {"paid": "paid", "pending": "approved", "void": "voided"}
        for x in pick:  # check every one before writing any
            if x.get("vendor_id") not in vids:
                raise HTTPException(status_code=409, detail=f"Invoice {x['id'][:8].upper()}: its vendor isn't on this site")
            if x.get("status") not in smap:
                raise HTTPException(status_code=409, detail=f"Invoice {x['id'][:8].upper()}: unknown old-site status '{x.get('status')}'")
        ts, who, done = now(), {"id": user.get("id"), "name": user.get("name"), "email": user.get("email")}, []
        for x in pick:
            if await db[C["invoices"]].find_one({"legacy.source_id": x["id"]}, {"_id": 1}):
                continue  # imported meanwhile (another tab)
            iid, status = str(uuid.uuid4()), smap[x["status"]]
            rs = rcpts.get(x["id"], [])
            paid = sum(rc["amount"] for rc in rs) if status != "voided" else 0.0
            lines = [{"id": str(uuid.uuid4()), "invoice_id": iid, "resident_id": ln["resident_id"], "resident_name": ln["resident_name"],
                      "description": f"{ln['resident_name']} · {ln['hours']:g} hrs" + (f" (+{ln['overtime_hours']:g} OT)" if ln.get("overtime_hours") else ""),
                      "quantity": 1, "unit_amount": round(ln["line_total"], 2), "line_total": round(ln["line_total"], 2), "bucket": "payroll",
                      "bill_rate": ln.get("bill_rate"), "line_bill": ln.get("line_bill"), "line_pay": ln.get("line_pay"), "agency_overhead": ln.get("agency_overhead"),
                      "engine_recommendation": "Legacy import", "created_at": x.get("created_at")} for ln in x.get("lines") or []]
            doc = {}
            if x.get("pdf_b64"):
                path = f"{APP_NAME}/fin/invoices/{iid}/legacy-original.pdf"
                await asyncio.to_thread(put_object, path, base64.b64decode(x["pdf_b64"]), "application/pdf")
                doc = {"document_url": f"/api/fin/invoices/{iid}/document", "document_name": f"Labor invoice {x['id'][:8].upper()}.pdf",
                       "document_content_type": "application/pdf", "document_path": path}
            end, made = x.get("pay_period_end"), (x.get("created_at") or "")[:10]
            inv = {"id": iid, "vendor_id": x["vendor_id"], "flow": "receivable", "cycle": x.get("cycle"),
                   "resident_ids": sorted({ln["resident_id"] for ln in lines if ln.get("resident_id")}), "invoice_number": x["id"][:8].upper(),
                   "invoice_date": made, "period_start": x.get("pay_period_start") or made, "period_end": end or made,
                   "pay_date": (x.get("paid_at") or "")[:10] or end or made, "self_reported": False, "status": status, "voided": status == "voided",
                   "total_amount": round(float(x["total"]), 2), "paid_amount": round(paid, 2),
                   "payments": [{"amount": rc["amount"], "txn_ids": [], "paid_by": _person(rc.get("received_by_email")), "paid_at": rc.get("received_at"),
                                 "method": rc.get("method"), "memo": rc.get("memo"), "legacy_receipt_id": rc["id"]} for rc in rs],
                   "document_url": None, "memo": x.get("memo") or "", "submitted_by": _person(x.get("created_by_email")), "submitted_at": x.get("created_at"),
                   "approved_by": None, "approved_at": None, "paid_by": _person(x.get("paid_by_email")), "paid_at": x.get("paid_at"),
                   "void_reason": x.get("voided_reason") if status == "voided" else None, "created_by": _person(x.get("created_by_email")) or who,
                   "engine_recommendation": "Legacy import", "created_at": x.get("created_at"), "updated_at": ts, "legacy_import": True,
                   "legacy": {"source": SRC, "collection": "landlord_labor_invoices", "source_id": x["id"], "imported_at": ts, "imported_by": who,
                              "status": x.get("status"), "tamper_seal": x.get("tamper_seal"), "pdf_sha256": x.get("pdf_sha256")}, **doc}
            await db[C["invoices"]].insert_one(dict(inv))
            if lines:
                await db[C["invoice_lines"]].insert_many([dict(ln) for ln in lines])
            await db.fin_audit_log.insert_one({"id": str(uuid.uuid4()), "action": "legacy_invoice_imported", "by": who, "at": ts,
                                               "invoice_id": iid, "legacy_id": x["id"], "invoice_number": inv["invoice_number"]})
            done.append(inv["invoice_number"])
        return {"imported": done}

    return r
