"""TEA Organization Ledger: TEA's own view of employer invoices and self-pay paychecks — billed, collected, passed on to residents,
still held, and what's owed to the landlord. Rows are per resident per pay week; archived residents are left out entirely.
Each amount counts in the month it happened (or all-time). Rent/CM edits change the resident's real paycheck split too."""
from collections import defaultdict
from datetime import date

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from .common import C, actor, new_id, now, require_note, require_super
from .dues import friday
from .pc_truth import work_week

LIVE_INV = {"flow": "receivable", "status": {"$in": ["submitted", "approved", "paid"]}, "voided": {"$ne": True}, "archived": {"$ne": True}}
STD_RENT, STD_CM = 175.0, 125.0
ADJ = "fin_org_ledger_adj"


def _d(v) -> str:
    return str(v or "")[:10]


def _week(inv: dict) -> str:
    try:
        return friday(date.fromisoformat(_d(inv.get("period_end") or inv.get("invoice_date")))).isoformat()
    except ValueError:
        return ""


def _pc_date(p: dict) -> str:
    return _d(p.get("pay_date") or p.get("pay_period_end"))


def _sp(ps: list, k: str) -> float:
    return round(sum((p.get("split") or {}).get(k) or 0 for p in ps), 2)


async def _items(db) -> list:
    """Every ledger row with its dated events: (date, column, amount)."""
    gone = {r["id"] async for r in db.re_residents.find({"status": "archived"}, {"_id": 0, "id": 1})}
    names = {r["id"]: f"{r.get('first_name', '')} {r.get('last_name', '')}".strip() async for r in db.re_residents.find({}, {"_id": 0, "id": 1, "first_name": 1, "last_name": 1})}
    invs = await db[C["invoices"]].find(LIVE_INV, {"_id": 0, "history": 0, "legacy": 0}).to_list(20000)
    vendors = {v["id"]: v.get("name") async for v in db[C["vendors"]].find({}, {"_id": 0, "id": 1, "name": 1})}
    by_id = {i["id"]: i for i in invs}
    by_short = {**{i["id"][:8].upper(): i for i in invs}, **{str(i.get("invoice_number") or "").upper(): i for i in invs}}
    adj = {a["key"]: a async for a in db[ADJ].find({"cleared": {"$ne": True}}, {"_id": 0})}
    inv_pcs, self_pcs = defaultdict(list), []
    q = {"status": "verified", "archived": {"$ne": True}, "source": {"$ne": "outside_income"}, "resident_id": {"$nin": list(gone)}}
    async for p in db[C["paychecks"]].find(q, {"_id": 0, "history": 0, "legacy": 0}):
        linked = p.get("invoice_id") or (p.get("source_info") or {}).get("kind") == "invoice"
        inv = by_id.get(p.get("invoice_id")) or by_short.get(str((p.get("source_info") or {}).get("invoice_short_id") or "").upper())
        if inv:
            inv_pcs[(inv["id"], p["resident_id"])].append(p)
        elif not linked:
            self_pcs.append(p)
    lines = defaultdict(list)
    async for ln in db[C["invoice_lines"]].find({"invoice_id": {"$in": list(by_id)}, "resident_id": {"$nin": list(gone)}}, {"_id": 0}):
        lines[(ln["invoice_id"], ln["resident_id"])].append(ln)
    out = []
    for inv in invs:
        total = inv.get("total_amount") or 0
        pays = [(_d(x.get("received_on") or x.get("paid_at")), x.get("amount") or 0) for x in inv.get("payments") or [] if not x.get("reversed")]
        got = sum(a for _, a in pays)
        received = inv.get("status") == "paid" or (total > 0 and got >= total)
        for rid in {k[1] for k in lines if k[0] == inv["id"]} | {k[1] for k in inv_pcs if k[0] == inv["id"]}:
            ln, ps = lines.get((inv["id"], rid), []), inv_pcs.get((inv["id"], rid), [])
            billed = round(sum(x.get("line_bill") or 0 for x in ln), 2) or round(sum(p.get("gross_amount") or 0 for p in ps), 2)
            gross = round(sum(p.get("gross_amount") or 0 for p in ps), 2)
            base = (_sp(ps, "rent"), _sp(ps, "case_management")) if ps else ((STD_RENT, STD_CM) if received else (0.0, 0.0))
            key = f"inv:{inv['id']}:{rid}"
            a = adj.get(key)
            rent, cm = (a["rent"], a["case_management"]) if a and not ps else base
            share = billed / total if total else 0
            dist = round(gross - rent - cm, 2) if ps else 0.0
            last_pay = max((d for d, _ in pays), default="")
            ev = [(_d(inv.get("invoice_date")), "invoiced", billed)] + [(d, "received", amt * share) for d, amt in pays]
            if ps:
                ev.append((max(_pc_date(p) for p in ps), "distributed", dist))
            if received:
                ev += [(last_pay or _d(inv.get("invoice_date")), "rent_owed", rent)]
            out.append({"key": key, "kind": "invoice", "week": _week(inv), "resident_id": rid, "name": (ln[0].get("resident_name") if ln else None) or names.get(rid),
                        "invoice_id": inv["id"], "invoice_number": inv.get("invoice_number"), "vendor": vendors.get(inv.get("vendor_id")), "billed": billed, "gross": gross,
                        "rent": round(rent, 2), "case_management": round(cm, 2), "distributed": dist, "has_paycheck": bool(ps), "paycheck_ids": [p["id"] for p in ps],
                        "status": "received" if received else "waiting", "adjusted": bool(a), "base": base, "adjust_note": (a or {}).get("reason"), "events": ev})
    for p in self_pcs:
        key = f"pc:{p['id']}"
        a = adj.get(key)
        gross, d = round(p.get("gross_amount") or 0, 2), _pc_date(p)
        base = (_sp([p], "rent"), _sp([p], "case_management"))  # the logged paycheck is the source of truth
        rent, cm = (a["rent"], a["case_management"]) if a else base
        wk = work_week(p)
        dist = round(gross - rent - cm, 2)  # cash in hand + Line of Credit paydown + savings (+ tithe) — every row balances
        out.append({"key": key, "kind": "self_pay", "base": base, "week": wk.isoformat() if wk else "", "resident_id": p["resident_id"], "name": names.get(p["resident_id"]),
                    "invoice_id": None, "invoice_number": None, "vendor": p.get("employer"), "billed": gross, "gross": gross, "rent": rent, "case_management": cm,
                    "distributed": dist, "has_paycheck": True, "paycheck_ids": [p["id"]], "status": "self_pay", "adjusted": bool(a), "adjust_note": (a or {}).get("reason"),
                    "events": [(d, "invoiced", gross), (d, "received", gross), (d, "distributed", dist), (d, "rent_owed", rent)]})
    return out


