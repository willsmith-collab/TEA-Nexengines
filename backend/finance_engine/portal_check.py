"""Employer invoice report check: upload the Landlord Portal Full Ledger PDF (source of truth for labor invoices), read every
invoice, resident line and receipt, and match each invoice to the app by invoice number. The super admin then fixes totals /
status / dates / vendor from the report, adds missing invoices, voids or archives app invoices that aren't in it, or keeps
them. Resident-line differences are flagged only (fixed later)."""
import io
import re
from collections import defaultdict
from datetime import date
from typing import List, Optional

from fastapi import APIRouter, Depends, File, HTTPException, UploadFile
from pydantic import BaseModel

from documents import APP_NAME, put_object

from .common import C, actor, new_id, now, pay_friday, require_super
from .portal_read import parse
from .statements import _norm, _residents

COLL = "fin_portal_reports"
FIELDS = (("status", "Status"), ("total", "Total"), ("vendor", "Employer"), ("issued", "Issued"), ("period_start", "Period start"),
          ("period_end", "Period end"), ("paid_on", "Paid on"))


class ActIn(BaseModel):
    key: str
    action: str  # use_report | add | void | archive | keep | reopen
    note: str = ""
    line: Optional[int] = None  # fix_line: which flagged resident line


class BulkIn(BaseModel):
    keys: List[str]
    action: str
    note: str = ""


def _vn(name: Optional[str]) -> str:
    return re.sub(r"(legacy|outsideemployer)$", "", _norm(name))


def _app_view(a: dict, vname: Optional[str]) -> dict:
    return {"status": a["status"], "total": round(a.get("total_amount") or 0, 2), "vendor": vname, "issued": (a.get("invoice_date") or "")[:10] or None,
            "period_start": a.get("period_start"), "period_end": a.get("period_end"),
            "paid_on": ((a.get("paid_at") or "")[:10] or None) if a["status"] == "paid" else None}


def _rep_view(x: dict) -> dict:
    return {k: x[k] for k, _ in FIELDS} | {"paid_on": x["paid_on"] if x["status"] == "paid" else None}


def _differs(k: str, rep, app) -> bool:
    if k == "vendor":
        return _vn(rep) != _vn(app)
    if k == "total":
        return abs((rep or 0) - (app or 0)) > 0.01
    if k == "status":
        return rep != app
    if not rep:  # the report leaves some periods blank
        return False
    # Dates: the portal prints Eastern time and the app stores UTC, so a one-day gap is the same day
    return not app or abs((date.fromisoformat(rep) - date.fromisoformat(app[:10])).days) > 1


def _line_diffs(rep: list, app: list) -> list:
    left, out = list(app), []
    for ri, r in enumerate(rep):
        n = _norm(r["resident"])
        hit = next((a for a in left if _norm(a.get("resident_name")) == n), None) \
            or next((a for a in left if _norm(a.get("resident_name")).endswith(_norm(r["resident"].split()[-1])) and abs((a.get("line_total") or 0) - r["billed"]) < 0.01), None)
        if hit:
            left.remove(hit)
            if abs((hit.get("line_total") or 0) - r["billed"]) > 0.01:
                out.append({"resident": r["resident"], "report": r["billed"], "app": round(hit.get("line_total") or 0, 2), "rep_idx": ri, "app_line_id": hit["id"],
                            "hours": [r["hours"], hit.get("reg_hours")]})
        else:
            out.append({"resident": r["resident"], "report": r["billed"], "app": None, "rep_idx": ri, "app_line_id": None, "hours": [r["hours"], None]})
    out += [{"resident": a.get("resident_name") or "—", "report": None, "app": round(a.get("line_total") or 0, 2), "rep_idx": None, "app_line_id": a["id"],
             "hours": [None, a.get("reg_hours")]} for a in left]
    return out


