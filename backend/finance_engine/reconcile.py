"""Live reconcile with the old portal: today's paychecks and ledger vs the old portal's all-time figures, with the suspects that explain any gap."""
from datetime import date

from fastapi import APIRouter, Depends, HTTPException

from .common import C, resident_or_404

ROWS = [("gross", "Gross pay", "gross_earnings_all_time"), ("rent", "Rent paid", "rent_paid_all_time"),
        ("case_management", "Case management paid", "case_mgt_paid_all_time"), ("loan", "Line of credit balance", "loan_balance_current"),
        ("savings", "Savings balance", "savings_bucket_balance")]
EXPLAIN_SYS = ("You walk TEA staff through reconciling one resident's money with the old portal, on ONE panel. Only the sections listed in "
               "sections_on_panel exist; never mention any other. The gap must reach exactly $0.00. Reply ONLY with JSON "
               "{\"steps\": [\"...\"]}: 2-5 short steps naming the exact paycheck (dates and amount) and button to press, using only the data given.")


async def reconcile(db, rid: str) -> dict:
    s = await db.fin_legacy_summaries.find_one({"resident_id": rid}, {"_id": 0, "old_portal": 1, "portal_fetched_at": 1})
    if not s:
        return {"has_legacy": False}
    old = s.get("old_portal") or {}
    if all(v is None for v in old.values()):  # this resident wasn't in the old-portal balance export
        return {"has_legacy": False}
    cut = s.get("portal_fetched_at") or "9999"
    alln = await db[C["paychecks"]].find({"resident_id": rid, "status": {"$ne": "voided"}, "archived": {"$ne": True}}, {"_id": 0}).sort("pay_period_end", 1).to_list(2000)
    # the old portal is a snapshot: compare only what existed then (imported or logged before it was taken)
    pcs = [p for p in alln if p.get("legacy_backfill") or (p.get("created_at") or "") <= cut]
    back = [t for p in pcs if p.get("legacy_backfill") for t in p.get("ledger_txn_ids") or []]
    bal = {}
    async for t in db[C["transactions"]].find({"resident_id": rid, "excluded_from_balance": {"$ne": True}, "$or": [{"created_at": {"$lte": cut}}, {"id": {"$in": back}}]},
                                              {"_id": 0, "bucket": 1, "amount": 1, "direction": 1}):
        bal[t["bucket"]] = bal.get(t["bucket"], 0) + (t["amount"] if t["direction"] == "credit" else -t["amount"])
    now = {"gross": sum(p.get("gross_amount") or 0 for p in pcs), "rent": sum((p.get("split") or {}).get("rent") or 0 for p in pcs),
           "case_management": sum((p.get("split") or {}).get("case_management") or 0 for p in pcs), "loan": -bal.get("loan", 0), "savings": bal.get("savings", 0)}
    rows = []
    for key, label, ok in ROWS:
        if old.get(ok) is None:
            continue
        o, n = round(old[ok], 2), round(now[key], 2)
        rows.append({"key": key, "label": label, "old": o, "now": n, "diff": round(n - o, 2)})
    rank = {"verified": 0, "flagged": 1, "pending_verification": 2}
    dupes, extra_ids = [], set()
    for i, a in enumerate(pcs):
        for b in pcs[i + 1:]:
            ia, ib = (a.get("source_info") or {}).get("invoice_id"), (b.get("source_info") or {}).get("invoice_id")
            if a["id"] in extra_ids or b["id"] in extra_ids or (ia and ib and ia != ib):
                continue
            if abs((a.get("gross_amount") or 0) - (b.get("gross_amount") or 0)) < 0.01 and \
               abs((date.fromisoformat(a["pay_period_end"]) - date.fromisoformat(b["pay_period_end"])).days) <= 3:
                keep, extra = sorted((a, b), key=lambda p: (rank.get(p["status"], 3), not (p.get("source_info") or {}).get("invoice_id")))
                extra_ids.add(extra["id"])
                dupes.append({"keep": keep, "extra": extra})
    pending = [p for p in pcs if p["status"] in ("pending_verification", "flagged") and p["id"] not in extra_ids]
    fixes = await db.fin_dues_week_fixes.find({"resident_id": rid}, {"_id": 0, "id": 1, "action": 1, "week": 1, "source_week": 1, "target_week": 1, "rent": 1, "cm": 1,
                                                                    "kinds": 1, "note": 1, "by": 1, "at": 1}).sort("at", -1).to_list(200)
    return {"has_legacy": True, "rows": rows, "matches": all(r["diff"] == 0 for r in rows), "gap": next((x["diff"] for x in rows if x["key"] == "gross"), 0),
            "duplicates": dupes, "pending": pending, "paychecks": pcs[::-1], "count": len(pcs), "snapshot_at": cut[:10],
            "after_snapshot": len(alln) - len(pcs), "week_fixes": fixes}


def build(db, get_user) -> APIRouter:
    r = APIRouter(prefix="/fin/residents", tags=["finance-engine"])

    @r.get("/{rid}/reconcile")
    async def get_reconcile(rid: str, user=Depends(get_user)):
        from platform_settings import OLD_PORTAL, get_flag  # noqa: PLC0415
        if user.get("role") == "partner_user" or not await get_flag(db, OLD_PORTAL):
            return {"disabled": True, "has_legacy": False}
        await resident_or_404(db, rid)
        return await reconcile(db, rid)

    @r.post("/{rid}/reconcile/explain")
    async def explain(rid: str, user=Depends(get_user)):
        import json  # noqa: PLC0415
        from platform_settings import OLD_PORTAL, get_flag  # noqa: PLC0415
        from resident_engine.session_help import ask_json  # noqa: PLC0415
        if user.get("role") == "partner_user" or not await get_flag(db, OLD_PORTAL):
            raise HTTPException(status_code=404, detail="The old-portal comparison is turned off")
        await resident_or_404(db, rid)
        d = await reconcile(db, rid)
        if not d.get("has_legacy"):
            return {"steps": ["There's no old-portal figure to compare for this resident."]}
        gross = next((x["diff"] for x in d["rows"] if x["key"] == "gross"), 0)
        slim = {"sections_on_panel": ["table", "every paycheck (Edit/Correct)"] + (["likely duplicates (Void)"] if d["duplicates"] else [])
                + (["pending/flagged (Edit, Verify)"] if d["pending"] else []) + (["Log missing paycheck form"] if gross < 0 else []), "table": d.get("rows"), "duplicates": [{k: {f: x[k].get(f) for f in ("pay_period_start", "pay_period_end", "gross_amount", "status")} for k in ("keep", "extra")} for x in d.get("duplicates", [])],
                "pending": [{f: p.get(f) for f in ("pay_period_start", "pay_period_end", "gross_amount", "status")} for p in d.get("pending", [])],
                "paychecks": [{f: p.get(f) for f in ("pay_period_start", "pay_period_end", "gross_amount", "status")} | {"split": p.get("split")} for p in d.get("paychecks", [])[:40]]}
        out = await ask_json(EXPLAIN_SYS, json.dumps(slim, default=str)[:7000])
        return {"steps": [str(x) for x in out.get("steps") or []][:5]}

    return r
