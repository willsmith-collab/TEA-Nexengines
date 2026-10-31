"""Nov 1 2026 financial cutover: new primary operating account, PMC partner records, distributions tracking, debt registry
(Exhibit A Founding Debt / Exhibit B Active Line) with monthly bills. Run once by a super admin; safe to re-run."""
import uuid
from datetime import date, datetime, timezone
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Depends, HTTPException

KEY = "cutover_2026_11"
START = "2026-11-01"
ET = ZoneInfo("America/New_York")
ACCOUNT_ID = "acct-tea-first-reliance-1403"
ACCOUNT = {"nickname": "TEA-First Reliance", "institution": "First Reliance Bank", "last4": "1403", "opened_on": "2026-10-28", "opening_deposit": 1875.00}
PMC = [
    ("will.s@theexchangealliance.com", "Will", "Smith", "Senior PMC Lead", "Executive Admin & Finance", "The Life Foundation"),
    ("heather.a@theexchangealliance.com", "Heather", "Alexander", "PMC Lead", "Clinical Oversight & Vocational Track", "The Exchange Alliance"),
    ("andrew.m@theexchangealliance.com", "Andrew", "McDonald, J.D.", "PMC Lead", "Legal, Residential & Logistics", "The Exchange Alliance"),
]
MID = 15
VERSION = 7
# key, lender, account ref, amount, due day, exhibit, minimum payment, current balance, auto-pay (True / False / None = not recorded)
DEBTS = [
    ("fnbo-2832", "FNBO Credit Line", "...2832", 450.75, 4, "A", False, 17965.54, None),
    ("amex-loan-51001", "Personal Loan (Amex)", "...51001", 650.32, 7, "A", False, 7064.88, True),
    ("best-egg-6617", "Best Egg Loan", "...6617", 939.05, 10, "A", False, 23585.63, True),
    ("upgrade", "Upgrade, Inc. Loan", "", 946.67, MID, "A", False, 7179.49, None),
    ("prosper", "Prosper Marketplace Loan", "", 851.61, MID, "A", False, 19254.77, None),
    ("upstart", "Upstart Network Loan", "", 579.33, MID, "A", False, 21258.35, None),
    ("airbnb-construction", "Airbnb Construction Loan", "", 577.05, MID, "A", False, 7061.25, None),
    ("lendmark", "Lendmark Financial Loan", "", 397.86, MID, "A", False, 6852.00, None),
    ("reprise", "Reprise Financial Loan", "", 296.16, MID, "A", False, 8345.25, None),
    ("discover-3333", "Discover Personal Loan", "...3333", 820.68, 27, "A", False, 23430.43, None),
    ("best-egg-card-6311", "Best Egg Credit Card", "...6311", 54.78, 22, "B", True, 1361.88, False),
    ("capital-one-0842", "Capital One Quicksilver", "...0842", 41.00, MID, "B", True, 1320.17, None),
    ("marriott-amex-41005", "Marriott Bonvoy Amex", "...41005", 322.51, 5, "B", True, 9659.32, None),
    ("corporate-line", "Active Corporate Line", "", 240.27, 28, "B", True, 7341.09, None),
    ("td-bank-card", "TD Bank Credit Card", "", 100.00, MID, "B", False, 2355.70, None),
]
CITIZENS = {"last4": "5039", "legal_name": "Learning Institute FE LLC", "opening": 175.00,
            "detail": {"bank_balance": 4900.00, "outstanding_checks": [{"amount": 4725.00, "memo": "October rent check (written, not yet cleared)"}],
                       "note": "bank $4,900.00 less outstanding October rent check $4,725.00"}}
PETTY_OPENING = 1082.00
EXHIBIT = {"A": "Exhibit A · Founding Debt", "B": "Exhibit B · Active Line"}


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def today_et() -> str:
    return datetime.now(ET).date().isoformat()


def _months(through: str) -> list:
    y, m, out = 2026, 11, []
    while f"{y:04d}-{m:02d}" <= through:
        out.append((y, m))
        y, m = (y + 1, 1) if m == 12 else (y, m + 1)
    return out


