"""The employer invoice is the source of truth for a resident's pay. A self-logged paycheck (resident portal / self-reported)
for the same resident and the same pay week as an invoice line is deleted (ledger entries reversed first, deletion
logged), and self-reported lines on the monthly statements for that week are taken out of the report. Same pay week =
the pay period ends within 3 days of the invoice's work-week end (employers end weeks on different weekdays)."""
import logging
from collections import defaultdict
from datetime import date

from .common import C, new_id, now
from .invoice_match import SELF

log = logging.getLogger("invoice_truth")
SYSTEM = {"id": "system:invoice-truth", "name": "System · invoice is source of truth", "role": "super_admin"}
DAYS = 3


def _d(v):
    try:
        return date.fromisoformat(str(v)[:10])
    except (TypeError, ValueError):
        return None


def _self(text: str) -> bool:
    t = (text or "").lower()
    return any(s in t for s in SELF)


async def _weeks(db) -> dict:
    """resident_id → [(work-week end, invoice #)] for every live employer invoice line."""
    inv = {i["id"]: i async for i in db[C["invoices"]].find({"flow": "receivable", "status": {"$ne": "voided"}, "voided": {"$ne": True}, "stipend": {"$ne": True}},
                                                             {"_id": 0, "id": 1, "period_end": 1, "invoice_date": 1, "invoice_number": 1})}
    out = defaultdict(list)
    async for ln in db[C["invoice_lines"]].find({"invoice_id": {"$in": list(inv)}, "resident_id": {"$ne": None}}, {"_id": 0, "invoice_id": 1, "resident_id": 1}):
        i = inv[ln["invoice_id"]]
        end = _d(i.get("period_end")) or _d(i.get("invoice_date"))
        if end:
            out[ln["resident_id"]].append((end, i.get("invoice_number")))
    return out


def _hit(weeks: list, d) -> str | None:
    return next((f"#{n}" for end, n in weeks if d and abs((end - d).days) <= DAYS), None)


async def plan(db) -> dict:
    weeks = await _weeks(db)
    pcs = []
    async for p in db[C["paychecks"]].find({"archived": {"$ne": True}}, {"_id": 0, "id": 1, "resident_id": 1, "employer": 1, "pay_period_end": 1, "gross_amount": 1, "invoice_id": 1}):
        if not p.get("invoice_id") and _self(p.get("employer")):
            inv = _hit(weeks.get(p["resident_id"], []), _d(p.get("pay_period_end")))
            if inv:
                pcs.append({**p, "invoice": inv})
    from .statements import COLL, _norm, _residents  # noqa: PLC0415
    by_name = await _residents(db)
    lines = []
    async for st in db[COLL].find({"status": "ready", "archived": {"$ne": True}}, {"_id": 0, "id": 1, "lines": 1}):
        refs = defaultdict(list)
        for x in st["lines"]:
            if not x.get("removed") and _self(x.get("description")) and x.get("resident"):
                r = by_name.get(_norm(x["resident"]))
                inv = r and _hit(weeks.get(r["id"], []), _d(x.get("date_earned")))
                if inv:
                    refs[(x.get("reference") or f"n{x['n']}")].append((x["n"], inv))
        for ref, ns in refs.items():
            grp = [y["n"] for y in st["lines"] if (y.get("reference") or f"n{y['n']}") == ref] if not ref.startswith("n") else [n for n, _ in ns]
            lines.append({"statement_id": st["id"], "reference": ref, "lines": grp, "invoice": ns[0][1]})
    return {"paychecks": pcs, "statement_lines": lines}


async def run(db, user: dict | None = None) -> dict:
    from .statements import COLL, _remove  # noqa: PLC0415
    user = user or SYSTEM
    p = await plan(db)
    done, errors = [], []
    for pc in p["paychecks"]:
        try:
            await _remove(db, user, {"app": {"kind": "paychecks", "id": pc["id"]}}, "delete",
                          f"Self-logged paycheck replaced by employer invoice {pc['invoice']} for the same pay week (invoice is the source of truth)")
            done.append({"paycheck_id": pc["id"], "resident_id": pc["resident_id"], "gross": pc.get("gross_amount"), "pay_period_end": pc.get("pay_period_end"), "invoice": pc["invoice"]})
        except Exception as e:  # noqa: BLE001 — report and continue
            errors.append({"paycheck_id": pc["id"], "error": str(getattr(e, "detail", e))[:200]})
    mark = {"at": now(), "by": {"id": user["id"], "name": user["name"]}, "reason": "Self-reported line replaced by the employer invoice for the same pay week"}
    for g in p["statement_lines"]:
        st = await db[COLL].find_one({"id": g["statement_id"]}, {"_id": 0, "lines": 1})
        for x in st["lines"]:
            if x["n"] in g["lines"] and not x.get("removed"):
                x["removed"] = {**mark, "invoice": g["invoice"]}
        await db[COLL].update_one({"id": g["statement_id"]}, {"$set": {"lines": st["lines"]}, "$push": {"log": {"action": "remove_lines", "lines": g["lines"], "note": mark["reason"],
                                                                                                                   "by": mark["by"], "at": now(), "via": "invoice_truth"}}})
    out = {"paychecks_deleted": len(done), "statement_groups_removed": len(p["statement_lines"]), "errors": errors}
    if done or p["statement_lines"] or errors:
        await db.fin_audit_log.insert_one({"id": new_id(), "action": "invoice_truth", "by": mark["by"], "at": now(), **out, "paychecks": done, "statement_lines": p["statement_lines"]})
        log.info("Invoice source of truth: %s", out)
    return out