def _pair_renumbered(items: list) -> None:
    """Same invoice under a different number (same total, period and resident amounts): one 'Different' item, not two."""
    sig = lambda v, ls: (round(v["total"], 2), v.get("period_end"), tuple(sorted(round(x["billed"], 2) for x in ls)))  # noqa: E731
    apps = [i for i in items if i["state"] == "app_only"]
    for it in [i for i in items if i["state"] == "report_only"]:
        a = next((x for x in apps if sig(x["app"], x["lines"]) == sig(it["report"], it["lines"])), None)
        if not a:
            continue
        apps.remove(a)
        items.remove(a)
        diffs = [{"field": "invoice_number", "label": "Invoice #", "report": it["invoice_number"], "app": a["invoice_number"]}]
        diffs += [{"field": k, "label": lbl, "report": it["report"][k], "app": a["app"][k]} for k, lbl in FIELDS if _differs(k, it["report"][k], a["app"][k])]
        it.update(state="diff", app=a["app"], diffs=diffs, line_diffs=[], renumbered=True)


async def compare(db, rp: dict) -> dict:
    h = rp["header"]
    vend = {v["id"]: v async for v in db[C["vendors"]].find({}, {"_id": 0, "id": 1, "name": 1})}
    apps = await db[C["invoices"]].find({"flow": "receivable", "archived": {"$ne": True}}, {"_id": 0}).to_list(5000)
    by = {a.get("invoice_number"): a for a in apps if a.get("invoice_number")}
    lines = defaultdict(list)
    async for ln in db[C["invoice_lines"]].find({"invoice_id": {"$in": [a["id"] for a in apps]}}, {"_id": 0}):
        lines[ln["invoice_id"]].append(ln)
    rec = defaultdict(list)
    for r in rp.get("receipts") or []:
        rec[r["invoice_number"]].append(r)
    items, seen = [], set()
    for x in rp["invoices"]:
        a = by.get(x["invoice_number"])
        it = {"key": f"inv:{x['invoice_number']}", "invoice_number": x["invoice_number"], "report": _rep_view(x), "lines": x["lines"],
              "receipts": rec.get(x["invoice_number"], []), "void_reason": x.get("void_reason"), "portal_status": x["portal_status"]}
        if not a:
            it.update(state="report_only")
        else:
            seen.add(x["invoice_number"])
            av = _app_view(a, (vend.get(a.get("vendor_id")) or {}).get("name"))
            diffs = [{"field": k, "label": lbl, "report": it["report"][k], "app": av[k]} for k, lbl in FIELDS if _differs(k, it["report"][k], av[k])]
            ld = _line_diffs(x["lines"], lines.get(a["id"], []))
            it.update(app={**av, "id": a["id"]}, diffs=diffs, line_diffs=ld, state="diff" if diffs else "lines" if ld else "match")
        items.append(it)
    lo, hi = h.get("range_start") or "0000", h.get("range_end") or "9999"
    for k, a in by.items():
        if k not in seen and a["status"] != "voided" and lo <= (a.get("invoice_date") or "")[:10] <= hi:
            items.append({"key": f"app:{a['id']}", "invoice_number": k, "state": "app_only", "app": {**_app_view(a, (vend.get(a.get("vendor_id")) or {}).get("name")), "id": a["id"]},
                          "lines": [{"resident": ln.get("resident_name") or "—", "billed": round(ln.get("line_total") or 0, 2)} for ln in lines.get(a["id"], [])]})
    _pair_renumbered(items)
    rs = rp.get("resolutions") or {}
    for it in items:
        if it["key"] in rs and it["state"] != "match":
            it["resolved"] = rs[it["key"]]
    order = {"diff": 0, "report_only": 1, "app_only": 2, "lines": 3, "match": 4}
    items.sort(key=lambda i: (order[i["state"]], i["invoice_number"]))
    counts = {k: sum(1 for i in items if i["state"] == k and not i.get("resolved")) for k in order}
    counts["resolved"] = sum(1 for i in items if i.get("resolved"))
    inv = rp["invoices"]
    got = {"invoices": len(inv), "billed": round(sum(x["total"] for x in inv if not x["portal_status"].startswith("VOID")), 2),
           "received": round(sum(r["amount"] for r in rp.get("receipts") or [] if r["status"] != "voided"), 2)}
    warn = [f"{lbl}: read {got[k]:,} but the report says {h.get(k2) if k2 != 'invoices' else h['invoices']['total']:,}" for k, k2, lbl in
            (("invoices", "invoices", "Invoices"), ("billed", "billed", "Billed (excl. void)"), ("received", "received", "Payments received"))
            if h.get(k2) is not None and abs(got[k] - (h["invoices"]["total"] if k2 == "invoices" else h[k2])) > 0.01]
    return {"items": items, "counts": counts, "read": got, "warnings": warn, "landlord": await landlord_view(db, rp)}


