"""Problems Inbox: every open flag across the platform, computed live from the records (so it clears itself when fixed)."""
from datetime import datetime, timezone

from fastapi import APIRouter, Depends

from resident_engine.lifepass import _due_at

ACTIVE = {"status": {"$ne": "archived"}}


async def collect(db) -> list:
    res = {r["id"]: r async for r in db.re_residents.find(ACTIVE, {"_id": 0, "id": 1, "first_name": 1, "last_name": 1,
                                                                  "program_agreement_signed_at": 1, "pin_hash": 1, "created_at": 1})}
    name = lambda rid: (f"{res[rid]['first_name']} {res[rid]['last_name']}" if rid in res else None)  # noqa: E731
    out = []

    def add(code, pid, title, detail, rid=None, since=None, **ctx):
        out.append({"id": f"{code}:{pid}", "code": code, "title": title, "detail": detail, "resident_id": rid,
                    "resident_name": name(rid) if rid else None, "since": since, "ctx": {"residentId": rid, **ctx}})

    async for p in db.fin_paychecks.find({"status": "flagged", "archived": {"$ne": True}, "resident_id": {"$in": list(res)}}, {"_id": 0}):
        dup = (p.get("notes") or "").startswith("Likely duplicate")
        add("paycheck_duplicate" if dup else "paycheck_flagged", p["id"], "Paycheck looks like a duplicate" if dup else "Paycheck flagged",
            f"{p.get('employer') or 'Paycheck'} · {p['pay_period_start']} → {p['pay_period_end']} · ${p.get('gross_amount', 0):,.2f} · {p.get('notes') or ''}",
            p["resident_id"], p.get("updated_at") or p.get("self_reported_at"), paycheckId=p["id"])
    async for c in db.fin_clearinghouse.find({"status": "flagged", "archived": {"$ne": True}}, {"_id": 0}):
        add("clearinghouse_flagged", c["id"], "Clearinghouse period flagged", f"{c.get('label')} · {c.get('flag_reason') or ''}", since=c.get("updated_at"))
    async for i in db.fin_invoices.find({"archived": {"$ne": True}, "$expr": {"$gt": ["$paid_amount", "$total_amount"]}}, {"_id": 0}):
        add("invoice_overpaid", i["id"], "Invoice overpaid", f"{i.get('invoice_number') or 'Invoice'} · overpaid by ${i['paid_amount'] - i['total_amount']:,.2f}", since=i.get("updated_at"))
    now = datetime.now(timezone.utc)
    async for o in db.re_campus_checkouts.find({"returned_at": None, "archived": {"$ne": True}, "resident_id": {"$in": list(res)}}, {"_id": 0}):
        try:
            due = _due_at(o)
        except Exception:  # noqa: BLE001
            due = None
        if due and due < now:
            add("checkout_overdue", o["id"], "Past back-by time", f"Went to {o.get('destination') or 'unknown'} · back by {o.get('expected_return')}", o["resident_id"], o.get("left_at"))
    async for a in db.re_pillar_assignments.find({"status": "resident_submitted", "archived": {"$ne": True}, "resident_id": {"$in": list(res)}}, {"_id": 0}):
        add("pillar_review", a["id"], "Homework waiting for review", f"{a.get('node_snapshot', {}).get('title') or a.get('pillar_id')}", a["resident_id"], a.get("submitted_at"))
    async for h in db.re_homework_tasks.find({"status": "overdue", "archived": {"$ne": True}, "resident_id": {"$in": list(res)}}, {"_id": 0}):
        add("pillar_overdue", h["id"], "Homework overdue", f"{h.get('title') or h.get('pillar_id') or 'Homework'} · due {str(h.get('due_at'))[:10]}", h["resident_id"], h.get("due_at"))
    pts = {}
    async for x in db.re_conduct_ledger.find({"voided": {"$ne": True}, "archived": {"$ne": True}, "resident_id": {"$in": list(res)}}, {"_id": 0, "resident_id": 1, "points": 1}):
        pts[x["resident_id"]] = pts.get(x["resident_id"], 0) + (x.get("points") or 0)
    for rid, p in pts.items():
        if 100 - p < 50:
            add("conduct_low", rid, "Conduct score is low", f"Score {100 - p} of 100", rid)
    for rid, r in res.items():
        if not r.get("program_agreement_signed_at"):
            add("agreement_unsigned", rid, "Program agreement not signed", "No signed agreement on file", rid, r.get("created_at"))
        if not r.get("pin_hash"):
            add("no_pin", rid, "No Life Pass PIN", "Resident can't sign in to Life Pass with a PIN", rid, r.get("created_at"))
    return out


ORDER = ["checkout_overdue", "paycheck_flagged", "paycheck_duplicate", "invoice_overpaid", "clearinghouse_flagged", "pillar_review",
         "pillar_overdue", "conduct_low", "agreement_unsigned", "no_pin"]
_count = {}


async def open_count(db) -> int:
    """Cached count for the desktop card metric (60s)."""
    import time  # noqa: PLC0415
    if _count.get("exp", 0) < time.time():
        _count.update(n=len(await collect(db)), exp=time.time() + 60)
    return _count["n"]