async def apply_scheduled_primary(db) -> None:
    """On or after its primary_from date (Eastern), the scheduled account becomes the one primary account."""
    acct = await db.bank_accounts.find_one({"primary_from": {"$lte": today_et()}, "is_primary": {"$ne": True}, "primary_applied_at": None}, {"_id": 0, "id": 1})
    if acct:
        await db.bank_accounts.update_many({"id": {"$ne": acct["id"]}, "is_primary": True}, {"$set": {"is_primary": False, "updated_at": _now()}})
        await db.bank_accounts.update_one({"id": acct["id"]}, {"$set": {"is_primary": True, "primary_applied_at": _now(), "updated_at": _now()}})


def _bill_fields(d: dict, y: int, m: int) -> dict:
    """The parts of a monthly debt bill that follow the registry (kept in sync on pending bills)."""
    return {"vendor_name": d["lender"] + (f" {d['account_ref']}" if d.get("account_ref") else ""), "amount": d["amount"],
            "due_date": f"{y:04d}-{m:02d}-{d['due_day']:02d}", "memo": f"{d['exhibit_label']} · {'minimum payment' if d['minimum'] else 'monthly payment'}"
            + {True: " · auto-pay on", False: " · manual pay"}.get(d.get("autopay"), ""), "category": "debt_service", "excluded_from_program_overhead": True,
            "exhibit": d["exhibit"], "exhibit_label": d["exhibit_label"], "amount_needed": False, "autopay": d.get("autopay"),
            "recurring": {"frequency": "monthly", "due_day": d["due_day"], "period": f"{y:04d}-{m:02d}"}}


async def ensure_debt_bills(db) -> int:
    """One pending bill per active debt for every month from Nov 2026 through next month (Eastern). Never touches existing bills."""
    debts = await db.fin_debts.find({"active": True}, {"_id": 0}).to_list(100)
    if not debts:
        return 0
    t = date.fromisoformat(today_et())
    nxt = f"{t.year + (t.month == 12):04d}-{t.month % 12 + 1:02d}"
    made = 0
    for y, m in _months(nxt):
        for d in debts:
            bid = f"debt-{d['key']}-{y:04d}-{m:02d}"
            doc = {"id": bid, **_bill_fields(d, y, m), "document_id": None, "contact_id": None, "status": "pending", "debt_id": d["id"], "debt_key": d["key"],
                   "default_account_id": ACCOUNT_ID, "created_at": _now(), "created_by": "nov-2026-cutover", "updated_at": _now()}
            r = await db.bills.update_one({"id": bid}, {"$setOnInsert": doc}, upsert=True)
            made += 1 if r.upserted_id else 0
    return made


async def sync_debts(db, by: str) -> dict:
    """Make the registry exactly the approved 15; pending (unpaid) debt bills follow it, unlisted ones are removed. Paid bills are never changed."""
    ts, keys, updated = _now(), [x[0] for x in DEBTS], 0
    for i, (key, lender, ref, amt, day, ex, minimum, bal, auto) in enumerate(DEBTS):
        await db.fin_debts.update_one({"key": key}, {"$set": {"lender": lender, "account_ref": ref, "amount": amt, "due_day": day, "due_label": f"Due {day}",
                                                              "exhibit": ex, "exhibit_label": EXHIBIT[ex], "minimum": minimum, "current_balance": bal,
                                                              "balance_as_of": "2026-10-31" if bal is not None else None, "autopay": auto, "category": "debt_service",
                                                              "excluded_from_program_overhead": True, "active": True, "order": i, "pay_from_account_id": ACCOUNT_ID,
                                                              "updated_at": ts, "updated_by": by},
                                                     "$setOnInsert": {"id": str(uuid.uuid4()), "key": key, "starts": START, "created_at": ts, "created_by": by}}, upsert=True)
    gone = [d["key"] async for d in db.fin_debts.find({"key": {"$nin": keys}, "active": True}, {"_id": 0, "key": 1})]
    if gone:
        await db.fin_debts.update_many({"key": {"$in": gone}}, {"$set": {"active": False, "removed_at": ts, "removed_by": by, "removed_reason": "Not in the approved Exhibit A / B schedule"}})
    removed = (await db.bills.update_many({"category": "debt_service", "debt_key": {"$nin": keys}, "status": {"$ne": "paid"}, "archived": {"$ne": True}},
                                          {"$set": {"archived": True, "status": "cancelled", "archived_at": ts, "archived_by": by,
                                                    "archive_reason": "Not in the approved Exhibit A / B schedule"}})).modified_count
    reg = {d["key"]: d async for d in db.fin_debts.find({"active": True}, {"_id": 0})}
    async for b in db.bills.find({"category": "debt_service", "status": "pending", "debt_key": {"$in": keys}}, {"_id": 0, "id": 1, "debt_key": 1, "recurring": 1}):
        y, m = (int(x) for x in b["recurring"]["period"].split("-"))
        await db.bills.update_one({"id": b["id"]}, {"$set": {**_bill_fields(reg[b["debt_key"]], y, m), "updated_at": ts}})
        updated += 1
    return {"bills_updated": updated, "bills_removed": removed, "debts_removed": gone}