async def landlord_view(db, rp: dict) -> dict:
    """Report landlord payments and reimbursable credits, each checked against the app's recorded landlord checks."""
    lo, hi = rp["header"].get("range_start") or "0000", rp["header"].get("range_end") or "9999"
    app = [{"id": e["id"], "date": e["occurred_at"][:10], "amount": round(e.get("amount") or 0, 2), "notes": e.get("notes") or ""}
           async for e in db["fin_landlord_escrow"].find({"kind": "debit", "voided": {"$ne": True}, "archived": {"$ne": True},
                                                          "occurred_at": {"$gte": lo, "$lte": f"{hi}T23:59:59"}}, {"_id": 0})]
    left, pays = list(app), []
    for x in rp.get("landlord_payments") or []:
        hit = next((a for a in left if abs(a["amount"] - x["amount"]) < 0.01 and abs((date.fromisoformat(a["date"]) - date.fromisoformat(x["date"])).days) <= 4), None)
        if hit:
            left.remove(hit)
        pays.append({**x, "in_app": bool(hit), "app_date": hit and hit["date"]})
    reimb = rp.get("reimbursables") or []
    return {"payments": pays, "reimbursables": reimb, "app_only": left,
            "totals": {"paid": round(sum(x["amount"] for x in pays), 2), "credits": round(sum(x["amount"] for x in reimb if x["status"] == "applied"), 2),
                       "app_checks": round(sum(a["amount"] for a in app), 2)}}


async def _vendor_id(db, user: dict, name: str, email: Optional[str]) -> str:
    async for v in db[C["vendors"]].find({}, {"_id": 0, "id": 1, "name": 1}):
        if _vn(v["name"]) == _vn(name):
            return v["id"]
    vid = new_id()
    await db[C["vendors"]].insert_one({"id": vid, "name": name, "type": "labor", "email": email, "active": True, "notes": "Added from the employer invoice report",
                                       "created_by": actor(user), "created_at": now(), "updated_at": now()})
    return vid


def _status_set(x: dict, user: dict) -> dict:
    rec = sum(r["amount"] for r in x.get("receipts") or [] if r["status"] != "voided")
    s = {"status": x["status"], "voided": x["status"] == "voided"}
    s |= {"voided_at": None, "voided_by": None, "void_reason": None} if x["status"] != "voided" else {"paid_at": None}
    if x["status"] == "paid":
        s |= {"paid_at": f"{x['paid_on']}T12:00:00+00:00" if x.get("paid_on") else now(), "paid_amount": round(rec or x["total"], 2)}
    if x["status"] == "voided":
        s |= {"voided_at": f"{x['voided_on']}T12:00:00+00:00" if x.get("voided_on") else now(), "voided_by": actor(user),
              "void_reason": x.get("void_reason") or "Void in the employer invoice report", "paid_amount": 0.0}
    if x["status"] == "approved":
        s |= {"paid_amount": 0.0, "paid_at": None}
    return s


