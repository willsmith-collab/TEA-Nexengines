"""Month-end close-out: lock the settled Rent / Case Management figures from the Finance Report for a month and split the settled
Case Management pool 4 ways (3 PMC partners + operating reserve, 25% each). Pending employer invoices stay as receivables for the next close-out."""
import uuid
from datetime import date, datetime, timezone

from fastapi import APIRouter, Depends, HTTPException

COLL = "fin_month_closeouts"
RESERVE_LABEL = "Retained Operating Reserve"


def _next_month(month: str) -> str:
    y, m = (int(x) for x in month.split("-"))
    return f"{y + (m == 12):04d}-{m % 12 + 1:02d}"


async def compute(db, user: dict, month: str) -> dict:
    from finance_engine.dues import DUES  # noqa: PLC0415
    board = await DUES["board"](month=month, week=None, user=user)
    p = board["period"]
    pool = round(p["cm_received"], 2)
    each = int(pool * 25) / 100  # 25%, rounded down to the cent; any leftover cent stays in the reserve
    pmc = await db.par_partners.find({"type": "pmc_lead", "status": "active"}, {"_id": 0, "id": 1, "first_name": 1, "last_name": 1, "organization": 1, "pmc_order": 1}).sort("pmc_order", 1).to_list(10)
    if len(pmc) != 3:
        raise HTTPException(status_code=409, detail=f"Expected 3 active PMC partners, found {len(pmc)} — run the Nov 1 cutover setup first")
    shares = [{"kind": "pmc", "partner_id": x["id"], "name": f"{x['first_name']} {x['last_name']}", "organization": x.get("organization"), "pct": 25, "amount": each} for x in pmc]
    shares.append({"kind": "reserve", "name": RESERVE_LABEL, "pct": 25, "amount": round(pool - 3 * each, 2), "stays_in": "TEA-First Reliance ...1403"})
    return {"month": month, "source": f"Finance Report · /api/fin/flow/dues?month={month} (settled = money posted to the ledger)",
            "period": {"from": p["date_from"], "to": p["date_to"]},
            "rent": {"settled": round(p["rent_received"], 2), "pending_receivable": round(p["rent_pending"], 2), "landlord_paid": round(p["landlord_paid"], 2),
                     "deducted": round(p["deducted"], 2), "dedicated_to": "Landlord Escrow · Kingston Plantation / Hilton Myrtle Beach Resort"},
            "case_management": {"settled": pool, "pending_receivable": round(p["cm_pending"], 2), "pending_rolls_to": _next_month(month)},
            "pool": pool, "shares": shares, "distribution_date": f"{_next_month(month)}-01"}


async def _escrow_left(db, c: dict) -> float:
    """Same cash-basis rule as the TEA Organization Ledger landlord payables: rent escrow received in the month − landlord payments in the month."""
    from finance_engine.org_ledger import rent_escrow_received  # noqa: PLC0415
    f, t = c["period"]["from"], c["period"]["to"]
    got = await rent_escrow_received(db, f, t)
    paid = sum([e.get("amount") or 0 async for e in db.fin_landlord_escrow.find({"kind": "debit", "voided": {"$ne": True}, "archived": {"$ne": True},
                                                                               "occurred_at": {"$gte": f, "$lt": f"{t}T99"}}, {"_id": 0, "amount": 1})])
    return round(got - paid, 2)


async def opening_ledger(db, c: dict) -> dict:
    acct = await db.bank_accounts.find_one({"id": "acct-tea-first-reliance-1403"}, {"_id": 0, "nickname": 1, "last4": 1, "opening_deposit": 1}) or {}
    opening = (acct.get("opening_deposit") or {}).get("amount", 0.0)
    reserve = next(s["amount"] for s in c["shares"] if s["kind"] == "reserve")
    paid_out = round(sum(s["amount"] for s in c["shares"] if s["kind"] == "pmc"), 2)
    debts = await db.fin_debts.find({"active": True}, {"_id": 0, "amount": 1, "exhibit": 1}).to_list(100)
    ar = round(c["case_management"]["pending_receivable"] + c["rent"]["pending_receivable"], 2)
    return {"as_of": c["distribution_date"], "account": f"{acct.get('nickname', 'TEA-First Reliance')} ...{acct.get('last4', '1403')}",
            "lines": [
                {"key": "opening_deposit", "label": "Opening deposit (Oct 28)", "amount": opening, "group": "operating"},
                {"key": "cm_pool", "label": f"Settled Case Management · {c['month']}", "amount": c["pool"], "group": "operating"},
                {"key": "pmc_distributions", "label": "PMC distributions scheduled Nov 1 (3 × 25%)", "amount": -paid_out, "group": "operating"},
                {"key": "operating_cash", "label": "Operating cash entering the month", "amount": round(opening + c["pool"] - paid_out, 2), "group": "operating", "total": True,
                 "note": f"includes the {RESERVE_LABEL} of ${reserve:,.2f}"},
                {"key": "escrow", "label": "Landlord Escrow · received in the month, not yet paid to the landlord (restricted)", "amount": await _escrow_left(db, c), "group": "restricted"},
                {"key": "ar_cm", "label": f"Receivable · Case Management on unpaid employer invoices → {c['case_management']['pending_rolls_to']} close-out", "amount": c["case_management"]["pending_receivable"], "group": "receivable"},
                {"key": "ar_rent", "label": "Receivable · Rent on unpaid employer invoices → Landlord Escrow when paid", "amount": c["rent"]["pending_receivable"], "group": "receivable"},
                {"key": "ar_total", "label": "Accounts receivable", "amount": ar, "group": "receivable", "total": True},
                {"key": "debt_service", "label": f"Debt service scheduled this month ({len(debts)} bills, paid from operating cash as due)", "amount": round(sum(d["amount"] for d in debts), 2), "group": "scheduled"},
            ]}