async def _status(db) -> dict:
    acct = await db.bank_accounts.find_one({"id": ACCOUNT_ID}, {"_id": 0})
    pmc = await db.par_partners.find({"cutover_key": KEY}, {"_id": 0, "id": 1, "first_name": 1, "last_name": 1, "role_title": 1, "focus": 1, "linked_user_id": 1}).to_list(10)
    debts = await db.fin_debts.find({"active": True}, {"_id": 0}).sort("order", 1).to_list(100)
    run = await db.fin_settings.find_one({"key": KEY}, {"_id": 0})
    return {"done": bool(run), "run": run, "up_to_date": bool(run) and run.get("version") == VERSION, "account": acct, "pmc_partners": pmc, "debts": debts,
            "distributions": await db.fin_settings.find_one({"key": "pmc_distributions"}, {"_id": 0}),
            "debt_bills": await db.bills.count_documents({"category": "debt_service"}),
            "monthly_total": {x: round(sum(d["amount"] for d in debts if d["exhibit"] == x), 2) for x in ("A", "B")},
            "balance_total": {x: round(sum(d.get("current_balance") or 0 for d in debts if d["exhibit"] == x), 2) for x in ("A", "B")},
            "overhead_total": round(sum(o["amount"] for o in await db.fin_recurring_overhead.find({"active": True}, {"_id": 0, "amount": 1}).to_list(100)), 2)}


