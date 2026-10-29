"""TEA Organization Ledger: TEA's own view of employer invoices — billed, collected, passed on to residents and still held.
Read-only. Weeks are invoice work weeks (Friday); each amount counts in the month it happened."""
from collections import defaultdict
from datetime import date

from fastapi import APIRouter, Depends

from .common import C, require_super
from .dues import friday

LIVE_INV = {"flow": "receivable", "status": {"$in": ["submitted", "approved", "paid"]}, "voided": {"$ne": True}, "archived": {"$ne": True}}


def _d(v) -> str:
    return str(v or "")[:10]


def _week(inv: dict) -> str:
    try:
        return friday(date.fromisoformat(_d(inv.get("period_end") or inv.get("invoice_date")))).isoformat()
    except ValueError:
        return ""


def _kept(p: dict) -> float:
    s = p.get("split") or {}
    return round((s.get("rent") or 0) + (s.get("case_management") or 0), 2)


async def _load(db):
    invs = await db[C["invoices"]].find(LIVE_INV, {"_id": 0, "history": 0, "legacy": 0}).to_list(20000)
    vendors = {v["id"]: v.get("name") async for v in db[C["vendors"]].find({}, {"_id": 0, "id": 1, "name": 1})}
    by_id = {i["id"]: i for i in invs}
    by_short = {**{i["id"][:8].upper(): i for i in invs}, **{str(i.get("invoice_number") or "").upper(): i for i in invs}}
    pcs = defaultdict(list)
    q = {"status": "verified", "archived": {"$ne": True}, "$or": [{"invoice_id": {"$nin": [None, ""]}}, {"source_info.kind": "invoice"}]}
    async for p in db[C["paychecks"]].find(q, {"_id": 0, "history": 0, "legacy": 0}):
        inv = by_id.get(p.get("invoice_id")) or by_short.get(str((p.get("source_info") or {}).get("invoice_short_id") or "").upper())
        if inv:
            pcs[inv["id"]].append(p)
    lines = defaultdict(list)
    async for ln in db[C["invoice_lines"]].find({"invoice_id": {"$in": list(by_id)}}, {"_id": 0}):
        lines[ln["invoice_id"]].append(ln)
    return invs, vendors, pcs, lines


def _payments(inv: dict) -> list:
    return [(_d(x.get("received_on") or x.get("paid_at")), x.get("amount") or 0) for x in inv.get("payments") or [] if not x.get("reversed")]


def _residents(inv: dict, vendor: str, pcs: list, lines: list) -> list:
    paid = (inv.get("paid_amount") or 0) >= (inv.get("total_amount") or 0) > 0 or inv.get("status") == "paid"
    by_res = defaultdict(list)
    for p in pcs:
        by_res[p["resident_id"]].append(p)
    out = []
    for rid in {*(ln["resident_id"] for ln in lines), *by_res}:
        ln = [x for x in lines if x["resident_id"] == rid]
        ps = by_res.get(rid, [])
        gross = round(sum(p.get("gross_amount") or 0 for p in ps), 2)
        rent = round(sum((p.get("split") or {}).get("rent") or 0 for p in ps), 2)
        cm = round(sum((p.get("split") or {}).get("case_management") or 0 for p in ps), 2)
        out.append({"resident_id": rid, "name": (ln[0].get("resident_name") if ln else None), "invoice_id": inv["id"], "invoice_number": inv.get("invoice_number"),
                    "vendor": vendor, "billed": round(sum(x.get("line_bill") or 0 for x in ln), 2), "gross": gross, "rent": rent, "case_management": cm,
                    "distributed": round(gross - rent - cm, 2), "has_paycheck": bool(ps), "status": "received" if paid else "waiting"})
    return out


def build(db, get_user) -> APIRouter:
    r = APIRouter(prefix="/fin/org-ledger", tags=["finance-org-ledger"])

    @r.get("")
    async def org_ledger(month: str | None = None, user=Depends(get_user)):
        require_super(user, "view the TEA Organization Ledger")
        invs, vendors, pcs, lines = await _load(db)
        events = []  # (month, week, column, amount)
        for inv in invs:
            wk = _week(inv)
            events.append((_d(inv.get("invoice_date"))[:7], wk, "invoiced", inv.get("total_amount") or 0))
            events += [(d[:7], wk, "received", a) for d, a in _payments(inv)]
            events += [(_d(p.get("pay_date") or p.get("pay_period_end"))[:7], wk, "distributed", (p.get("gross_amount") or 0) - _kept(p)) for p in pcs.get(inv["id"], [])]
        months = sorted({m for m, *_ in events if m})
        month = month or (months[-1] if months else date.today().isoformat()[:7])
        weeks = defaultdict(lambda: {"invoiced": 0.0, "received": 0.0, "distributed": 0.0})
        for m, wk, col, amt in events:
            if m == month:
                weeks[wk][col] += amt
        inv_by_week = defaultdict(list)
        for inv in invs:
            inv_by_week[_week(inv)].append(inv)
        rows = []
        for wk in sorted(weeks, reverse=True):
            w = {k: round(v, 2) for k, v in weeks[wk].items()}
            res = [x for inv in inv_by_week[wk] for x in _residents(inv, vendors.get(inv.get("vendor_id")), pcs.get(inv["id"], []), lines.get(inv["id"], []))]
            rows.append({"week": wk, **w, "net": round(w["received"] - w["distributed"], 2), "residents": sorted(res, key=lambda x: (x["status"], x["name"] or "")),
                         "invoices": [{"id": i["id"], "invoice_number": i.get("invoice_number"), "vendor": vendors.get(i.get("vendor_id")), "status": i.get("status"),
                                       "total_amount": i.get("total_amount"), "paid_amount": i.get("paid_amount") or 0} for i in inv_by_week[wk]]})
        tot = {k: round(sum(x[k] for x in rows), 2) for k in ("invoiced", "received", "distributed")}
        return {"month": month, "months": months, "totals": {**tot, "held": round(tot["received"] - tot["distributed"], 2)}, "weeks": rows}

    return r
