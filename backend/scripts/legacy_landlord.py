"""Legacy landlord/vendor import (history only, NO ledger rows). labor_invoice_vendors -> fin_vendors; the rent landlord
(Kingston Plantation / Hilton) -> fin_vendors type landlord; landlord_labor_invoices + receipts -> fin_invoices/lines
(flow=receivable, billed by TEA); landlord_invoices -> fin_invoices/lines (flow=payable rent, reimbursables as credits);
landlord_reimbursables -> fin_landlord_reimbursables; escrow_landlord_ledger -> fin_landlord_escrow. Original PDFs go
to object storage. --purge-test removes the non-legacy test invoices first. Re-running adds nothing."""
import base64
import json
import os
import sys
import uuid
from datetime import datetime, timezone

from bson import json_util
from dotenv import load_dotenv
from pymongo import MongoClient

load_dotenv("/app/backend/.env")
sys.path.insert(0, "/app/backend")
from documents import APP_NAME, put_object  # noqa: E402

db = MongoClient(os.environ["MONGO_URL"])[os.environ["DB_NAME"]]
SRC = "legacy exchange-landing"
SYS = {"id": None, "name": "legacy migration", "email": None}
LANDLORD = "Kingston Plantation / Hilton Myrtle Beach Resort"
TS = datetime.now(timezone.utc).isoformat()


def cache(name):
    return json.load(open(f"/app/backend/legacy_cache/{name}.json"))["documents"]


def fetched(name):
    path = f"/app/backend/legacy_cache/{name}.bson.json"
    return json_util.loads(open(path).read())


def person(email):
    return {"id": None, "name": email, "email": email} if email else None


def legacy(coll, sid):
    return {"source": SRC, "collection": coll, "source_id": sid, "imported_at": TS}


def done(coll):
    return set(db[coll].distinct("legacy.source_id", {"legacy_import": True}))


def log(src, dst, read, written):
    db.sys_migration_log.insert_one({"run_id": f"landlord_{src}_{TS[:19]}", "collection": src, "target_collection": dst,
                                     "records_read": read, "records_written": written, "unmatched_count": 0,
                                     "skipped_count": read - written, "timestamp": TS})
    print(f"{src} -> {dst}: {read} read · {written} written")


def purge_test():
    ids = [i["id"] for i in db.fin_invoices.find({"legacy_import": {"$ne": True}}, {"id": 1})]
    n = db.fin_invoice_lines.delete_many({"invoice_id": {"$in": ids}}).deleted_count
    t = db.fin_transactions.delete_many({"reference_type": "fin_invoices", "reference_id": {"$in": ids}}).deleted_count
    v = db.fin_vendors.delete_many({"legacy_import": {"$ne": True}}).deleted_count
    db.fin_invoices.delete_many({"id": {"$in": ids}})
    db.sys_migration_log.insert_one({"run_id": f"purge_test_invoices_{TS[:19]}", "collection": "fin_invoices (test data)",
                                     "target_collection": "deleted", "records_read": len(ids), "records_written": 0,
                                     "deleted": {"invoices": len(ids), "lines": n, "transactions": t, "vendors": v}, "timestamp": TS})
    print(f"purged test data: {len(ids)} invoices · {n} lines · {t} ledger rows · {v} vendors")


def vendors() -> str:
    rows, have = cache("labor_invoice_vendors"), done("fin_vendors")
    docs = [{"id": v["id"], "name": v["name"].strip(), "type": "labor", "contact_name": v.get("sub_text") or "",
             "email": v.get("ap_contact_email") or "", "phone": "", "address": ", ".join(v.get("address_lines") or []),
             "payment_method": "check", "bank_last4": "", "notes": v.get("notes") or "", "active": not v.get("deleted_at"),
             "tax_id": v.get("tax_id") or "", "pay_period_frequency": v.get("pay_period_frequency"),
             "pay_period_anchor": v.get("pay_period_anchor"), "is_outside_employer": bool(v.get("is_outside_employer")),
             "engine_recommendation": "Legacy import", "created_at": v.get("created_at"), "updated_at": v.get("updated_at") or v.get("created_at"),
             "legacy_import": True, "legacy": legacy("labor_invoice_vendors", v["id"])} for v in rows if v["id"] not in have]
    if docs:
        db.fin_vendors.insert_many(docs)
    log("labor_invoice_vendors", "fin_vendors", len(rows), len(docs))
    ll = db.fin_vendors.find_one({"legacy.source_id": "landlord:kingston_hilton"})
    if ll:
        return ll["id"]
    rem = next(i["remitter"] for i in fetched("landlord_invoices"))
    vid = str(uuid.uuid4())
    db.fin_vendors.insert_one({"id": vid, "name": LANDLORD, "type": "landlord", "contact_name": "Lisa Borrelli",
                               "email": "lisa.borrelli@hilton.com", "phone": "", "address": ", ".join(rem.get("address_lines") or []),
                               "payment_method": "check", "bank_last4": "", "notes": "Rent landlord on the old platform",
                               "active": True, "tax_id": "", "engine_recommendation": "Legacy import", "created_at": TS,
                               "updated_at": TS, "legacy_import": True, "legacy": legacy("landlord_invoices.remitter", "landlord:kingston_hilton")})
    print("landlord vendor created:", LANDLORD)
    return vid


