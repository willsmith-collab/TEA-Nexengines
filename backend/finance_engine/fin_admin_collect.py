"""PACT Fees by the Friday the money came in (Sat → Fri midnight, Eastern), for the Financial Admin board. A 2-week check
counts both weeks' PACT Fees in the week it was received; unpaid employer invoices make up the 'Total admin waiting' (owner, Nov 2026)."""
from collections import defaultdict
from datetime import date, timedelta

from .common import C
from .dues import CM, RENT, _d, friday
from .flow import _et

START = date(2026, 11, 6)  # the Financial Admin is paid for PACT collected from Fri Nov 6 on
INV_START = date(2026, 11, 13)  # employer invoices count only if created and paid on/after Fri Nov 13; cash collected counts from Nov 6
FIRST = START  # her first board Friday


def _weeks(i: dict, line: dict) -> int:
    if line.get("covers_week"):
        return 1
    a, b = _d(i.get("period_start")), _d(i.get("period_end"))
    return max(1, round(((b - a).days + 1) / 7)) if a and b and b >= a else 1


def _got_on(i: dict) -> list:
    """[(date, share)] — each live payment's share of what the employer paid, on the day it came in."""
    live = [p for p in i.get("payments") or [] if not p.get("reversed") and (p.get("amount") or 0) > 0]
    tot = sum(p["amount"] for p in live)
    out = [(_d(p["received_on"]) if p.get("received_on") else _et(p["paid_at"]) if p.get("paid_at") else None, p["amount"] / tot) for p in live]
    out = [(d, s) for d, s in out if d]
    return out or ([(_et(i["paid_at"]), 1.0)] if i.get("paid_at") else [])


async def collected(db) -> dict:
    """{"got": {(resident_id, friday): pact}, "waiting": {resident_id: pact}} — from employer invoices and self-logged paychecks."""
    from .selflog_undo import pay_week  # noqa: PLC0415
    lines = await db[C["invoice_lines"]].find({"resident_id": {"$ne": None}}, {"_id": 0, "id": 1, "resident_id": 1, "invoice_id": 1, "line_pay": 1, "covers_week": 1}).to_list(50000)
    inv = {i["id"]: i async for i in db[C["invoices"]].find({"id": {"$in": list({x["invoice_id"] for x in lines})}, "flow": "receivable", "status": {"$in": ["approved", "paid"]},
                                                              "voided": {"$ne": True}, "stipend": {"$ne": True}}, {"_id": 0, "id": 1, "status": 1, "period_start": 1, "period_end": 1, "invoice_date": 1,
                                                                                         "pay_week_override": 1, "payments": 1, "paid_at": 1, "created_at": 1})}
    by_line, by_inv = {}, defaultdict(list)  # the paycheck split is what was actually taken as PACT Fee (Cash in Hand, Rent, LOC never count)
    async for p in db[C["paychecks"]].find({"invoice_id": {"$in": list(inv)}, "status": {"$ne": "voided"}, "archived": {"$ne": True}},
                                           {"_id": 0, "resident_id": 1, "invoice_id": 1, "status": 1, "split.case_management": 1, "source_info.line_id": 1}).sort("status", -1):
        cm = (p.get("split") or {}).get("case_management") or 0
        lid = (p.get("source_info") or {}).get("line_id")
        if lid:
            by_line.setdefault(lid, cm)
        by_inv[(p["invoice_id"], p["resident_id"])].append(cm)
    groups, worked = defaultdict(list), defaultdict(list)
    for x in lines:
        i = inv.get(x["invoice_id"])
        if not i:
            continue
        end = _d(i.get("period_end")) or _d(i.get("invoice_date"))
        if end:
            worked[x["resident_id"]].append((_d(i.get("period_start")) or end, end))
        wk = pay_week({**i, "pay_week_override": x["covers_week"]} if x.get("covers_week") else i)
        cm = by_line.get(x.get("id"))
        if cm is None and len(by_inv.get((i["id"], x["resident_id"]), [])) == 1:
            cm = by_inv[(i["id"], x["resident_id"])][0]
        groups[(x["resident_id"], wk)].append((x.get("line_pay") or 0, _weeks(i, x), i, cm))
    got, waiting, covered = defaultdict(float), defaultdict(float), set()
    for (rid, wk), items in groups.items():
        g, k = sum(z[0] for z in items), max(z[1] for z in items)
        covered |= {(rid, wk - timedelta(weeks=j)) for j in range(k)} if wk else set()
        need = CM * k if g >= (CM + RENT) * k - 0.005 else round(0.35 * g, 2)  # full weeks: $125 each · short: the 35% Safety Floor
        for amt, _, i, cm in sorted(items, key=lambda z: -z[0]):
            take = min(amt, need) if cm is None else cm  # no paycheck yet: the ledger's own PACT rule
            need -= take
            if not (_et(i.get("created_at")) or date.min) >= INV_START:
                continue  # invoices created before Fri Nov 13 never count
            if i["status"] == "paid":
                for on, share in _got_on(i):
                    if on >= INV_START:
                        got[(rid, friday(on))] += take * share
            elif wk and wk >= FIRST:  # work from her start on
                waiting[rid] += take
    q = {"status": "verified", "archived": {"$ne": True}, "legacy_import": {"$ne": True}, "invoice_id": None, "invoice_pending": {"$ne": True}, "source_info.kind": {"$ne": "invoice"}}
    async for p in db[C["paychecks"]].find(q, {"_id": 0, "resident_id": 1, "split": 1, "pay_period_end": 1, "vendor_status": 1, "vendor_received_at": 1, "received_at": 1, "verified_at": 1, "created_at": 1}):
        cm, pe = (p.get("split") or {}).get("case_management") or 0, _d(p.get("pay_period_end"))
        if cm <= 0 or (pe and any(a <= pe <= b for a, b in worked.get(p["resident_id"], []))):
            continue
        if p.get("vendor_status") == "waiting":
            if pe and friday(pe) >= FIRST:
                waiting[p["resident_id"]] += cm
            continue
        on = _d(p["vendor_received_at"]) if p.get("vendor_received_at") else _et(p.get("received_at") or p.get("verified_at") or p["created_at"])
        if on >= START:
            got[(p["resident_id"], friday(on))] += cm
    return {"got": got, "waiting": waiting, "covered": covered}