def _in(d: str, month: str) -> bool:
    return month == "all" or d[:7] == month


class AdjustIn(BaseModel):
    key: str
    rent: float | None = Field(None, ge=0)
    case_management: float | None = Field(None, ge=0)
    reason: str


async def rent_escrow_received(db, f: str, t: str) -> float:
    """Rent escrow actually received between f and t (inclusive), by the day the money landed: the employer's invoice payment date,
    or the pay date of a self-pay paycheck. The single source for landlord payables (Org Ledger and Finance Report)."""
    return round(sum(amt for x in await _items(db) for d, col, amt in x["events"] if col == "rent_owed" and d and f <= d[:10] <= t), 2)


def build(db, get_user) -> APIRouter:
    r = APIRouter(prefix="/fin/org-ledger", tags=["finance-org-ledger"])

    @r.get("")
    async def org_ledger(month: str | None = None, user=Depends(get_user)):
        require_super(user, "view the TEA Organization Ledger")
        items = await _items(db)
        months = sorted({d[:7] for x in items for d, *_ in x["events"] if d})
        month = month or (months[-1] if months else date.today().isoformat()[:7])
        weeks = defaultdict(lambda: {"invoiced": 0.0, "received": 0.0, "distributed": 0.0, "residents": []})
        rent_owed = 0.0
        for x in items:
            hit = False
            for d, col, amt in x["events"]:
                if _in(d, month):
                    hit = True
                    if col == "rent_owed":
                        rent_owed += amt
                    else:
                        weeks[x["week"]][col] += amt
            if hit:
                weeks[x["week"]]["residents"].append({k: v for k, v in x.items() if k != "events"})
        rows = []
        for wk in sorted(weeks, reverse=True):
            w = weeks[wk]
            num = {k: round(w[k], 2) for k in ("invoiced", "received", "distributed")}
            res = sorted(w["residents"], key=lambda x: ({"received": 0, "self_pay": 1, "waiting": 2}[x["status"]], x["name"] or ""))
            rows.append({"week": wk, **num, "net": round(num["received"] - num["distributed"], 2), "residents": res,
                         "invoices": sorted({x["invoice_number"] for x in res if x["invoice_number"]})})
        tot = {k: round(sum(x[k] for x in rows), 2) for k in ("invoiced", "received", "distributed")}
        paid = 0.0
        async for e in db["fin_landlord_escrow"].find({"kind": "debit", "voided": {"$ne": True}, "archived": {"$ne": True}}, {"_id": 0, "amount": 1, "occurred_at": 1}):
            if _in(_d(e.get("occurred_at")), month):
                paid += e.get("amount") or 0
        landlord = {"rent_owed": round(rent_owed, 2), "paid": round(paid, 2), "outstanding": round(rent_owed - paid, 2)}
        return {"month": month, "months": months, "totals": {**tot, "held": round(tot["received"] - tot["distributed"], 2)}, "weeks": rows, "landlord": landlord}

    @r.get("/pdf")
    async def org_ledger_pdf(user=Depends(get_user)):
        """All-time summary PDF: totals, one line per pay week and the landlord escrow."""
        from .board_pdf import org_story, render  # noqa: PLC0415
        d = await org_ledger(month="all", user=user)
        return render("TEA Organization Ledger", "TEA's own money by pay week: invoiced to employers, received, distributed to residents and net position · all time",
                      org_story(d), f"tea-organization-ledger-{date.today().isoformat()}.pdf")

    @r.post("/adjust")
    async def adjust(body: AdjustIn, user=Depends(get_user)):
        require_super(user, "edit rent or case management on the TEA Organization Ledger")
        reason = require_note(body.reason, "adjust rent or case management")
        item = next((x for x in await _items(db) if x["key"] == body.key), None)
        if not item:
            raise HTTPException(status_code=404, detail="That row isn't on the ledger")
        rent = item["rent"] if body.rent is None else round(body.rent, 2)
        cm = item["case_management"] if body.case_management is None else round(body.case_management, 2)
        if rent == item["rent"] and cm == item["case_management"]:
            raise HTTPException(status_code=422, detail="Nothing changed")
        changed = None
        if item["paycheck_ids"]:
            from .paychecks import apply_correction  # noqa: PLC0415
            pcs = await db[C["paychecks"]].find({"id": {"$in": item["paycheck_ids"]}}, {"_id": 0}).sort("pay_period_end", 1).to_list(50)
            pc, others = pcs[-1], pcs[:-1]
            sp = {k: float(v or 0) for k, v in (pc.get("split") or {}).items()}
            want_r = round(rent - _sp(others, "rent"), 2) if body.rent is not None else sp.get("rent", 0)
            want_c = round(cm - _sp(others, "case_management"), 2) if body.case_management is not None else sp.get("case_management", 0)
            if want_r < 0 or want_c < 0:
                raise HTTPException(status_code=422, detail="That's less than the other paychecks on this row already hold")
            delta = (want_r - sp.get("rent", 0)) + (want_c - sp.get("case_management", 0))
            cash = round(sp.get("checking", 0) - delta, 2)
            if cash < 0 and not (item["kind"] == "self_pay" and (rent, cm) == tuple(item["base"])):
                raise HTTPException(status_code=422, detail=f"Not enough in this paycheck's cash in hand (${sp.get('checking', 0):,.2f}) to cover the increase")
            new = {**sp, "rent": want_r, "case_management": want_c, "checking": cash}
            if new != sp and cash >= 0:
                changed = await apply_correction(db, user, pc, {"split": new}, f"TEA Organization Ledger · {reason}")
                from .funding import evaluate  # noqa: PLC0415
                await evaluate(db, user, item["resident_id"], "org ledger rent/CM edit")
        real = item["kind"] == "invoice" and item["has_paycheck"]
        await db[ADJ].update_one({"key": body.key}, {"$set": {"key": body.key, "rent": rent, "case_management": cm, "reason": reason, "by": actor(user), "at": now(),
                                                              "cleared": not real and (rent, cm) == tuple(item["base"]),
                                                              "resident_id": item["resident_id"]},
                                                     "$push": {"history": {"id": new_id(), "at": now(), "by": actor(user), "reason": reason,
                                                                           "from": {"rent": item["rent"], "case_management": item["case_management"]},
                                                                           "to": {"rent": rent, "case_management": cm}, "paycheck_changed": bool(changed)}}}, upsert=True)
        note = None if changed else ("Saved · the paycheck already matched" if item["has_paycheck"] else "No paycheck yet — saved on this ledger only")
        return {"ok": True, "rent": rent, "case_management": cm, "paycheck_changed": bool(changed), "note": note}

    return r