async def _use_report(db, user: dict, it: dict, x: dict) -> None:
    a = await db[C["invoices"]].find_one({"id": it["app"]["id"]}, {"_id": 0})
    s = {"invoice_number": x["invoice_number"], "total_amount": x["total"], "invoice_date": x["issued"], "period_start": x["period_start"], "period_end": x["period_end"], "cycle": x["cycle"],
         "updated_at": now(), **_status_set({**x, "receipts": it.get("receipts")}, user)}
    if any(d["field"] == "vendor" for d in it["diffs"]):
        s["vendor_id"] = await _vendor_id(db, user, x["vendor"], x.get("vendor_email"))
    await db[C["invoices"]].update_one({"id": a["id"]}, {"$set": s, "$push": {"history": {"at": now(), "by": actor(user), "via": "employer_invoice_report",
                                                                                      "before": {k: a.get(k) for k in s if k != "updated_at"}}}})


def _line_doc(iid: str, ln: dict, rid: Optional[str]) -> dict:
    return {"invoice_id": iid, "resident_id": rid, "resident_name": ln["resident"], "quantity": 1, "unit_amount": ln["billed"], "line_total": ln["billed"],
            "description": f"{ln['resident']} · {ln['hours']:g} hrs" + (f" + {ln['ot']:g} OT" if ln["ot"] else ""), "bucket": "payroll",
            "reg_hours": ln["hours"], "ot_hours": ln["ot"], "bill_rate": ln["bill_rate"], "pay_rate": ln["pay_rate"], "line_bill": ln["billed"],
            "line_pay": ln["wages"], "agency_overhead": ln["overhead"]}


async def _fix_line(db, user: dict, it: dict, x: dict, n: Optional[int]) -> None:
    """One flagged resident line: take the report's hours / rates / amount, add the report's line, or remove an app-only line."""
    ld = it.get("line_diffs") or []
    if n is None or not 0 <= n < len(ld):
        raise HTTPException(status_code=422, detail="Pick which resident line to fix")
    d, iid = ld[n], it["app"]["id"]
    rep = x["lines"][d["rep_idx"]] if d["rep_idx"] is not None else None
    if rep and d["app_line_id"]:
        await db[C["invoice_lines"]].update_one({"id": d["app_line_id"]}, {"$set": {k: v for k, v in _line_doc(iid, rep, None).items() if k not in ("resident_id", "resident_name")}})
    elif rep:
        rid = ((await _residents(db)).get(_norm(rep["resident"])) or {}).get("id")
        await db[C["invoice_lines"]].insert_one({"id": new_id(), **_line_doc(iid, rep, rid), "created_at": now()})
    else:
        old = await db[C["invoice_lines"]].find_one({"id": d["app_line_id"]}, {"_id": 0})
        await db[C["invoice_lines"]].delete_one({"id": d["app_line_id"]})
        await db.sys_deletion_log.insert_one({"at": now(), "by": actor(user), "kind": C["invoice_lines"], "count": 1, "items": [old], "via": "employer_invoice_report"})
    rids = sorted({ln["resident_id"] async for ln in db[C["invoice_lines"]].find({"invoice_id": iid}, {"_id": 0, "resident_id": 1}) if ln.get("resident_id")})
    await db[C["invoices"]].update_one({"id": iid}, {"$set": {"resident_ids": rids, "updated_at": now()},
                                                     "$push": {"history": {"at": now(), "by": actor(user), "via": "employer_invoice_report", "action": "fix_line", "resident": d["resident"]}}})