def build(db, get_user) -> APIRouter:
    r = APIRouter(prefix="/fin/closeout", tags=["finance-closeout"])

    def _sa(user):
        if user.get("role") != "super_admin":
            raise HTTPException(status_code=403, detail="Super admins only")

    def _month(month: str) -> str:
        try:
            date.fromisoformat(f"{month}-01")
        except ValueError:
            raise HTTPException(status_code=422, detail="month must be YYYY-MM") from None
        return month

    @r.get("/{month}")
    async def get_closeout(month: str, user=Depends(get_user)):
        _sa(user)
        c = await db[COLL].find_one({"month": _month(month)}, {"_id": 0}) or {**await compute(db, user, month), "locked": False}
        return {**c, "opening_ledger": await opening_ledger(db, c)}

    @r.post("/{month}/lock")
    async def lock(month: str, user=Depends(get_user)):
        _sa(user)
        if await db[COLL].find_one({"month": _month(month)}):
            raise HTTPException(status_code=409, detail=f"{month} is already locked")
        c = {"id": str(uuid.uuid4()), **await compute(db, user, month), "locked": True, "locked_at": datetime.now(timezone.utc).isoformat(), "locked_by": user.get("email")}
        await db[COLL].insert_one(dict(c))
        await db.sys_console_audit.insert_one({"id": str(uuid.uuid4()), "action": "finance_month_closeout_locked", "actor": user.get("email"), "at": c["locked_at"],
                                               "target_kind": "finance", "target_id": month, "target_label": f"{month} close-out",
                                               "changes": {"pool": c["pool"], "rent_settled": c["rent"]["settled"], "shares": [s["amount"] for s in c["shares"]]}})
        return {**c, "opening_ledger": await opening_ledger(db, c)}

    @r.post("/{month}/payout/{partner_id}")
    async def payout(month: str, partner_id: str, user=Depends(get_user)):
        """Pay one PMC partner's 25% share out of TEA-First Reliance ...1403. The first payout moves the month's settled CM pool
        into ...1403 from the account it was collected in (Citizens Operating) so the opening ledger matches the bank."""
        _sa(user)
        from finance_engine.cash_ledger import OPERATING, et_day, post, transfer  # noqa: PLC0415
        c = await db[COLL].find_one({"month": _month(month), "locked": True}, {"_id": 0})
        if not c:
            raise HTTPException(status_code=409, detail=f"Lock the {month} close-out first")
        i, share = next(((i, s) for i, s in enumerate(c["shares"]) if s.get("partner_id") == partner_id), (None, None))
        if share is None:
            raise HTTPException(status_code=404, detail="That partner has no share in this close-out")
        if share.get("paid"):
            if share["paid"].get("pending"):
                raise HTTPException(status_code=409, detail=f"{share['name']}'s payout is still being recorded — reload in a moment")
            raise HTTPException(status_code=409, detail=f"{share['name']} was already paid on {share['paid']['date']}")
        by, ts, day = user.get("email"), datetime.now(timezone.utc).isoformat(), et_day()
        claim = await db[COLL].update_one({"month": month, f"shares.{i}.paid": None}, {"$set": {f"shares.{i}.paid": {"pending": True}}})
        if not claim.modified_count:
            raise HTTPException(status_code=409, detail="Payout already in progress — reload")
        try:
            await _pay(c, i, share, partner_id, month, by, ts, day)
        except Exception:
            await db[COLL].update_one({"month": month, f"shares.{i}.paid.pending": True}, {"$set": {f"shares.{i}.paid": None}})
            raise
        c = await db[COLL].find_one({"month": month}, {"_id": 0})
        return {**c, "opening_ledger": await opening_ledger(db, c)}

    async def _pay(c, i, share, partner_id, month, by, ts, day):
        from finance_engine.cash_ledger import OPERATING, post, transfer  # noqa: PLC0415
        if not c.get("funded"):
            src = await db.bank_accounts.find_one({"retained_for": {"$exists": True}}, {"_id": 0, "id": 1, "nickname": 1})
            if src:
                await transfer(db, src["id"], OPERATING, c["pool"], "closeout_funding", month,
                               f"{month} settled Case Management moved from {src['nickname']} for the {c['distribution_date']} distribution", by)
            await db[COLL].update_one({"month": month}, {"$set": {"funded": {"at": ts, "by": by, "from": (src or {}).get("nickname"), "amount": c["pool"]}}})
        p = await db.par_partners.find_one({"id": partner_id}, {"_id": 0, "email": 1})
        row = await post(db, OPERATING, -share["amount"], "pmc_payout", f"{month}:{partner_id}", f"PMC distribution · {share['name']} · 25% of {month} Case Management", by, auto=False,
                         extra={"partner_id": partner_id, "closeout_month": month})
        dist = {"id": str(uuid.uuid4()), "partner_email": (p or {}).get("email"), "partner_id": partner_id, "amount": share["amount"], "paid_at": day,
                "note": f"{month} close-out · 25% Case Management share", "kind": "operational", "closeout_month": month, "cash_register_id": (row or {}).get("id"),
                "recorded_by": by, "created_at": ts}
        await db.fin_distributions.insert_one(dict(dist))
        await db[COLL].update_one({"month": month}, {"$set": {f"shares.{i}.paid": {"date": day, "at": ts, "by": by, "distribution_id": dist["id"], "cash_register_id": dist["cash_register_id"]}}})
        await db.sys_console_audit.insert_one({"id": str(uuid.uuid4()), "action": "pmc_payout", "actor": by, "at": ts, "target_kind": "partner", "target_id": partner_id,
                                               "target_label": share["name"], "changes": {"amount": share["amount"], "month": month}})

    return r
