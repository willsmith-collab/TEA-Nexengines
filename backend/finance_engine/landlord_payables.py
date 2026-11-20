"""Invoice Funding & Landlord Payables (read-only): open employer invoices waiting on funding, the rent share of the paystubs
already issued against them (owed to the landlord once funded), landlord checks already written, reimbursements the landlord
owes back, and a funding log of invoices marked funded with the net landlord check due. Reads existing data; writes nothing."""
from datetime import date
from typing import Optional

import re

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel

from .common import actor, new_id, now, require_super

from .common import C
from .dues import RESIDENTS
from .selflog_undo import split_line  # no paystub yet: expected rent from the line's pay, CM $125 first then Rent up to $175

CHECKS_FROM, CHECKS_TO = "2026-05-01", "2026-10-28"  # every check to the landlord in this window is taken off what's owed


PASS = "fin_landlord_passthrough"  # what rent has already been passed to the landlord: one 'paid through' date + per-week ticks


async def passthrough(db, rid: Optional[str] = None) -> tuple:
    cfg = await db[PASS].find_one({"key": "paid_through"}, {"_id": 0}) or {}
    q = {"key": "tick", "cleared": {"$ne": True}, **({"resident_id": rid} if rid else {})}
    ticks = {(t["resident_id"], t["week"]): bool(t.get("checked")) async for t in db[PASS].find(q, {"_id": 0, "resident_id": 1, "week": 1, "checked": 1})}
    return max(cfg.get("date") or "2026-09-01", await paid_through_from_checks(db)), ticks


MONTHS = {m: i for i, m in enumerate(("january", "february", "march", "april", "may", "june", "july", "august", "september", "october", "november", "december"), 1)}


def _month_end(cycle: str) -> Optional[str]:
    """'2026-10' or 'October 2026' → '2026-10-31'."""
    import calendar  # noqa: PLC0415
    c = (cycle or "").strip().lower()
    m = re.match(r"^(\d{4})-(\d{2})$", c) or re.match(r"^([a-z]+) (\d{4})$", c)
    if not m:
        return None
    y, mo = (int(m[1]), int(m[2])) if m[1].isdigit() else (int(m[2]), MONTHS.get(m[1]))
    return f"{y:04d}-{mo:02d}-{calendar.monthrange(y, mo)[1]:02d}" if mo else None


async def paid_through_from_checks(db) -> str:
    """The last day covered by any landlord rent payment on record (its 'covers to' date, else the end of its rent month)."""
    best = ""
    async for e in db["fin_landlord_escrow"].find({"kind": "debit", "voided": {"$ne": True}, "archived": {"$ne": True},
                                                    "source": {"$in": ["pay_landlord", "landlord_payout", "landlord_payout_backfill"]}},
                                                   {"_id": 0, "covers_to": 1, "cycle": 1}):
        d = (e.get("covers_to") or "")[:10] or _month_end(e.get("cycle"))
        best = max(best, d or "")
    return best


def passed(pt: str, ticks: dict, rid: str, wk: str, rent: float) -> bool:
    """No rent collected → nothing could reach the landlord. A staff tick / untick wins; else weeks up to the paid-through date count."""
    if abs(rent) <= 0.004:  # a negative week is rent moved elsewhere: it nets against what was passed, like it nets against what came in
        return False
    return ticks.get((rid, wk), wk <= pt)


class ThroughIn(BaseModel):
    date: str
    note: str = ""


class TickIn(BaseModel):
    resident_id: str
    week: str
    checked: bool


def _r(x: float) -> float:
    return round(x or 0, 2)


def _rname(x: dict) -> str:
    return x.get("name") or f"{x.get('first_name') or ''} {x.get('last_name') or ''}".strip() or "—"