async def _add(db, user: dict, it: dict, x: dict) -> None:
    old = await db[C["invoices"]].find_one({"invoice_number": x["invoice_number"]}, {"_id": 0, "archived": 1})
    if old:
        raise HTTPException(status_code=422, detail=f"Invoice #{x['invoice_number']} is already in the app{' (archived — unarchive it instead)' if old.get('archived') else ''}")
    res = await _residents(db)
    iid, vid = new_id(), await _vendor_id(db, user, x["vendor"], x.get("vendor_email"))
    rows = [{"id": new_id(), "invoice_id": iid, "resident_id": (res.get(_norm(ln["resident"])) or {}).get("id"), "resident_name": ln["resident"],
             "description": f"{ln['resident']} · {ln['hours']:g} hrs" + (f" + {ln['ot']:g} OT" if ln["ot"] else ""), "quantity": 1, "unit_amount": ln["billed"],
             "line_total": ln["billed"], "bucket": "payroll", "reg_hours": ln["hours"], "ot_hours": ln["ot"], "bill_rate": ln["bill_rate"], "pay_rate": ln["pay_rate"],
             "line_bill": ln["billed"], "line_pay": ln["wages"], "agency_overhead": ln["overhead"], "created_at": now()} for ln in x["lines"]]
    doc = {"id": iid, "invoice_number": x["invoice_number"], "vendor_id": vid, "resident_ids": sorted({r["resident_id"] for r in rows if r["resident_id"]}),
           "invoice_date": x["issued"], "period_start": x["period_start"], "period_end": x["period_end"], "board_week": pay_friday(x["period_end"], False), "cycle": x["cycle"], "flow": "receivable",
           "kind": "resident_labor", "total_amount": x["total"], "total_pay": round(sum(ln["wages"] for ln in x["lines"]), 2),
           "agency_margin": round(sum(ln["overhead"] for ln in x["lines"]), 2), "paid_amount": 0.0, "payments": [], "source": "employer_invoice_report",
           "legacy_import": True, "created_by": actor(user), "created_at": now(), **_status_set({**x, "receipts": it.get("receipts")}, user)}
    await db[C["invoices"]].insert_one(doc)
    if rows:
        await db[C["invoice_lines"]].insert_many(rows)


