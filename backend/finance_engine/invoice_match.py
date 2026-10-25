"""Match employer labor invoices to employer paychecks (not self-logged): same resident, the invoice line's resident pay equals
the paycheck gross to the cent, invoice work period ending within 7 days of the pay period end. A single clear match is
linked automatically (paycheck.invoice_id / invoice_line_id); ties are left for the super admin. Linked paychecks then
show the invoice's paid / waiting status on the rent and case management cards."""
from collections import defaultdict
from datetime import date

from fastapi import APIRouter, Depends

from .common import C, actor, new_id, now, require_super

SELF = ("self-reported", "self reported", "resident portal")


def _d(v):
    try:
        return date.fromisoformat(str(v)[:10])
    except (TypeError, ValueError):
        return None


def self_logged(p: dict) -> bool:
    return not p.get("employer") or any(s in p["employer"].lower() for s in SELF)


async def scan(db) -> dict:
    inv = {i["id"]: i async for i in db[C["invoices"]].find({"flow": "receivable", "status": {"$ne": "voided"}, "voided": {"$ne": True}, "archived": {"$ne": True}},
                                                             {"_id": 0, "id": 1, "status": 1, "period_start": 1, "period_end": 1, "invoice_date": 1, "invoice_number": 1})}
    lines = [x async for x in db[C["invoice_lines"]].find({"invoice_id": {"$in": list(inv)}, "resident_id": {"$ne": None}, "line_pay": {"$gt": 0}},
                                                          {"_id": 0, "id": 1, "invoice_id": 1, "resident_id": 1, "resident_name": 1, "line_pay": 1, "paycheck_id": 1})]
    pcs = [p async for p in db[C["paychecks"]].find({"status": "verified", "archived": {"$ne": True}},
                                                    {"_id": 0, "id": 1, "resident_id": 1, "gross_amount": 1, "employer": 1, "pay_period_end": 1, "invoice_id": 1, "invoice_line_id": 1})]
    taken = {p["invoice_line_id"] for p in pcs if p.get("invoice_line_id")} | {x["id"] for x in lines if x.get("paycheck_id")}
    by_res = defaultdict(list)
    for x in lines:
        if x["id"] not in taken:
            by_res[x["resident_id"]].append(x)
    sure, review = [], []
    for p in pcs:
        if p.get("invoice_id") or self_logged(p) or not _d(p.get("pay_period_end")):
            continue
        pe = _d(p["pay_period_end"])
        cands = []
        for x in by_res.get(p["resident_id"], []):
            end = _d(inv[x["invoice_id"]].get("period_end")) or _d(inv[x["invoice_id"]].get("invoice_date"))
            if end and abs(round(x["line_pay"], 2) - round(p["gross_amount"], 2)) < 0.005 and abs((end - pe).days) <= 7:
                cands.append((abs((end - pe).days), x))
        if not cands:
            continue
        cands.sort(key=lambda z: z[0])
        best = [x for d, x in cands if d == cands[0][0]]
        item = {"paycheck_id": p["id"], "resident_id": p["resident_id"], "resident": cands[0][1].get("resident_name") or "—", "employer": p["employer"], "gross": round(p["gross_amount"], 2), "pay_period_end": p["pay_period_end"],
                "candidates": [{"invoice_id": x["invoice_id"], "invoice_number": inv[x["invoice_id"]].get("invoice_number"), "line_id": x["id"],
                                "status": inv[x["invoice_id"]]["status"], "period_end": inv[x["invoice_id"]].get("period_end"), "days_apart": d} for d, x in cands]}
        (sure if len(best) == 1 else review).append(item)
    used = defaultdict(list)
    for it in sure:
        used[it["candidates"][0]["line_id"]].append(it)
    clash = {k for k, v in used.items() if len(v) > 1}
    review += [it for it in sure if it["candidates"][0]["line_id"] in clash]
    sure = [it for it in sure if it["candidates"][0]["line_id"] not in clash]
    return {"sure": sure, "review": review}


async def link_exact(db, user: dict | None = None) -> dict:
    """Link every single clear match. Safe to run again: linked paychecks and lines are skipped."""
    res = await scan(db)
    by = actor(user) if user else {"name": "System · invoice match"}
    for it in res["sure"]:
        c = it["candidates"][0]
        await db[C["paychecks"]].update_one({"id": it["paycheck_id"], "invoice_id": {"$in": [None, ""]}},
                                            {"$set": {"invoice_id": c["invoice_id"], "invoice_line_id": c["line_id"], "invoice_link": {"by": by, "at": now(), "how": "exact amount, same resident, pay week"}}})
        await db[C["invoice_lines"]].update_one({"id": c["line_id"]}, {"$set": {"paycheck_id": it["paycheck_id"]}})
    if res["sure"]:
        await db.fin_audit_log.insert_one({"id": new_id(), "action": "invoice_paycheck_auto_link", "by": by, "at": now(), "count": len(res["sure"]),
                                           "links": [{"paycheck_id": x["paycheck_id"], "line_id": x["candidates"][0]["line_id"]} for x in res["sure"]]})
    return {"linked": len(res["sure"]), "review": res["review"]}


def build(db, get_user) -> APIRouter:
    r = APIRouter(prefix="/fin/flow/invoice-match", tags=["finance-flow"])

    @r.post("")
    async def run(user=Depends(get_user)):
        require_super(user, "match vendor invoices to paychecks")
        out = await link_exact(db, user)
        linked = await db[C["paychecks"]].count_documents({"invoice_id": {"$nin": [None, ""]}, "archived": {"$ne": True}})
        return {**out, "total_linked": linked}

    return r