def store_pdf(iid, b64, name):
    if not b64:
        return {}
    path = f"{APP_NAME}/fin/invoices/{iid}/legacy-original.pdf"
    put_object(path, base64.b64decode(b64), "application/pdf")
    return {"document_url": f"/api/fin/invoices/{iid}/document", "document_name": name,
            "document_content_type": "application/pdf", "document_path": path}


def invoice_doc(x, *, vid, flow, status, lines, total, paid, payments, pdf_name, start, end, coll):
    iid = str(uuid.uuid4())
    paid_at = x.get("paid_at")
    for ln in lines:
        ln.update({"id": str(uuid.uuid4()), "invoice_id": iid, "engine_recommendation": "Legacy import", "created_at": x.get("created_at")})
    void = status == "voided"
    inv = {"id": iid, "vendor_id": vid, "flow": flow, "cycle": x.get("cycle"), "resident_ids": sorted({ln["resident_id"] for ln in lines if ln.get("resident_id")}),
           "invoice_number": x["id"][:8].upper(), "invoice_date": (x.get("created_at") or "")[:10], "period_start": start or (x.get("created_at") or "")[:10],
           "period_end": end or (x.get("created_at") or "")[:10], "pay_date": (paid_at or "")[:10] or end or (x.get("created_at") or "")[:10], "self_reported": False, "status": status, "voided": void,
           "total_amount": round(total, 2), "paid_amount": round(paid, 2), "payments": payments, "document_url": None, "memo": x.get("memo") or "",
           "submitted_by": person(x.get("created_by_email")), "submitted_at": x.get("created_at"), "approved_by": None, "approved_at": None,
           "paid_by": person(x.get("paid_by_email")), "paid_at": paid_at, "void_reason": x.get("voided_reason") if void else None,
           "voided_by": person(x.get("voided_by_email")) if void else None, "voided_at": x.get("voided_at") if void else None,
           "created_by": person(x.get("created_by_email")) or SYS, "engine_recommendation": "Legacy import",
           "created_at": x.get("created_at"), "updated_at": TS, "legacy_import": True,
           "legacy": {**legacy(coll, x["id"]), "status": x.get("status"), "tamper_seal": x.get("tamper_seal"), "pdf_sha256": x.get("pdf_sha256")},
           **store_pdf(iid, x.get("pdf_b64"), pdf_name)}
    return inv, lines


def labor_invoices(landlord_id):
    rows, have = cache("landlord_labor_invoices"), done("fin_invoices")
    vids = {v["id"] for v in db.fin_vendors.find({}, {"id": 1})}
    rcpts = {}
    for r in cache("landlord_labor_receipts"):
        rcpts.setdefault(r["invoice_id"], []).append(r)
    n = 0
    for x in rows:
        if x["id"] in have:
            continue
        status = {"paid": "paid", "pending": "approved", "void": "voided"}[x["status"]]
        lines = [{"resident_id": ln["resident_id"], "resident_name": ln["resident_name"],
                  "description": f"{ln['resident_name']} · {ln['hours']:g} hrs" + (f" (+{ln['overtime_hours']:g} OT)" if ln.get("overtime_hours") else ""),
                  "quantity": 1, "unit_amount": round(ln["line_total"], 2), "line_total": round(ln["line_total"], 2), "bucket": "payroll",
                  "bill_rate": ln.get("bill_rate"), "line_bill": ln.get("line_bill"), "line_pay": ln.get("line_pay"),
                  "agency_overhead": ln.get("agency_overhead")} for ln in x["lines"]]
        rs = rcpts.get(x["id"], [])
        payments = [{"amount": r["amount"], "txn_ids": [], "paid_by": person(r.get("received_by_email")), "paid_at": r["received_at"],
                     "method": r.get("method"), "memo": r.get("memo"), "legacy_receipt_id": r["id"]} for r in rs]
        paid = sum(r["amount"] for r in rs) if status != "voided" else 0.0
        vid = x.get("vendor_id") if x.get("vendor_id") in vids else landlord_id
        inv, lns = invoice_doc(x, vid=vid, flow="receivable", status=status, lines=lines, total=x["total"], paid=paid, payments=payments,
                               pdf_name=f"Labor invoice {x['id'][:8].upper()}.pdf", start=x.get("pay_period_start"),
                               end=x.get("pay_period_end"), coll="landlord_labor_invoices")
        db.fin_invoices.insert_one(inv)
        if lns:
            db.fin_invoice_lines.insert_many(lns)
        n += 1
    log("landlord_labor_invoices + landlord_labor_receipts", "fin_invoices", len(rows), n)