def build(db, get_user) -> APIRouter:
    r = APIRouter(prefix="/problems", tags=["problems"])

    @r.get("")
    async def problems(user=Depends(get_user)):  # noqa: ARG001
        rows = await collect(db)
        rows.sort(key=lambda x: str(x.get("since") or ""), reverse=True)
        rows.sort(key=lambda x: ORDER.index(x["code"]) if x["code"] in ORDER else len(ORDER))
        counts = {}
        for x in rows:
            counts[x["code"]] = counts.get(x["code"], 0) + 1
        return {"problems": rows, "counts": counts, "total": len(rows)}

    @r.get("/duplicate/{pid}")
    async def duplicate(pid: str, user=Depends(get_user)):  # noqa: ARG001
        """Find the paycheck this one duplicates, and recommend which to remove and how."""
        from datetime import date  # noqa: PLC0415
        from fastapi import HTTPException  # noqa: PLC0415
        pc = await db.fin_paychecks.find_one({"id": pid}, {"_id": 0})
        if not pc:
            raise HTTPException(status_code=404, detail="Paycheck not found")
        d = lambda v: date.fromisoformat(str(v)[:10])  # noqa: E731
        posted = lambda p: bool(p.get("ledger_already_posted") or p.get("ledger_txn_ids") or p.get("status") == "verified")  # noqa: E731
        import re  # noqa: PLC0415
        hint = re.search(r"as the (\d{4}-\d{2}-\d{2}) paycheck \(.*?\$([\d,.]+)\)", pc.get("notes") or "")
        h_date, h_amt = (hint.group(1), float(hint.group(2).replace(",", "").rstrip("."))) if hint else (None, None)
        matches, archived = [], []
        async for o in db.fin_paychecks.find({"resident_id": pc["resident_id"], "id": {"$ne": pid}, "status": {"$ne": "voided"}}, {"_id": 0}):
            try:
                days = (min(d(pc["pay_period_end"]), d(o["pay_period_end"])) - max(d(pc["pay_period_start"]), d(o["pay_period_start"]))).days + 1
            except Exception:  # noqa: BLE001
                continue
            same_gross = abs((o.get("gross_amount") or 0) - (pc.get("gross_amount") or 0)) < 0.01
            named = h_amt is not None and abs((o.get("gross_amount") or 0) - h_amt) < 0.01 and abs((d(o["pay_period_end"]) - d(h_date)).days) <= 7
            if days < 4 and not (same_gross and days > 0) and not named:
                continue
            score = (100 - abs((d(o["pay_period_end"]) - d(h_date)).days) if named else 0) + max(days, 0) + (5 if same_gross else 0) + (2 if (o.get("employer") or "").lower() == (pc.get("employer") or "").lower() else 0)
            (archived if o.get("archived") else matches).append({**o, "overlap_days": days, "same_gross": same_gross, "posted": posted(o), "score": score})
        matches.sort(key=lambda m: -m["score"])
        archived.sort(key=lambda m: -m["score"])
        best = matches[0] if matches else None
        why, remove, keep = [], pc, best
        if best:
            why.append(f"Both cover the same work week ({best['overlap_days']} days overlap: {pc['pay_period_start']}→{pc['pay_period_end']} and {best['pay_period_start']}→{best['pay_period_end']})."
                       if best["overlap_days"] >= 4 else f"The flag note names this match: the {best['pay_period_end']} paycheck for ${best.get('gross_amount', 0):,.2f} (old-portal work weeks were shifted when imported).")
            why.append("Same gross pay." if best["same_gross"] else f"Gross differs: ${pc.get('gross_amount', 0):,.2f} vs ${best.get('gross_amount', 0):,.2f}.")
            if best.get("status") == "flagged" and pc.get("status") != "flagged":
                remove, keep = best, pc
            inv = lambda x: (x.get("source_info") or {}).get("kind") == "invoice"  # noqa: E731
            if inv(remove) != inv(keep):
                if inv(remove):
                    remove, keep = keep, remove
                why.append(f"Invoice paychecks take precedence: keep the one backed by labor invoice {(keep.get('source_info') or {}).get('invoice_short_id')}.")
            elif posted(remove) and not posted(keep):
                remove, keep = keep, remove
            label = "the flagged copy" if remove.get("status") == "flagged" else f"the {remove.get('status', '').replace('_', ' ')} copy"
            why.append(f"Remove {label} ({remove.get('employer') or 'paycheck'}, {remove.get('pay_period_start')}→{remove.get('pay_period_end')}, ${remove.get('gross_amount', 0):,.2f})."
                       + (" Its money is in the ledger, so archiving it also takes that money out of the balances." if posted(remove) else " It never posted to the ledger, so voiding it changes no balance."))
        return {"paycheck": {**pc, "posted": posted(pc)}, "matches": matches[:3], "archived_match": None if best else (archived[0] if archived else None),
                "recommendation": best and {"remove_id": remove["id"], "keep_id": keep["id"], "method": "archive" if posted(remove) else "void", "why": why}}

    return r
