"""Old-portal sweep: labor invoices made on the old site that never reached this one (e.g. created after the import).
Lists them by reading the old site's export; a super admin imports any of them the same way the original import did."""
import asyncio
import base64
import os
import uuid
from datetime import date, timedelta
from typing import List, Optional

import requests
from bson import json_util
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel

from documents import APP_NAME, put_object

from .common import C, RESIDENTS, now

SRC = "legacy exchange-landing"


class ImportIn(BaseModel):
    ids: List[str]


class GapIn(BaseModel):
    vendor_id: str
    week: str
    note: Optional[str] = ""


PAY_COLL = "resident_financial_literacy.paychecks"


def _wk(d: date) -> date:
    return d - timedelta(days=(d.weekday() + 1) % 7)  # Sunday that starts the week


def _covered(start: str, end: str) -> set:
    try:
        a, b = date.fromisoformat(start[:10]), date.fromisoformat(end[:10])
    except (TypeError, ValueError):
        return set()
    a = min(a, b)
    out, w = {_wk(b)}, _wk(a)
    while w <= b:
        if (min(b, w + timedelta(days=6)) - max(a, w)).days + 1 >= 3:
            out.add(w)
        w += timedelta(days=7)
    return out


def _gaps(invoices: list, today: date) -> dict:
    """Weeks a regular vendor (3+ weeks in a row) skipped while it was still sending invoices most weeks."""
    last_done, by, out = _wk(today) - timedelta(days=7), {}, {}
    for i in invoices:
        by.setdefault(i["vendor_id"], set()).update(_covered(i.get("period_start") or i.get("period_end"), i.get("period_end") or i.get("period_start")))
    d7 = timedelta(days=7)
    for vid, weeks in by.items():
        ws = sorted(weeks)
        start = next((w for w in ws if w + d7 in weeks and w + 2 * d7 in weeks), None)
        if not start:
            continue
        w, miss = start + 3 * d7, []
        while w <= last_done:
            if w not in weeks and sum((w - k * d7) in weeks for k in (1, 2, 3)) >= 2:
                miss.append(w)
            w += d7
        if miss:
            out[vid] = miss
    return out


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
        invs = [i async for i in db[C["invoices"]].find({"voided": {"$ne": True}, "status": {"$ne": "voided"}},
                                                        {"_id": 0, "vendor_id": 1, "period_start": 1, "period_end": 1})]
        hidden = {(g["vendor_id"], g["week"]) async for g in db.fin_invoice_gap_dismissals.find({}, {"_id": 0, "vendor_id": 1, "week": 1})}
        old_wk = {}
        for x in miss:
            for w in _covered(x.get("pay_period_start") or "", x.get("pay_period_end") or ""):
                old_wk.setdefault((x.get("vendor_id"), w), x["id"][:8].upper())
        gaps = [{"vendor_id": vid, "vendor_name": vn.get(vid, ""), "week_start": w.isoformat(), "week_end": (w + timedelta(days=6)).isoformat(),
                 "on_old_site": old_wk.get((vid, w))}
                for vid, ws in _gaps(invs, date.today()).items() for w in ws if (vid, w.isoformat()) not in hidden]
        gaps.sort(key=lambda g: (g["week_start"], g["vendor_name"]), reverse=True)
        return {"old_total": total, "gaps": gaps, "missing": [{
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

    @r.post("/gaps/dismiss")
    async def dismiss_gap(body: GapIn, user=Depends(get_user)):
        _sa(user)
        await db.fin_invoice_gap_dismissals.update_one({"vendor_id": body.vendor_id, "week": body.week}, {"$set": {
            "vendor_id": body.vendor_id, "week": body.week, "note": (body.note or "").strip(), "at": now(),
            "by": {"id": user.get("id"), "name": user.get("name"), "email": user.get("email")}}}, upsert=True)
        return {"ok": True}

    async def _old_paychecks():
        lit = await asyncio.to_thread(_fetch, "resident_financial_literacy")
        rows = [(x["resident_id"], p) for x in lit for p in (x.get("paychecks") or [])]
        have = set(await db[C["paychecks"]].distinct("legacy.source_id", {"legacy.collection": PAY_COLL}))
        live = [(rid, p) for rid, p in rows if not p.get("deleted_at")]
        return rows, live, have

    def _split(p: dict) -> dict:
        sp = {"tithe": p.get("tithe") or 0.0, "rent": p.get("rent_paid") or 0.0, "case_management": p.get("cm_paid") or 0.0,
              "savings": p.get("allocated_to_savings") or 0.0, "loan": p.get("paid_to_loan") or 0.0, "checking": p.get("allocated_to_checking") or 0.0}
        sp = {k: round(float(v), 2) for k, v in sp.items()}
        left = round(float(p.get("gross_pay") or 0) - sum(sp.values()), 2)
        if left > 0:
            sp["checking"] = round(sp["checking"] + left, 2)
        for k in ("checking", "tithe", "savings", "loan", "case_management", "rent"):  # old split over gross: trim least-essential first
            if left >= 0:
                break
            cut = min(sp[k], -left)
            sp[k], left = round(sp[k] - cut, 2), round(left + cut, 2)
        return sp

    @r.get("/paychecks")
    async def paycheck_sweep(user=Depends(get_user)):
        _sa(user)
        rows, live, have = await _old_paychecks()
        miss = [(rid, p) for rid, p in live if p["id"] not in have]
        rids = list({rid for rid, _ in miss})
        res = {x["id"]: f"{x.get('first_name', '')} {x.get('last_name', '')}".strip()
               async for x in db[RESIDENTS].find({"id": {"$in": rids}}, {"_id": 0, "id": 1, "first_name": 1, "last_name": 1})}
        ours = {}
        async for pc in db[C["paychecks"]].find({"resident_id": {"$in": rids}, "status": {"$ne": "voided"}},
                                                {"_id": 0, "id": 1, "resident_id": 1, "pay_period_end": 1, "for_week": 1, "gross_amount": 1, "status": 1}):
            ours.setdefault(pc["resident_id"], []).append(pc)
        on_inv = {}
        lines = [ln async for ln in db[C["invoice_lines"]].find({"resident_id": {"$in": rids}}, {"_id": 0, "resident_id": 1, "invoice_id": 1})]
        ivs = {i["id"]: i async for i in db[C["invoices"]].find({"id": {"$in": list({ln["invoice_id"] for ln in lines})}, "status": {"$ne": "voided"}},
                                                                {"_id": 0, "id": 1, "invoice_number": 1, "period_start": 1, "period_end": 1})}
        for ln in lines:
            iv = ivs.get(ln["invoice_id"])
            if iv:
                on_inv.setdefault(ln["resident_id"], []).append(iv)
        out = []
        for rid, p in miss:
            fri, gross = p.get("pay_period_friday") or "", round(float(p.get("gross_pay") or 0), 2)
            match = None
            try:
                f = date.fromisoformat(fri[:10])
                for pc in ours.get(rid, []):
                    d = date.fromisoformat((pc.get("for_week") or pc.get("pay_period_end") or "1900-01-01")[:10])
                    if abs((d - f).days) <= 3 and abs(float(pc.get("gross_amount") or 0) - gross) < 0.01:
                        match = {"id": pc["id"], "status": pc["status"]}
                        break
            except ValueError:
                pass
            inv = next((iv["invoice_number"] for iv in on_inv.get(rid, []) if fri and (iv.get("period_start") or "") <= fri[:10]
                        and fri[:10] <= ((date.fromisoformat(iv["period_end"][:10]) + timedelta(days=7)).isoformat() if iv.get("period_end") else "")), None)
            out.append({"on_invoice": inv, "id": p["id"], "resident_id": rid, "resident_name": res.get(rid), "week": fri, "gross": gross,
                        "employer": p.get("source_employer_name") or "", "kind": p.get("source_kind") or "", "split": _split(p),
                        "created_at": p.get("created_at"), "already_here": match})
        out.sort(key=lambda x: (x["already_here"] is not None, x["week"]), reverse=False)
        return {"old_total": len(rows), "deleted_on_old": len(rows) - len(live), "imported": len(have),
                "really_missing": sum(1 for x in out if not x["already_here"] and x["resident_name"]), "missing": out}

    @r.post("/paychecks/import")
    async def paycheck_import(body: ImportIn, user=Depends(get_user)):
        _sa(user)
        _, live, have = await _old_paychecks()
        pick = [(rid, p) for rid, p in live if p["id"] in set(body.ids) and p["id"] not in have]
        if not pick:
            raise HTTPException(status_code=409, detail="Nothing to import — those paychecks are already here")
        known = set(await db[RESIDENTS].distinct("id", {"id": {"$in": [rid for rid, _ in pick]}}))
        for rid, p in pick:
            if rid not in known:
                raise HTTPException(status_code=409, detail=f"Paycheck {p.get('pay_period_friday')}: its resident isn't on this site")
        ts, who, done = now(), {"id": user.get("id"), "name": user.get("name"), "email": user.get("email")}, []
        for rid, p in pick:
            if await db[C["paychecks"]].find_one({"legacy.source_id": p["id"]}, {"_id": 1}):
                continue
            fri = p["pay_period_friday"][:10]
            note = "Imported from the old portal by the sweep — check the split, then approve"
            await db[C["paychecks"]].insert_one({
                "id": str(uuid.uuid4()), "resident_id": rid, "pay_period_start": (date.fromisoformat(fri) - timedelta(days=6)).isoformat(),
                "pay_period_end": fri, "for_week": fri, "employer": p.get("source_employer_name") or "", "gross_amount": round(float(p["gross_pay"]), 2),
                "pay_date": fri, "hours": None, "source": "employer_paycheck", "split": _split(p), "notes": note, "legacy_backfill": True,
                "self_reported_at": p.get("created_at") or ts, "self_reported_by": who, "verified_by": None, "verified_at": None,
                "status": "pending_verification", "ledger_txn_ids": [], "engine_recommendation": "Legacy import", "created_at": ts,
                "history": [{"at": ts, "actor": who, "from_status": None, "to_status": "pending_verification", "note": note}],
                "vendor_status": "waiting", "vendor_received_at": None, "vendor_check_id": None, "legacy_import": True,
                "legacy": {"source": SRC, "collection": PAY_COLL, "source_id": p["id"], "imported_at": ts, "imported_by": who,
                           "source_kind": p.get("source_kind"), "sa_paycheck_id": p.get("sa_paycheck_id")}})
            await db.fin_audit_log.insert_one({"id": str(uuid.uuid4()), "action": "legacy_paycheck_imported", "by": who, "at": ts,
                                               "legacy_id": p["id"], "resident_id": rid, "week": fri})
            done.append(fri)
        return {"imported": done}

    return r