def build(db, get_user) -> APIRouter:
    r = APIRouter(tags=["finance-landlord"])

    @r.get("/fin/landlord-payables")
    async def card(checks_from: Optional[str] = None, checks_to: Optional[str] = None, user=Depends(get_user)):
        cf, ct = checks_from or CHECKS_FROM, checks_to or CHECKS_TO
        ll = await db[C["vendors"]].find_one({"type": "landlord", "archived": {"$ne": True}}, {"_id": 0, "id": 1, "name": 1}) or {"id": None, "name": "Landlord"}
        invs = [i async for i in db[C["invoices"]].find({"flow": "receivable", "ministry": {"$ne": True}, "voided": {"$ne": True}, "status": {"$nin": ["voided", "rejected"]}, "$or": [{"archived": {"$ne": True}}, {"status": "paid"}]},
                                                         {"_id": 0, "id": 1, "invoice_number": 1, "vendor_id": 1, "status": 1, "invoice_date": 1, "submitted_at": 1, "created_at": 1,
                                                          "total_amount": 1, "paid_amount": 1, "payments": 1, "period_start": 1, "period_end": 1})]
        lines = await db[C["invoice_lines"]].find({"invoice_id": {"$in": [i["id"] for i in invs]}}, {"_id": 0, "invoice_id": 1, "resident_id": 1, "resident_name": 1, "line_pay": 1,
                                                                                                     "line_total": 1, "paycheck_id": 1}).to_list(50000)
        pcs = {p["id"]: p async for p in db[C["paychecks"]].find({"id": {"$in": [x["paycheck_id"] for x in lines if x.get("paycheck_id")]}},
                                                                 {"_id": 0, "id": 1, "status": 1, "split": 1, "gross_amount": 1})}
        emp = {v["id"]: v["name"] async for v in db[C["vendors"]].find({"id": {"$in": list({i.get("vendor_id") for i in invs})}}, {"_id": 0, "id": 1, "name": 1})}
        res = {x["id"]: _rname(x) async for x in db[RESIDENTS].find({"id": {"$in": list({x["resident_id"] for x in lines if x.get("resident_id")})}},
                                                                    {"_id": 0, "id": 1, "name": 1, "first_name": 1, "last_name": 1})}
        today = date.today()
        by_inv = {}
        for x in lines:
            pc = pcs.get(x.get("paycheck_id")) or {}
            stub = pc and pc.get("status") not in ("voided", "rejected")
            by_inv.setdefault(x["invoice_id"], []).append({"resident_id": x.get("resident_id"), "resident": res.get(x.get("resident_id")) or x.get("resident_name") or "—",
                                                           "amount": _r(x.get("line_total") or x.get("line_pay")), "pay": _r(x.get("line_pay")),
                                                           "rent": _r(((pc.get("split") or {}).get("rent") or 0) if stub else split_line(x.get("line_pay") or 0)[1]),
                                                           "paystub": bool(stub), "paycheck_id": x.get("paycheck_id")})
        open_, funded = {}, []
        for i in invs:
            rows = by_inv.get(i["id"], [])
            rent = _r(sum(x["rent"] for x in rows))
            opened = (i.get("invoice_date") or i.get("submitted_at") or i.get("created_at") or "")[:10]
            base = {"id": i["id"], "number": i["invoice_number"], "employer": emp.get(i.get("vendor_id")) or "Employer", "status": i["status"], "opened": opened,
                    "period": f"{i.get('period_start') or '?'} → {i.get('period_end') or '?'}", "amount": _r(i.get("total_amount")), "rent": rent, "residents": rows,
                    "no_paystub": sum(1 for x in rows if not x["paystub"])}
            if i["status"] == "paid":
                for p in i.get("payments") or []:
                    if not p.get("reversed") and p.get("received_on"):
                        funded.append({**base, "received_on": p["received_on"][:10], "received": _r(p.get("amount")), "method": p.get("method"), "reference": p.get("reference")})
                continue
            days = (today - date.fromisoformat(opened)).days if opened else None
            open_.setdefault(base["employer"], []).append({**base, "days_open": days, "awaiting": _r((i.get("total_amount") or 0) - (i.get("paid_amount") or 0))})
        employers = sorted(({"employer": k, "invoices": sorted(v, key=lambda x: x["opened"]), "awaiting": _r(sum(x["awaiting"] for x in v)), "rent": _r(sum(x["rent"] for x in v))}
                            for k, v in open_.items()), key=lambda e: -e["awaiting"])
        checks = [{"id": e["id"], "date": (e.get("occurred_at") or "")[:10], "amount": _r(e["amount"]), "method": e.get("method") or "check", "check_number": e.get("check_number"),
                   "covers": f"{e.get('covers_from') or ''} → {e.get('covers_to') or ''}" if e.get("covers_from") or e.get("covers_to") else None,
                   "tied_to": ", ".join(n for n in (e.get("resident_names") or []) if n) or e.get("memo") or e.get("cycle") or e.get("notes") or "—", "source": e.get("source")}
                  async for e in db["fin_landlord_escrow"].find({"kind": "debit", "voided": {"$ne": True}, "$or": [{"vendor_id": ll["id"]}, {"vendor_id": None}]}, {"_id": 0}).sort("occurred_at", 1)
                  if cf <= (e.get("occurred_at") or "")[:10] <= ct]
        reimb = [{"id": x["id"], "date": (x.get("occurred_at") or "")[:10], "amount": _r(x["amount"]), "description": x.get("description"), "status": x.get("status")}
                 async for x in db["fin_landlord_reimbursables"].find({"vendor_id": ll["id"], "status": {"$nin": ["applied", "voided", "void"]}, "voided": {"$ne": True}}, {"_id": 0}).sort("occurred_at", 1)]
        gross_open = _r(sum(e["rent"] for e in employers))
        written, owed_back = _r(sum(c["amount"] for c in checks)), _r(sum(x["amount"] for x in reimb))
        funded.sort(key=lambda f: f["received_on"])
        run = 0.0
        for f in funded:
            run += f["rent"]
            spent = sum(c["amount"] for c in checks if c["date"] <= f["received_on"])
            f["net_due_after"] = _r(run - spent - owed_back)
        funded_rent = _r(sum(f["rent"] for f in funded if f["received_on"] >= cf))
        due_now = _r(funded_rent - written - owed_back)
        return {"landlord": ll, "checks_window": {"from": cf, "to": ct},
                "awaiting": {"total": _r(sum(e["awaiting"] for e in employers)), "count": sum(len(e["invoices"]) for e in employers), "employers": employers},
                "payables": {"gross_funded": funded_rent, "gross_open": gross_open, "gross_total": _r(funded_rent + gross_open), "checks_written": written,
                             "reimbursements": owed_back, "net_when_funded": _r(gross_open + due_now)},
                "checks": checks[::-1], "reimbursements": reimb,
                "funding_log": funded[::-1], "funded_rent": funded_rent,
                "write_check": {"landlord_id": ll["id"], "landlord": ll["name"], "gross": funded_rent, "less_checks": written, "less_reimbursements": owed_back,
                                "net": max(due_now, 0.0), "ahead": _r(max(-due_now, 0.0))}}

    @r.get("/fin/landlord-payables/pdf")
    async def card_pdf(user=Depends(get_user)):
        """The whole board as a PDF, all time: every check and funding from the start, not just the on-screen window."""
        from .board_pdf import landlord_story, render  # noqa: PLC0415
        d = await card(checks_from="2000-01-01", checks_to=date.today().isoformat(), user=user)
        return render("Invoice Funding & Landlord Payables", "Open employer invoices waiting on funding, rent owed to the landlord once they fund, checks already written, "
                      "reimbursements and the net check to write · all time", landlord_story(d), f"invoice-funding-landlord-payables-{date.today().isoformat()}.pdf")

    @r.get("/fin/rent-awaiting-invoice")
    async def rent_awaiting(user=Depends(get_user)):
        """Per resident: rent on employer invoices not paid yet (paystub rent, or expected rent when no paystub)."""
        invs = {i["id"]: i["invoice_number"] async for i in db[C["invoices"]].find({"flow": "receivable", "voided": {"$ne": True}, "archived": {"$ne": True},
                                                                                    "status": {"$nin": ["voided", "rejected", "paid"]}}, {"_id": 0, "id": 1, "invoice_number": 1})}
        lines = await db[C["invoice_lines"]].find({"invoice_id": {"$in": list(invs)}, "resident_id": {"$ne": None}}, {"_id": 0, "invoice_id": 1, "resident_id": 1, "line_pay": 1, "paycheck_id": 1}).to_list(50000)
        pcs = {p["id"]: p async for p in db[C["paychecks"]].find({"id": {"$in": [x["paycheck_id"] for x in lines if x.get("paycheck_id")]}}, {"_id": 0, "id": 1, "status": 1, "split": 1})}
        out = {}
        for x in lines:
            pc = pcs.get(x.get("paycheck_id"))
            rent = ((pc.get("split") or {}).get("rent") or 0) if pc and pc.get("status") not in ("voided", "rejected") else split_line(x.get("line_pay") or 0)[1]
            o = out.setdefault(x["resident_id"], {"amount": 0.0, "invoices": []})
            o["amount"] = _r(o["amount"] + rent)
            o["invoices"].append(invs[x["invoice_id"]])
        return {"residents": out}

    @r.get("/fin/rent-to-landlord")
    async def rent_to_landlord(user=Depends(get_user)):
        """Per resident: rent actually received (paid invoices, verified self-logged paychecks, old statements) since the landlord start date,
        minus landlord checks naming that resident. The total takes off every landlord check, same as Pay landlord's 'owed'."""
        from .dues import LANDLORD_START, _paid, apply_moves, friday  # noqa: PLC0415
        from .statements import statement_paid  # noqa: PLC0415
        paid = await _paid(db)
        await statement_paid(db, paid)
        await apply_moves(db, paid)
        t = friday(date.today())
        pt, ticks = await passthrough(db)
        ll_rent = lambda v: max((v["rent"] or 0) - (v.get("ministry_rent") or 0), 0)  # noqa: E731  ministry-covered rent is never owed on to the landlord
        rec = {rid: _r(sum(ll_rent(v) for w, v in wp.items() if LANDLORD_START <= w <= t)) for rid, wp in paid.items()}
        gone = {rid: _r(sum(ll_rent(v) for w, v in wp.items() if LANDLORD_START <= w <= t and passed(pt, ticks, rid, w.isoformat(), ll_rent(v)))) for rid, wp in paid.items()}
        ll = [v["id"] async for v in db[C["vendors"]].find({"type": "landlord"}, {"_id": 0, "id": 1})]
        named, all_checks = {}, 0.0
        async for e in db["fin_landlord_escrow"].find({"kind": "debit", "voided": {"$ne": True}, "archived": {"$ne": True}, "occurred_at": {"$gte": LANDLORD_START.isoformat()},
                                                        "$or": [{"vendor_id": {"$in": ll}}, {"vendor_id": None}]}, {"_id": 0, "amount": 1, "resident_ids": 1}):
            all_checks += e.get("amount") or 0
            ids = e.get("resident_ids") or []
            for rid in ids:  # a check naming several residents is split evenly between them
                named[rid] = named.get(rid, 0.0) + (e.get("amount") or 0) / len(ids)
        out = {rid: {"received": a, "passed": gone.get(rid, 0.0), "owed": _r(a - gone.get(rid, 0.0))} for rid, a in rec.items() if a}
        tot, gtot = _r(sum(rec.values())), _r(sum(gone.values()))
        return {"since": LANDLORD_START.isoformat(), "paid_through": pt, "residents": out,
                "totals": {"received": tot, "passed": gtot, "owed": _r(tot - gtot), "checks": _r(all_checks), "check_gap": _r(gtot - all_checks)}}

    @r.post("/fin/landlord-passthrough/paid-through")
    async def set_through(body: ThroughIn, user=Depends(get_user)):
        require_super(user, "set the landlord paid-through date")
        try:
            date.fromisoformat(body.date)
        except ValueError:
            raise HTTPException(status_code=422, detail="Pick a date") from None
        old_ = await db[PASS].find_one({"key": "paid_through"}, {"_id": 0, "date": 1}) or {}
        await db[PASS].update_one({"key": "paid_through"}, {"$set": {"date": body.date, "by": actor(user), "at": now()},
                                                            "$push": {"history": {"from": old_.get("date"), "to": body.date, "by": actor(user), "at": now(), "note": body.note}}}, upsert=True)
        await db.fin_audit_log.insert_one({"id": new_id(), "action": "landlord_paid_through", "by": actor(user), "at": now(), "from": old_.get("date"), "to": body.date, "reason": body.note})
        return {"ok": True, "paid_through": body.date}

    @r.post("/fin/landlord-passthrough/tick")
    async def tick(body: TickIn, user=Depends(get_user)):
        require_super(user, "mark rent as paid to the landlord")
        from .dues import weeks_for  # noqa: PLC0415
        w = next((x for x in (await weeks_for(db, body.resident_id))["weeks_detail"] if x["week_ending"] == body.week), None)
        if not w:
            raise HTTPException(status_code=404, detail="Week not found for this resident")
        if body.checked and (w.get("rent_paid") or 0) <= 0.004:
            raise HTTPException(status_code=409, detail="No rent received this week yet" + (" — it's still waiting on the employer invoice" if (w.get("rent_pending") or 0) > 0 else ""))
        pt, _ = await passthrough(db)
        if body.checked and body.week <= pt:  # back to the paid-through default
            await db[PASS].update_one({"key": "tick", "resident_id": body.resident_id, "week": body.week}, {"$set": {"cleared": True, "by": actor(user), "at": now()}})
        else:
            await db[PASS].update_one({"key": "tick", "resident_id": body.resident_id, "week": body.week},
                                      {"$set": {"checked": body.checked, "cleared": False, "rent": w.get("rent_paid"), "by": actor(user), "at": now()}}, upsert=True)
        await db.fin_audit_log.insert_one({"id": new_id(), "action": "landlord_week_tick", "by": actor(user), "at": now(), "resident_id": body.resident_id, "week": body.week,
                                           "checked": body.checked, "rent": w.get("rent_paid")})
        return {"ok": True}

    return r
