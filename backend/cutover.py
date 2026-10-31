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
# key, lender, account ref, amount, due day, exhibit, minimum payment
DEBTS = [
    ("best-egg-6617", "Best Egg Loan", "...6617", 939.05, 10, "A", False),
    ("discover-3333", "Discover Loan", "...3333", 820.68, 27, "A", False),
    ("upstart", "Upstart Network", "", 579.33, MID, "A", False),
    ("prosper", "Prosper Marketplace", "", 851.61, MID, "A", False),
    ("fnbo-2832", "FNBO Line", "...2832", 450.75, 4, "A", False),
    ("reprise", "Reprise Financial", "", 296.16, MID, "A", False),
    ("upgrade", "Upgrade, Inc.", "", 946.67, MID, "A", False),
    ("amex-loan-51001", "Amex Personal Loan", "...51001", 650.32, 7, "A", False),
    ("airbnb-construction", "Airbnb Construction Loan", "", 577.05, MID, "A", False),
    ("lendmark", "Lendmark Financial", "", 397.86, MID, "A", False),
    ("marriott-amex-41005", "Marriott Bonvoy Amex", "...41005", 322.51, 5, "B", True),
    ("corporate-line", "Active Corporate Line", "", 240.27, 28, "B", True),
    ("td-bank-card", "TD Bank Credit Card", "", 100.00, MID, "B", False),
    ("best-egg-card-6311", "Best Egg Credit Card", "...6311", 0.0, MID, "B", True),
    ("capital-one-5397", "Capital One Quicksilver", "...5397", 0.0, MID, "B", True),
]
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
            doc = {"id": bid, "vendor_name": d["lender"] + (f" {d['account_ref']}" if d.get("account_ref") else ""), "amount": d["amount"],
                   "due_date": f"{y:04d}-{m:02d}-{d['due_day']:02d}", "memo": f"{d['exhibit_label']} · {'minimum payment' if d['minimum'] else 'monthly payment'}"
                   + (" · amount needed" if not d["amount"] else ""), "document_id": None, "contact_id": None, "status": "pending",
                   "category": "debt_service", "excluded_from_program_overhead": True, "debt_id": d["id"], "debt_key": d["key"], "exhibit": d["exhibit"],
                   "exhibit_label": d["exhibit_label"], "amount_needed": not d["amount"], "default_account_id": ACCOUNT_ID,
                   "recurring": {"frequency": "monthly", "due_day": d["due_day"], "period": f"{y:04d}-{m:02d}"},
                   "created_at": _now(), "created_by": "nov-2026-cutover", "updated_at": _now()}
            r = await db.bills.update_one({"id": bid}, {"$setOnInsert": doc}, upsert=True)
            made += 1 if r.upserted_id else 0
    return made


async def _status(db) -> dict:
    acct = await db.bank_accounts.find_one({"id": ACCOUNT_ID}, {"_id": 0})
    pmc = await db.par_partners.find({"cutover_key": KEY}, {"_id": 0, "id": 1, "first_name": 1, "last_name": 1, "role_title": 1, "focus": 1, "linked_user_id": 1}).to_list(10)
    debts = await db.fin_debts.find({}, {"_id": 0}).sort("order", 1).to_list(100)
    run = await db.fin_settings.find_one({"key": KEY}, {"_id": 0})
    return {"done": bool(run), "run": run, "account": acct, "pmc_partners": pmc, "debts": debts,
            "distributions": await db.fin_settings.find_one({"key": "pmc_distributions"}, {"_id": 0}),
            "debt_bills": await db.bills.count_documents({"category": "debt_service"}),
            "monthly_total": {x: round(sum(d["amount"] for d in debts if d["exhibit"] == x), 2) for x in ("A", "B")}}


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
    for i, (key, lender, ref, amt, day, ex, minimum) in enumerate(DEBTS):
        await db.fin_debts.update_one({"key": key}, {"$setOnInsert": {"id": str(uuid.uuid4()), "key": key, "lender": lender, "account_ref": ref, "amount": amt,
                                                                      "due_day": day, "due_label": "Mid-month" if day == MID else f"Due {day}", "exhibit": ex,
                                                                      "exhibit_label": EXHIBIT[ex], "minimum": minimum, "category": "debt_service",
                                                                      "excluded_from_program_overhead": True, "starts": START, "active": True, "order": i,
                                                                      "pay_from_account_id": ACCOUNT_ID, "created_at": ts, "created_by": by}}, upsert=True)
    made = await ensure_debt_bills(db)
    await apply_scheduled_primary(db)
    await db.fin_settings.update_one({"key": KEY}, {"$setOnInsert": {"key": KEY, "on": True, "at": ts, "by": by}}, upsert=True)
    await db.sys_console_audit.insert_one({"id": str(uuid.uuid4()), "action": "finance_cutover_2026_11", "actor": by, "at": ts, "target_kind": "finance",
                                           "target_id": KEY, "target_label": "Nov 1 2026 financial cutover", "changes": {"bills_created": made}})
    return {**await _status(db), "bills_created": made}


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