def rent_invoices(landlord_id):
    rows, have = fetched("landlord_invoices"), done("fin_invoices")
    n = 0
    for x in rows:
        if x["id"] in have:
            continue
        lines = [{"resident_id": ln["resident_id"], "resident_name": ln["resident_name"],
                  "description": f"{ln['resident_name']} · rent · week ending {ln.get('pay_period_end')}", "quantity": 1,
                  "unit_amount": ln["rent_amount"], "line_total": ln["rent_amount"], "bucket": "escrow",
                  "cleared_on": ln.get("cleared_on")} for ln in x["lines"]]
        lines += [{"resident_id": None, "resident_name": None, "description": f"Reimbursable credit · {r['description']} ({r['date']})",
                   "quantity": 1, "unit_amount": -r["amount"], "line_total": -r["amount"], "bucket": "overhead"}
                  for r in x.get("reimbursable_lines") or []]
        lines += [{"resident_id": None, "resident_name": m.get("resident_name"), "description": f"{m['label']} ({m['date']})", "quantity": 1,
                   "unit_amount": m["amount"], "line_total": m["amount"], "bucket": "escrow"} for m in x.get("manual_lines") or []]
        if x.get("rent_override"):
            o = x["rent_override"]
            lines.append({"resident_id": None, "resident_name": None, "quantity": 1, "unit_amount": o["delta"], "line_total": o["delta"],
                          "bucket": "escrow", "description": f"Rent subtotal set by {o['applied_by_email']} ({o['applied_at'][:10]})"})
        ends = sorted(ln.get("pay_period_end") for ln in x["lines"] if ln.get("pay_period_end")) or [(x["created_at"] or "")[:10]]
        payments = [{"amount": x["total"], "txn_ids": [], "paid_by": person(x.get("paid_by_email")), "paid_at": x.get("paid_at"),
                     "memo": x.get("manual_settlement_note") or "Paid on the old platform"}] if x["status"] == "paid" else []
        inv, lns = invoice_doc(x, vid=landlord_id, flow="payable", status="paid" if x["status"] == "paid" else "approved", lines=lines,
                               total=x["total"], paid=x["total"] if x["status"] == "paid" else 0.0, payments=payments,
                               pdf_name=f"Rent remittance {x['cycle']}.pdf", start=ends[0], end=ends[-1], coll="landlord_invoices")
        inv["rent_subtotal"], inv["reimbursable_total"] = x.get("rent_subtotal", x["total"]), x.get("reimbursable_total", 0.0)
        db.fin_invoices.insert_one(inv)
        if lns:
            db.fin_invoice_lines.insert_many(lns)
        n += 1
    log("landlord_invoices", "fin_invoices", len(rows), n)


def history(src, dst, landlord_id, build):
    rows, have = fetched(src), done(dst)
    docs = [{**build(x), "id": str(uuid.uuid4()), "vendor_id": landlord_id, "legacy_import": True, "legacy": legacy(src, x["id"])}
            for x in rows if x["id"] not in have]
    if docs:
        db[dst].insert_many(docs)
    db[dst].create_index([("vendor_id", 1), ("occurred_at", 1)])
    log(src, dst, len(rows), len(docs))


def main():
    if "--purge-test" in sys.argv:
        purge_test()
    landlord_id = vendors()
    labor_invoices(landlord_id)
    rent_invoices(landlord_id)
    inv_ids = {i["legacy"]["source_id"]: i["id"] for i in db.fin_invoices.find({"legacy_import": True}, {"id": 1, "legacy.source_id": 1})}
    history("landlord_reimbursables", "fin_landlord_reimbursables", landlord_id, lambda r: {
        "occurred_at": r["date"], "amount": r["amount"], "description": r["description"], "status": r["status"],
        "applied_invoice_id": inv_ids.get(r.get("applied_invoice_id")), "applied_at": r.get("applied_at"),
        "created_by": person(r.get("created_by_email")), "created_at": r.get("created_at")})
    history("escrow_landlord_ledger", "fin_landlord_escrow", landlord_id, lambda e: {
        "occurred_at": e.get("occurred_at"), "kind": e["kind"], "amount": e["amount"], "resident_id": e.get("resident_id"),
        "resident_name": e.get("resident_name"), "employer_name": e.get("employer_name"), "cycle": e.get("cycle"),
        "source": e.get("source"), "notes": e.get("notes"), "legacy_paycheck_id": e.get("paycheck_id"), "created_at": e.get("created_at")})


if __name__ == "__main__":
    main()
