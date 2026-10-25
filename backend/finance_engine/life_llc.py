"""LIFE LLC account: the difference between what an employer labor invoice bills and what the resident is paid (agency
margin) is booked to the organisation bucket 'life_llc' on the invoice's issue date, one row per invoice line, from
May 1, 2026. Voided invoices take their rows back out. Bills paid to LIFE LLC (statement 'Bill Pay · LIFE LLC') count as
money out of the account. sync() is idempotent: run at startup and after an invoice is created or voided."""
import logging

from .common import C, new_id, now, post_row, reverse_row

log = logging.getLogger("life_llc")
START = "2026-05-01"
TYPE = "life_llc_margin"
SYSTEM = {"id": "system:life-llc", "name": "System · LIFE LLC margin", "role": "super_admin"}


def _margin(ln: dict) -> float:
    if ln.get("agency_overhead") is not None:
        return round(ln["agency_overhead"], 2)
    if (ln.get("line_pay") or 0) > 0:
        return round((ln.get("line_total") or 0) - ln["line_pay"], 2)
    return 0.0  # old lines with no resident pay recorded: the margin can't be known, so nothing is booked


def _issued(inv: dict) -> str:
    return str(inv.get("invoice_date") or inv.get("period_end") or inv.get("created_at"))[:10]


async def sync(db, user: dict | None = None, invoice_id: str | None = None) -> dict:
    user = user or SYSTEM
    q = {"flow": "receivable"} | ({"id": invoice_id} if invoice_id else {})
    invs = {i["id"]: i async for i in db[C["invoices"]].find(q, {"_id": 0, "id": 1, "status": 1, "voided": 1, "invoice_number": 1, "invoice_date": 1,
                                                                 "period_end": 1, "created_at": 1, "vendor_name": 1, "vendor_id": 1})}
    lines = [x async for x in db[C["invoice_lines"]].find({"invoice_id": {"$in": list(invs)}}, {"_id": 0})]
    have = {x["reference_id"]: x async for x in db[C["transactions"]].find({"type": TYPE, "voided": {"$ne": True}, "void_of": None}, {"_id": 0})}
    added = removed = 0
    amount = 0.0
    for ln in lines:
        inv = invs[ln["invoice_id"]]
        d, m = _issued(inv), _margin(ln)
        live = inv.get("status") != "voided" and not inv.get("voided") and d >= START and m > 0.004
        row = have.get(ln["id"])
        if row and (not live or abs(row["amount"] - m) > 0.004):
            await reverse_row(db, user, row, "Invoice voided or changed", f"LIFE LLC margin reversed · invoice #{inv.get('invoice_number')}")
            removed += 1
            row = None
        if live and not row:
            who = ln.get("resident_name") or "resident"
            await post_row(db, user, resident_id=None, type=TYPE, bucket="life_llc", amount=m, direction="credit",
                           description=f"LIFE LLC margin · invoice #{inv.get('invoice_number')} · {who} · billed ${ln.get('line_total') or 0:,.2f} − pay ${ln.get('line_pay') or 0:,.2f}",
                           reference_id=ln["id"], reference_type="fin_invoice_lines", invoice_id=inv["id"], created_at=f"{d}T16:00:00+00:00",
                           effective_date=d, posted_at=now(), source_resident_id=ln.get("resident_id"))
            added += 1
            amount += m
    if added or removed:
        await db.fin_audit_log.insert_one({"id": new_id(), "action": "life_llc_sync", "by": {"id": user.get("id"), "name": user.get("name")}, "at": now(),
                                           "added": added, "removed": removed, "amount": round(amount, 2), "invoice_id": invoice_id})
        log.info("LIFE LLC margin sync: +%s rows ($%.2f), -%s rows", added, amount, removed)
    return {"added": added, "removed": removed, "amount": round(amount, 2)}