def build(db, get_user) -> APIRouter:
    r = APIRouter(prefix="/fin/portal-reports", tags=["finance-portal"])

    async def _get(rid: str) -> dict:
        rp = await db[COLL].find_one({"id": rid}, {"_id": 0})
        if not rp:
            raise HTTPException(status_code=404, detail="Report not found")
        if "landlord_payments" not in rp:  # uploaded before landlord payments were read: read them from the stored PDF
            from pypdf import PdfReader  # noqa: PLC0415
            from documents import get_object  # noqa: PLC0415
            try:
                data, _ = get_object(rp["storage_path"])
                got = parse([p.extract_text() or "" for p in PdfReader(io.BytesIO(data)).pages])
            except Exception as e:  # noqa: BLE001
                raise HTTPException(status_code=409, detail="Couldn't re-open this report's PDF — upload it again") from e
            upd = {"header": got["header"], "landlord_payments": got["landlord_payments"], "reimbursables": got["reimbursables"]}
            await db[COLL].update_one({"id": rid}, {"$set": upd})
            rp |= upd
        return rp

    @r.post("")
    async def upload(file: UploadFile = File(...), user=Depends(get_user)):
        require_super(user, "upload the employer invoice report")
        data = await file.read()
        if not data.startswith(b"%PDF"):
            raise HTTPException(status_code=422, detail="Upload a PDF file")
        from pypdf import PdfReader  # noqa: PLC0415
        try:
            got = parse([p.extract_text() or "" for p in PdfReader(io.BytesIO(data)).pages])
        except ValueError as e:
            raise HTTPException(status_code=422, detail=str(e)) from e
        except Exception as e:  # noqa: BLE001
            raise HTTPException(status_code=422, detail="This PDF is damaged or can't be read — export it again and retry") from e
        rid = new_id()
        path = f"{APP_NAME}/fin_portal_reports/{rid}.pdf"
        put_object(path, data, "application/pdf")
        doc = {"id": rid, "filename": file.filename, "storage_path": path, "header": got["header"], "invoices": got["invoices"], "receipts": got["receipts"],
               "landlord_payments": got["landlord_payments"], "reimbursables": got["reimbursables"],
               "unread": got["unread"], "status": "ready", "resolutions": {}, "log": [], "uploaded_by": actor(user), "created_at": now()}
        await db[COLL].insert_one(dict(doc))
        return {k: doc[k] for k in ("id", "filename", "header", "status", "created_at")}

    @r.get("")
    async def list_reports(user=Depends(get_user)):
        require_super(user, "see employer invoice reports")
        rows = await db[COLL].find({}, {"_id": 0, "id": 1, "filename": 1, "header": 1, "status": 1, "created_at": 1, "uploaded_by": 1}).sort("created_at", -1).to_list(50)
        return {"items": rows}

    @r.get("/{rid}")
    async def review(rid: str, user=Depends(get_user)):
        require_super(user, "review the employer invoice report")
        rp = await _get(rid)
        return {k: rp.get(k) for k in ("id", "filename", "header", "status", "created_at", "uploaded_by", "unread")} | await compare(db, rp)

    async def act_one(rp: dict, d: dict, key: str, action: str, note: str, user: dict, line: Optional[int] = None) -> None:
        it = next((i for i in d["items"] if i["key"] == key), None)
        if not it:
            raise HTTPException(status_code=404, detail="That invoice changed — reload the review")
        x = next((v for v in rp["invoices"] if v["invoice_number"] == it["invoice_number"]), None)
        if action in ("keep", "reopen"):
            op = {"$set": {f"resolutions.{key}": {"action": "kept", "note": note, "by": actor(user), "at": now()}}} if action == "keep" else {"$unset": {f"resolutions.{key}": ""}}
            await db[COLL].update_one({"id": rp["id"]}, op)
        elif action == "use_report" and it["state"] == "diff":
            await _use_report(db, user, it, x)
        elif action == "add" and it["state"] == "report_only":
            await _add(db, user, it, x)
        elif action == "fix_line" and it.get("line_diffs"):
            await _fix_line(db, user, it, x, line)
        elif action in ("void", "archive") and it["state"] == "app_only":
            s = {"status": "voided", "voided": True, "voided_at": now(), "voided_by": actor(user), "void_reason": note or "Not in the employer invoice report"} \
                if action == "void" else {"archived": True, "archived_at": now(), "archived_by": actor(user), "archive_reason": note or "Not in the employer invoice report"}
            await db[C["invoices"]].update_one({"id": it["app"]["id"]}, {"$set": s, "$push": {"history": {"at": now(), "by": actor(user), "via": "employer_invoice_report", "action": action}}})
        else:
            raise HTTPException(status_code=422, detail=f"Can't {action.replace('_', ' ')} this invoice")
        await db[COLL].update_one({"id": rp["id"]}, {"$push": {"log": {"key": key, "action": action, "note": note, "by": actor(user), "at": now()}}})

    @r.post("/{rid}/act")
    async def act(rid: str, body: ActIn, user=Depends(get_user)):
        require_super(user, "fix invoices from the employer report")
        rp = await _get(rid)
        await act_one(rp, await compare(db, rp), body.key, body.action, body.note, user, body.line)
        return {"ok": True}

    @r.post("/{rid}/bulk")
    async def bulk(rid: str, body: BulkIn, user=Depends(get_user)):
        require_super(user, "fix invoices from the employer report")
        rp = await _get(rid)
        d, ok, fails = await compare(db, rp), 0, []
        for k in dict.fromkeys(body.keys):
            try:
                await act_one(rp, d, k, body.action, body.note, user)
                ok += 1
            except HTTPException as e:
                fails.append({"key": k, "error": e.detail})
        return {"ok": ok, "failed": fails}

    @r.delete("/{rid}")
    async def remove(rid: str, user=Depends(get_user)):
        require_super(user, "delete an employer invoice report")
        await _get(rid)
        await db[COLL].delete_one({"id": rid})
        return {"ok": True}

    return r