async def run(db, user: dict) -> dict:
    by, ts = user.get("email"), _now()
    staff = {}
    for email, *_ in PMC:
        u = await db.users.find_one({"email": email, "role": {"$ne": "partner_user"}}, {"_id": 0, "id": 1, "email": 1, "mobile_phone_number": 1})
        if not u:
            raise HTTPException(status_code=409, detail=f"No staff login found for {email} — add it first, then run the cutover")
        staff[email] = u
    if not await db.bank_accounts.find_one({"id": ACCOUNT_ID}):
        await db.bank_accounts.insert_one({"id": ACCOUNT_ID, "nickname": ACCOUNT["nickname"], "institution": ACCOUNT["institution"], "last4": ACCOUNT["last4"],
                                           "balance": ACCOUNT["opening_deposit"], "is_primary": False, "primary_from": START, "primary_applied_at": None,
                                           "opened_on": ACCOUNT["opened_on"], "opening_deposit": {"amount": ACCOUNT["opening_deposit"], "date": ACCOUNT["opened_on"]},
                                           "uses": ["operating_inflows", "debt_servicing", "vendor_disbursements"], "source": "manual", "cutover_key": KEY,
                                           "created_at": ts, "created_by": by, "updated_at": ts})
        await db.bank_accounts.update_many({"id": {"$ne": ACCOUNT_ID}, "is_primary": True},
                                           {"$set": {"retained_for": "Reconciliation of pending transfers", "primary_until": "2026-10-31", "updated_at": ts}})
    for i, (email, first, last, title, focus, org) in enumerate(PMC):
        u = staff[email]
        if await db.par_partners.find_one({"cutover_key": KEY, "linked_user_id": u["id"]}):
            continue
        pid = str(uuid.uuid4())
        await db.par_partners.insert_one({"id": pid, "first_name": first, "last_name": last, "email": email, "phone": u.get("mobile_phone_number") or "",
                                          "type": "pmc_lead", "organization": org, "role_title": f"{title} — {focus}", "focus": focus, "pmc_order": i,
                                          "notes": "Project Management Committee lead · signs in with their existing staff login", "status": "active",
                                          "linked_user_id": u["id"], "linked_accounts": [{"kind": "staff", "id": u["id"]}], "cutover_key": KEY,
                                          "history": [{"at": ts, "by": by, "action": "created", "note": "Nov 2026 cutover · PMC partner"}],
                                          "created_at": ts, "created_by": by, "updated_at": ts})
        await db.users.update_one({"id": u["id"]}, {"$addToSet": {"linked_accounts": {"kind": "partner", "id": pid}}})
    pmc_ids = [p["id"] async for p in db.par_partners.find({"cutover_key": KEY}, {"_id": 0, "id": 1})]
    await db.fin_settings.update_one({"key": "pmc_distributions"}, {"$setOnInsert": {"key": "pmc_distributions", "on": True, "start": START, "partner_ids": pmc_ids,
                                                                                     "kinds": ["equity", "draw", "operational"], "at": ts, "by": by}}, upsert=True)
    from finance_engine.cash_ledger import ensure_petty, note_opening  # noqa: PLC0415
    await note_opening(db, ACCOUNT_ID, ACCOUNT["opening_deposit"], ACCOUNT["opened_on"], "Opening deposit · account opened", by)
    await ensure_petty(db, by)
    from finance_engine.cash_ledger import PETTY, set_opening  # noqa: PLC0415
    cz = await db.bank_accounts.find_one({"retained_for": {"$exists": True}}, {"_id": 0, "id": 1})
    if cz:
        await db.bank_accounts.update_one({"id": cz["id"]}, {"$set": {"last4": CITIZENS["last4"], "legal_name": CITIZENS["legal_name"], "updated_at": ts}})
        await set_opening(db, cz["id"], CITIZENS["opening"], START, by, "Citizens ...5039 · Learning Institute FE LLC", CITIZENS["detail"])
    await set_opening(db, PETTY, PETTY_OPENING, START, by, "Petty Cash Clearing · physical cash on hand")
    sync = await sync_debts(db, by)
    made = await ensure_debt_bills(db)
    from recurring import ensure_overhead_bills, sync_overhead  # noqa: PLC0415
    sync = {**sync, **await sync_overhead(db, by)}
    made += await ensure_overhead_bills(db)
    await apply_scheduled_primary(db)
    await db.fin_settings.update_one({"key": KEY}, {"$set": {"version": VERSION, "synced_at": ts, "synced_by": by}, "$setOnInsert": {"key": KEY, "on": True, "at": ts, "by": by}}, upsert=True)
    await db.sys_console_audit.insert_one({"id": str(uuid.uuid4()), "action": "finance_cutover_2026_11", "actor": by, "at": ts, "target_kind": "finance",
                                           "target_id": KEY, "target_label": "Nov 1 2026 financial cutover", "changes": {"bills_created": made, **sync, "version": VERSION}})
    return {**await _status(db), "bills_created": made, **sync}


def build(db, get_user) -> APIRouter:
    r = APIRouter(prefix="/fin/cutover", tags=["finance-cutover"])

    def _sa(user):
        if user.get("role") != "super_admin":
            raise HTTPException(status_code=403, detail="Super admins only")

    @r.get("/2026-11")
    async def status(user=Depends(get_user)):
        _sa(user)
        return await _status(db)

    @r.post("/2026-11/run")
    async def go(user=Depends(get_user)):
        _sa(user)
        return await run(db, user)

    return r
