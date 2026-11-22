"""PACT Fees by the Friday the money came in (Sat → Fri midnight, Eastern), for the Financial Admin board. A 2-week check
counts both weeks' PACT Fees in the week it was received; unpaid employer invoices make up the 'Total admin waiting' (owner, Nov 2026)."""
from collections import defaultdict
from datetime import date

from .common import C
from .dues import CM, RENT, _d, friday
from .flow import _et

FIRST = date(2026, 11, 13)  # the Financial Admin started Sat Nov 7 · her first Friday


def _weeks(i: dict, line: dict) -> int:
    if line.get("covers_week"):
        return 1
    a, b = _d(i.get("period_start")), _d(i.get("period_end"))
    return max(1, round(((b - a).days + 1) / 7)) if a and b and b >= a else 1


def _got_on(i: dict) -> date | None:
    live = [p for p in i.get("payments") or [] if not p.get("reversed")]
    p = live[-1] if live else {}
    if p.get("received_on"):
        return _d(p["received_on"])
    ts = p.get("paid_at") or i.get("paid_at")
    return _et(ts) if ts else None


async def collected(db) -> dict:
    """{"got": {(resident_id, friday): pact}, "waiting": {resident_id: pact}} — from employer invoices and self-logged paychecks."""
    from .selflog_undo import pay_week  # noqa: PLC0415
    lines = await db[C["invoice_lines"]].find({"resident_id": {"$ne": None}}, {"_id": 0, "resident_id": 1, "invoice_id": 1, "line_pay": 1, "covers_week": 1}).to_list(50000)
    inv = {i["id"]: i async for i in db[C["invoices"]].find({"id": {"$in": list({x["invoice_id"] for x in lines})}, "flow": "receivable", "status": {"$in": ["approved", "paid"]},
                                                              "voided": {"$ne": True}}, {"_id": 0, "id": 1, "status": 1, "period_start": 1, "period_end": 1, "invoice_date": 1,
                                                                                         "pay_week_override": 1, "payments": 1, "paid_at": 1})}
    groups, worked = defaultdict(list), defaultdict(list)
    for x in lines:
        i = inv.get(x["invoice_id"])
        if not i:
            continue
        end = _d(i.get("period_end")) or _d(i.get("invoice_date"))
        if end:
            worked[x["resident_id"]].append((_d(i.get("period_start")) or end, end))
        wk = pay_week({**i, "pay_week_override": x["covers_week"]} if x.get("covers_week") else i)
        groups[(x["resident_id"], wk)].append((x.get("line_pay") or 0, _weeks(i, x), i))
    got, waiting = defaultdict(float), defaultdict(float)
    for (rid, wk), items in groups.items():
        g, k = sum(a for a, _, _ in items), max(n for _, n, _ in items)
        need = CM * k if g >= (CM + RENT) * k - 0.005 else round(0.35 * g, 2)  # full weeks: $125 each · short: the 35% Safety Floor
        for amt, _, i in sorted(items, key=lambda z: -z[0]):
            take = min(amt, need)
            need -= take
            if i["status"] == "paid":
                on = _got_on(i)
                if on:
                    got[(rid, friday(on))] += take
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
        got[(p["resident_id"], friday(on))] += cm
    return {"got": got, "waiting": waiting}
