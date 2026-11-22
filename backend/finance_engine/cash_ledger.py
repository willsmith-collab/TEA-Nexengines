"""Cash ledger for TEA-First Reliance ...1403 (operating) and Petty Cash Clearing (the $2,000 imprest drawer).
Every posting is one row in fin_cash_register (account, signed amount, running balance) and moves bank_accounts.balance.
Automatic flows count from Nov 1 2026 (Eastern): self-pay check deposits (+gross to 1403, cash-back out of Petty Cash),
payday float on invoiced weeks (−net from the Petty Cash drawer), employer invoice payments (+), landlord escrow payments (−). PMC payouts,
drawer replenishments and close-out funding are explicit super-admin actions. Each posting is recorded once (kind + ref)."""
import uuid
from datetime import datetime, timezone
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

REG = "fin_cash_register"
OPERATING = "acct-tea-first-reliance-1403"
PETTY = "acct-petty-cash-clearing"
IMPREST = 2000.00
START = "2026-11-01"
ET = ZoneInfo("America/New_York")
r2 = lambda v: round(v + 0.0, 2)  # noqa: E731


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def et_day(iso: str | None = None) -> str:
    if not iso:
        return datetime.now(ET).date().isoformat()
    if len(iso) == 10:
        return iso
    return datetime.fromisoformat(iso.replace("Z", "+00:00")).astimezone(ET).date().isoformat()


async def post(db, account_id: str, amount: float, kind: str, ref: str, memo: str, by: str, on: str | None = None, auto: bool = True, extra: dict | None = None):
    """Signed amount (+ in, − out). Automatic flows before START are left out. Returns the register row, or None if skipped / already posted."""
    day = et_day(on)
    amount = r2(amount)
    if (auto and day < START) or abs(amount) < 0.005:
        return None
    key = f"{account_id}|{kind}|{ref}"
    if await db[REG].find_one({"key": key}, {"_id": 1}):
        return None
    from pymongo.errors import DuplicateKeyError  # noqa: PLC0415
    acct = await db.bank_accounts.find_one({"id": account_id}, {"_id": 0, "nickname": 1})
    if not acct:
        return None
    row = {"id": str(uuid.uuid4()), "key": key, "account_id": account_id, "account": acct["nickname"], "amount": amount, "kind": kind, "ref": ref,
           "memo": memo, "date": day, "balance_after": None, "by": by, "at": _now(), **(extra or {})}
    try:
        await db[REG].insert_one(dict(row))  # unique key claims the posting before money moves
    except DuplicateKeyError:
        return None
    acct = await db.bank_accounts.find_one_and_update({"id": account_id}, {"$inc": {"balance": amount}, "$set": {"updated_at": _now()}},
                                                      projection={"_id": 0, "balance": 1}, return_document=True)
    row["balance_after"] = r2(acct["balance"])
    if row["balance_after"] != acct["balance"]:
        await db.bank_accounts.update_one({"id": account_id}, {"$inc": {"balance": row["balance_after"] - acct["balance"]}})
    await db[REG].update_one({"id": row["id"]}, {"$set": {"balance_after": row["balance_after"]}})
    return row


async def note_opening(db, account_id: str, amount: float, day: str, memo: str, by: str) -> None:
    """Register row for a balance the account already holds (no balance change)."""
    key = f"{account_id}|opening_deposit|open"
    if await db[REG].find_one({"key": key}, {"_id": 1}):
        return
    acct = await db.bank_accounts.find_one({"id": account_id}, {"_id": 0, "nickname": 1})
    await db[REG].insert_one({"id": str(uuid.uuid4()), "key": key, "account_id": account_id, "account": acct["nickname"], "amount": r2(amount), "kind": "opening_deposit",
                              "ref": "open", "memo": memo, "date": day, "balance_after": r2(amount), "by": by, "at": f"{day}T12:00:00+00:00"})


async def set_opening(db, account_id: str, amount: float, as_of: str, by: str, label: str, detail: dict | None = None) -> dict | None:
    """Lock a verified opening balance: the account's register starts fresh at `amount` on `as_of`. Earlier register rows and bills
    paid from the account before that date are archived (kept, hidden). Runs once per account."""
    acct = await db.bank_accounts.find_one({"id": account_id}, {"_id": 0})
    if not acct:
        return None
    lock = acct.get("opening_balance") or {}
    if lock.get("locked") and "previous_balance" not in lock and lock.get("clean") and lock.get("amount") == r2(amount) and (lock.get("detail") or {}).get("note") == (detail or {}).get("note"):
        return None  # already locked at this figure; a changed figure in code is an intentional restatement
    ts, amount = _now(), r2(amount)
    old = r2(acct.get("balance") or 0) if not lock.get("locked") else lock.get("previous_balance")
    await db[REG].update_many({"account_id": account_id, "archived": {"$ne": True}, "$or": [{"date": {"$lt": as_of}}, {"kind": "opening_balance"}]},
                              {"$set": {"archived": True, "archived_at": ts, "archive_reason": f"Before the verified {as_of} opening balance"}})
    await db.bills.update_many({"paid_from_account_id": account_id, "status": "paid", "paid_at": {"$lt": as_of}, "archived": {"$ne": True}},
                               {"$set": {"archived": True, "archived_at": ts, "archive_reason": f"Paid from this account before its verified {as_of} opening balance"}})
    rid = str(uuid.uuid4())
    await db[REG].insert_one({"id": rid, "key": f"{account_id}|opening_balance|{as_of}|{rid}", "account_id": account_id, "account": acct["nickname"], "amount": amount,
                              "kind": "opening_balance", "ref": as_of, "memo": f"{label} · verified opening balance" + (f" · {detail['note']}" if detail else ""), "date": as_of, "balance_after": amount, "by": by, "at": f"{as_of}T04:00:00+00:00"})
    # Any postings already made after the opening date stay on top of the opening balance.
    after = sum([x["amount"] async for x in db[REG].find({"account_id": account_id, "archived": {"$ne": True}, "kind": {"$ne": "opening_balance"}}, {"_id": 0, "amount": 1})])
    new = {"amount": amount, "as_of": as_of, "locked": True, "verified": True, "clean": True, "locked_by": by, "locked_at": ts, "register_id": rid, "detail": detail}
    await db.bank_accounts.update_one({"id": account_id}, {"$set": {"opening_balance": new, "balance": r2(amount + after), "updated_at": ts}})
    await db.sys_console_audit.insert_one({"id": str(uuid.uuid4()), "action": "opening_balance_locked", "actor": by, "at": ts, "target_kind": "bank_account", "target_id": account_id,
                                           "target_label": acct["nickname"], "changes": {"opening": amount, "as_of": as_of, "replaced_balance": old}})
    return new


async def reverse(db, kind: str, ref: str, by: str, reason: str) -> int:
    """Undo every posting for (kind, ref) on any account — used when the source record is voided or reversed."""
    n = 0
    async for x in db[REG].find({"kind": kind, "ref": ref, "archived": {"$ne": True}}, {"_id": 0}):  # a removed entry has nothing left to reverse
        if await post(db, x["account_id"], -x["amount"], f"{kind}_reversal", ref, f"Reversed · {reason}", by, auto=False, extra={"reverses": x["id"]}):
            n += 1
    return n


FLOOR_EARLY = {"337a37cc-17aa-4dcb-a3ec-31d0059af512"}  # Kelsea Housand — on the safety floor from her October paycheck (owner's call)


def floor_on(rid: str | None) -> bool:
    """The Prorated Safety Floor applies to everyone from Nov 1 2026 (Eastern); October stays as logged except FLOOR_EARLY."""
    return et_day() >= START or rid in FLOOR_EARLY


def floor_split(gross: float, cm_need: float = 125.0, rent_need: float = 175.0, on: bool = True) -> dict:
    """Prorated Safety Floor: if gross − (rent + CM due) would leave the resident under 30% of gross, Rent and CM take 35% each."""
    g = r2(max(gross, 0))
    if on and g > 0 and g - (cm_need + rent_need) < 0.30 * g - 0.005:
        full = cm_need + rent_need >= 0.70 * g - 0.005  # a full week: exactly 35% / 35% even if CM goes past its usual $125
        cm, rent = (r2(g * 0.35), r2(g * 0.35)) if full else (r2(min(cm_need, g * 0.35)), r2(min(rent_need, g * 0.35)))
        return {"rule": "safety_floor", "rent": rent, "case_management": cm, "net": r2(g - cm - rent)}
    cm, rent = r2(min(cm_need, g)), r2(min(rent_need, max(g - cm_need, 0)))
    return {"rule": "standard", "rent": rent, "case_management": cm, "net": r2(g - cm - rent)}


def cash_out(split: dict) -> float:
    """Money handed to the resident: Cash in Hand (+ any tithe given from it). Rent, CM, savings and LoC payback stay with TEA."""
    return r2((split.get("checking") or 0) + (split.get("tithe") or 0))


async def is_invoiced(db, pc: dict) -> bool:
    if (pc.get("source_info") or {}).get("kind") == "invoice" or pc.get("invoice_pending") or pc.get("invoice_id"):
        return True
    from finance_engine.selflog_undo import lines_for, match_line, _d  # noqa: PLC0415
    from finance_engine.dues import friday  # noqa: PLC0415
    end = _d(pc.get("pay_period_end"))
    return bool(match_line(pc, await lines_for(db, pc["resident_id"]), friday(end) if end else None))


async def on_paycheck_verified(db, pc: dict, by: str) -> None:
    if pc.get("no_cash"):  # historical correction: the resident's ledger only, never the bank or petty cash
        return
    on, g, n = pc.get("verified_at") or _now(), pc["gross_amount"], cash_out(pc["split"])
    who = f"{pc.get('employer') or 'Paycheck'} · {pc['pay_period_start']}→{pc['pay_period_end']}"
    meta = {"resident_id": pc["resident_id"], "paycheck_id": pc["id"]}
    rec = pc.get("received")
    if rec and not await is_invoiced(db, pc):  # resident paid by check and/or cash: check → bank, cash → Petty Cash; Cash in Hand comes out of their cash first
        chk, cash, kept = rec.get("check") or 0, rec.get("cash") or 0, rec.get("kept") or 0
        n = r2(max(n - kept, 0))  # what they kept in their own account covers Cash in Hand first
        kn = f" · ${kept:,.2f} kept in their own account" if kept else ""
        await post(db, OPERATING, chk, "check_deposit", pc["id"], f"Check from the resident deposited · {who}", by, on, extra=meta)
        if cash >= n:
            await post(db, PETTY, cash - n, "cash_receipt", pc["id"], "Cash from the resident into Petty Cash" + (f" (${n:,.2f} kept as Cash in Hand)" if n else "") + f"{kn} · {who}", by, on, extra=meta)
        else:
            await post(db, PETTY, cash - n, "cash_back", pc["id"], f"Cash-back to resident (their ${cash:,.2f} cash + Petty Cash){kn} · {who}", by, on, extra=meta)
        return
    if pc.get("source") == "cash_payment":
        await post(db, PETTY, g, "cash_receipt", pc["id"], f"Cash payment from the resident into the Petty Cash drawer · {who}", by, on, extra=meta)
        return
    if await is_invoiced(db, pc):
        await post(db, PETTY, -n, "payroll_float", pc["id"], f"Payday float · cash-back fronted from the Petty Cash drawer before the employer pays · {who}", by, on, extra=meta)
        return
    await post(db, OPERATING, g, "check_deposit", pc["id"], f"Self-pay check deposited · {who}", by, on, extra=meta)
    await post(db, PETTY, -n, "cash_back", pc["id"], f"Cash-back to resident · {who}", by, on, extra=meta)


async def on_paycheck_voided(db, pid: str, by: str, reason: str) -> None:
    for k in ("payroll_float", "check_deposit", "cash_back", "cash_receipt", "ministry_payout", "digital_payment"):
        await reverse(db, k, pid, by, f"paycheck voided · {reason}")


PAY_METHODS = {"cash": "Cash", "check": "Check", "ach": "ACH", "other": "Other", "wire": "Wire"}


async def on_invoice_payment(db, inv: dict, idx: int, amount: float, on: str, by: str, method: str = "check") -> None:
    """Cash goes to (or comes out of) Petty Cash; every other method posts to the bank as before."""
    how = PAY_METHODS.get(method, method)
    if method == "cash":
        sign = 1 if inv.get("flow") == "receivable" else -1
        await post(db, PETTY, sign * amount, "invoice_cash_payment", f"{inv['id']}:{idx}",
                   f"Invoice #{inv.get('invoice_number')} {'paid to us' if sign > 0 else 'paid out'} in Cash", by, on, extra={"invoice_id": inv["id"], "payment_method": "cash"})
    elif inv.get("flow") == "receivable":
        await post(db, OPERATING, amount, "employer_payment", f"{inv['id']}:{idx}", f"Employer paid invoice #{inv.get('invoice_number')} · {how} · repays the payroll float, settles Rent & CM", by, on,
                   extra={"invoice_id": inv["id"], "payment_method": method})


async def ensure_petty(db, by: str) -> dict:
    if not await db.bank_accounts.find_one({"id": PETTY}):
        ts = _now()
        await db.bank_accounts.insert_one({"id": PETTY, "nickname": "Petty Cash Clearing", "institution": "Cash drawer (imprest)", "last4": "CASH", "balance": 0.0,
                                           "is_primary": False, "kind": "petty_cash", "imprest": IMPREST, "source": "manual", "created_at": ts, "created_by": by, "updated_at": ts})
        await post(db, PETTY, IMPREST, "imprest_open", "petty-open", f"Imprest float opened at ${IMPREST:,.2f}", by, auto=False)
    return await db.bank_accounts.find_one({"id": PETTY}, {"_id": 0})


async def transfer(db, src: str, dst: str, amount: float, kind: str, ref: str, memo: str, by: str) -> list:
    a = await post(db, src, -amount, kind, ref, memo, by, auto=False)
    b = await post(db, dst, amount, kind, ref, memo, by, auto=False) if a else None
    return [x for x in (a, b) if x]


class ReplenishIn(BaseModel):
    amount: float | None = Field(default=None, gt=0)


async def savings_held(db) -> dict:
    """Liability: the super-admin set amount held in ...1403, adjusted by every savings deposit/withdrawal since it was set.
    `all_total` is current residents' savings across every account (moved-out residents' savings were forfeited)."""
    from platform_settings import get_held  # noqa: PLC0415
    base = await get_held(db)
    ids = [x["id"] async for x in db.re_residents.find({"status": "active", "is_test": {"$ne": True}, "first_name": {"$not": {"$regex": "^TEST"}}}, {"_id": 0, "id": 1})]
    signed = {"$cond": [{"$eq": ["$direction", "credit"]}, "$amount", {"$multiply": ["$amount", -1]}]}
    per = await db.fin_transactions.aggregate([
        {"$match": {"resident_id": {"$in": ids}, "bucket": "savings", "excluded_from_balance": {"$ne": True}}},
        {"$group": {"_id": "$resident_id", "s": {"$sum": signed}, "since": {"$sum": {"$cond": [{"$gt": ["$created_at", base["as_of"]]}, signed, 0]}}}}]).to_list(2000)
    held = [p for p in per if p["s"] > 0.005]
    since = r2(sum(p["since"] for p in per))
    return {"total": r2(max(base["amount"] + since, 0)), "baseline": r2(base["amount"]), "baseline_as_of": base["as_of"], "change_since": since,
            "all_total": r2(sum(p["s"] for p in held)), "residents": len(held), "account_id": OPERATING}


async def rebalance(db, acct: str) -> None:
    """Re-run the running balance so each visible row's balance_after is right again."""
    run, rows = 0.0, await db[REG].find({"account_id": acct, "archived": {"$ne": True}}, {"_id": 0, "id": 1, "amount": 1, "kind": 1}).sort([("date", 1), ("at", 1)]).to_list(5000)
    for y in rows:
        run = r2(y["amount"] if y["kind"] in ("opening_balance", "opening_deposit") else run + y["amount"])
        await db[REG].update_one({"id": y["id"]}, {"$set": {"balance_after": run}})
    b = await db.bank_accounts.find_one({"id": acct}, {"_id": 0, "balance": 1})
    await db.bank_accounts.update_one({"id": acct}, {"$set": {"balance": r2(b["balance"])}})


async def move_floats_to_petty(db) -> int:
    """Payday floats are fronted from the Petty Cash drawer: move any float (or its reversal) still on ...1403 and fix both balances."""
    q = {"account_id": OPERATING, "archived": {"$ne": True}, "$or": [{"kind": {"$in": ["payroll_float", "payroll_float_reversal"]}}, {"memo": {"$regex": "^Payday float", "$options": "i"}}]}
    rows = await db[REG].find(q, {"_id": 0}).to_list(500)
    if not rows or not await db.bank_accounts.find_one({"id": PETTY}, {"_id": 1}):
        return 0
    petty = await db.bank_accounts.find_one({"id": PETTY}, {"_id": 0, "nickname": 1})
    for x in rows:
        key = x["key"].replace(OPERATING, PETTY, 1)
        if await db[REG].find_one({"key": key}, {"_id": 1}):
            key = f"{key}|moved|{x['id']}"
        await db[REG].update_one({"id": x["id"]}, {"$set": {"account_id": PETTY, "account": petty["nickname"], "key": key, "moved_from": OPERATING, "moved_at": _now()}})
        await db.bank_accounts.update_one({"id": OPERATING}, {"$inc": {"balance": -x["amount"]}})
        await db.bank_accounts.update_one({"id": PETTY}, {"$inc": {"balance": x["amount"]}})
    for acct in (OPERATING, PETTY):
        await rebalance(db, acct)
    await db.sys_console_audit.insert_one({"id": str(uuid.uuid4()), "action": "payday_float_moved", "actor": "system", "at": _now(), "target_kind": "bank_account", "target_id": OPERATING,
                                           "target_label": "Payday floats → Petty Cash Clearing", "changes": {"moved": [{"id": x["id"], "date": x["date"], "amount": x["amount"], "memo": x["memo"]} for x in rows]}})
    return len(rows)


AUTO_KINDS = ("check_deposit", "cash_back", "payroll_float", "employer_payment", "cash_receipt")
CORRECTION_DAY = "2026-11-04"


async def drop_correction_postings(db) -> int:
    """One-time cleanup: automatic paycheck / invoice cash postings dated Nov 4, 2026 came from resident ledger corrections to
    historical weeks, not real cash. They come off the ...1403 and Petty Cash registers (archived, kept for the record) and both
    balances are rebuilt. Typed entries (deposits, transactions, bills, replenishments, openings) are never touched."""
    if await db.sys_migrations.find_one({"id": "drop_correction_postings_20261104"}):
        return 0
    kinds = [*AUTO_KINDS, *(f"{k}_reversal" for k in AUTO_KINDS)]
    rows = await db[REG].find({"account_id": {"$in": [OPERATING, PETTY]}, "date": CORRECTION_DAY, "kind": {"$in": kinds}, "archived": {"$ne": True}}, {"_id": 0}).to_list(5000)
    pids = {x["ref"] for x in rows if x["kind"].split("_reversal")[0] in ("check_deposit", "cash_back", "payroll_float")}
    pcs = {p["id"]: p async for p in db.fin_paychecks.find({"id": {"$in": list(pids)}}, {"_id": 0, "id": 1, "pay_period_end": 1})}
    iids = {x["ref"].split(":")[0] for x in rows if x["kind"].startswith("employer_payment")}
    invs = {i["id"]: i async for i in db.fin_invoices.find({"id": {"$in": list(iids)}}, {"_id": 0, "id": 1, "period_end": 1})}

    def historical(x: dict) -> bool:  # the money is for a week before Nov 1, 2026
        if x["kind"].startswith("employer_payment"):
            return ((invs.get(x["ref"].split(":")[0]) or {}).get("period_end") or "9999") < START
        return ((pcs.get(x["ref"]) or {}).get("pay_period_end") or "9999") < START

    drop = [x for x in rows if historical(x)]
    ts = _now()
    for x in drop:
        await db[REG].update_one({"id": x["id"]}, {"$set": {"archived": True, "archived_at": ts, "archive_reason": "Resident ledger correction · not a cash movement"}})
        await db.bank_accounts.update_one({"id": x["account_id"]}, {"$inc": {"balance": -x["amount"]}})
    for acct in {x["account_id"] for x in drop}:
        await rebalance(db, acct)
    await db.sys_migrations.insert_one({"id": "drop_correction_postings_20261104", "at": ts, "removed": len(drop)})
    if drop:
        await db.sys_console_audit.insert_one({"id": str(uuid.uuid4()), "action": "correction_postings_removed", "actor": "system", "at": ts, "target_kind": "bank_account", "target_id": OPERATING,
                                               "target_label": "Ledger-correction postings (Nov 4, 2026) removed from ...1403 / Petty Cash",
                                               "changes": {"removed": [{"id": x["id"], "account_id": x["account_id"], "kind": x["kind"], "amount": x["amount"], "memo": x["memo"]} for x in drop],
                                                           "kept": [x["id"] for x in rows if not historical(x)]}})
    return len(drop)


async def startup(db) -> None:
    await db[REG].create_index("key", unique=True)
    await db[REG].create_index([("account_id", 1), ("at", -1)])
    await move_floats_to_petty(db)
    await drop_correction_postings(db)


async def protected_account(db, account_id: str) -> bool:
    """Accounts the cash ledger depends on (or with postings) can't be deleted."""
    acct = await db.bank_accounts.find_one({"id": account_id}, {"_id": 0, "cutover_key": 1, "kind": 1, "retained_for": 1}) or {}
    return account_id in (OPERATING, PETTY) or bool(acct.get("cutover_key") or acct.get("kind") == "petty_cash" or acct.get("retained_for")) \
        or bool(await db[REG].find_one({"account_id": account_id}, {"_id": 1}))


async def _with_residents(db, rows: list) -> None:
    """Tag each register line with the resident(s) the money came from / went to (paycheck, invoice lines, or a resident on the row)."""
    from .common import C, RESIDENTS  # noqa: PLC0415
    refs = {x.get("ref") for x in rows if x.get("ref")}
    pcs = {p["id"]: p["resident_id"] async for p in db[C["paychecks"]].find({"id": {"$in": list(refs)}}, {"_id": 0, "id": 1, "resident_id": 1})}
    inv_ids = {r.split(":")[0] for r in refs if ":" in r}
    lines = {}
    async for ln in db[C["invoice_lines"]].find({"invoice_id": {"$in": list(inv_ids)}, "resident_id": {"$nin": [None, ""]}}, {"_id": 0, "invoice_id": 1, "resident_id": 1}):
        lines.setdefault(ln["invoice_id"], []).append(ln["resident_id"])
    bills = {b["id"]: b["resident_id"] async for b in db.bills.find({"id": {"$in": list(refs)}, "resident_id": {"$nin": [None, ""]}}, {"_id": 0, "id": 1, "resident_id": 1})}
    rid_of = {}
    for x in rows:
        ref = x.get("ref") or ""
        rid_of[x["id"]] = x.get("resident_ids") or ([pcs[ref]] if ref in pcs else [bills[ref]] if ref in bills else lines.get(ref.split(":")[0], []) if ":" in ref else []) or ([x["resident_id"]] if x.get("resident_id") else [])
    ids = {r for v in rid_of.values() for r in v}
    names = {r["id"]: f"{r.get('first_name', '')} {r.get('last_name', '')}".strip() async for r in db[RESIDENTS].find({"id": {"$in": list(ids)}}, {"_id": 0, "id": 1, "first_name": 1, "last_name": 1})}
    for x in rows:
        x["residents"] = [{"id": r, "name": names.get(r, "Unknown resident")} for r in dict.fromkeys(rid_of[x["id"]])]


class TagIn(BaseModel):
    resident_ids: list = []


class RemoveIn(BaseModel):
    reason: str = ""


class ClearedIn(BaseModel):
    cleared: bool


FIXED_KINDS = ("imprest_open",)


def build(db, get_user) -> APIRouter:
    r = APIRouter(prefix="/fin/cash", tags=["finance-cash"])

    @r.get("/register")
    async def register(account_id: str = OPERATING, user=Depends(get_user)):
        from recurring import refresh as recurring_refresh  # noqa: PLC0415
        await recurring_refresh(db)
        acct = await db.bank_accounts.find_one({"id": account_id}, {"_id": 0})
        rows = await db[REG].find({"account_id": account_id, "archived": {"$ne": True}}, {"_id": 0, "key": 0}).sort([("date", 1), ("at", 1)]).to_list(5000)
        run = cl_run = 0.0
        for y in rows:  # running balance follows the register date, not when the line was typed in
            base = y["kind"] in ("opening_balance", "opening_deposit")
            run = r2(y["amount"] if base else run + y["amount"])
            y["balance_after"] = run
            if base or y["kind"] in FIXED_KINDS:
                y["cleared"] = True
            if y.get("cleared"):
                cl_run = r2(y["amount"] if base else cl_run + y["amount"])
        pending = [y for y in rows if not y.get("cleared")]
        recon = {"cleared_balance": cl_run, "not_cleared_total": r2(sum(y["amount"] for y in pending)), "not_cleared_count": len(pending)}
        rows = rows[::-1][:300]
        await _with_residents(db, rows)
        from .cash_batches import batches_for  # noqa: PLC0415
        return {"account": acct, "rows": rows, "reconcile": recon, "batches": await batches_for(db, account_id)}

    @r.post("/register/{row_id}/cleared")
    async def set_cleared(row_id: str, body: ClearedIn, user=Depends(get_user)):
        x = await db[REG].find_one({"id": row_id, "archived": {"$ne": True}}, {"_id": 0, "id": 1})
        if not x:
            raise HTTPException(status_code=404, detail="Register line not found")
        await db[REG].update_one({"id": row_id}, {"$set": {"cleared": body.cleared, "cleared_at": _now() if body.cleared else None,
                                                           "cleared_by": user.get("name") or user.get("email") if body.cleared else None}})
        return {"id": row_id, "cleared": body.cleared}

    @r.get("/residents-list")
    async def residents_list(user=Depends(get_user)):  # noqa: ARG001
        from .common import RESIDENTS  # noqa: PLC0415
        rs = await db[RESIDENTS].find({}, {"_id": 0, "id": 1, "first_name": 1, "last_name": 1, "status": 1}).sort([("first_name", 1), ("last_name", 1)]).to_list(5000)
        return {"residents": [{"id": x["id"], "name": f"{x.get('first_name', '')} {x.get('last_name', '')}".strip(), "status": x.get("status")} for x in rs]}

    @r.post("/register/{row_id}/residents")
    async def tag_residents(row_id: str, body: TagIn, user=Depends(get_user)):
        """Super admin: name the resident(s) a bank / Petty Cash line came from or went to (reference only — no money moves)."""
        if user.get("role") != "super_admin":
            raise HTTPException(status_code=403, detail="Only a super admin can tag a resident")
        from .common import RESIDENTS  # noqa: PLC0415
        ids = [str(i) for i in body.resident_ids][:20]
        if ids and await db[RESIDENTS].count_documents({"id": {"$in": ids}}) != len(set(ids)):
            raise HTTPException(status_code=400, detail="Resident not found")
        if not (await db[REG].update_one({"id": row_id, "archived": {"$ne": True}}, {"$set": {"resident_ids": ids, "residents_tagged_by": user.get("email"), "residents_tagged_at": _now()}})).matched_count:
            raise HTTPException(status_code=404, detail="Entry not found")
        return {"ok": True}

    @r.get("/resident-savings")
    async def resident_savings(user=Depends(get_user)):  # noqa: ARG001
        return await savings_held(db)

    @r.get("/split-preview")
    async def split_preview(gross: float, user=Depends(get_user)):  # noqa: ARG001
        return {"gross": r2(gross), **floor_split(gross), "threshold": round(300 / 0.7, 2)}

    @r.post("/petty/open")
    async def open_petty(user=Depends(get_user)):
        return await ensure_petty(db, user.get("email"))

    @r.post("/petty/replenish")
    async def replenish(body: ReplenishIn, user=Depends(get_user)):
        petty = await ensure_petty(db, user.get("email"))
        short = r2(petty.get("imprest", IMPREST) - petty["balance"])
        amount = r2(body.amount or short)
        if short <= 0:
            raise HTTPException(status_code=422, detail="The drawer is already at its $2,000.00 float")
        if amount > short + 0.005:
            raise HTTPException(status_code=422, detail=f"Replenishing more than ${short:,.2f} would put the drawer over its $2,000.00 float")
        rows = await transfer(db, OPERATING, PETTY, amount, "petty_replenish", str(uuid.uuid4()), f"Petty Cash replenished from TEA-First Reliance ...1403 · ${amount:,.2f}", user.get("email"))
        return {"amount": amount, "rows": rows}

    @r.post("/register/{row_id}/remove-correction")
    async def remove_correction(row_id: str, body: RemoveIn = RemoveIn(), user=Depends(get_user)):
        """Super admin: take any register line off (with its reversal / sibling lines) and undo the record it came from."""
        if user.get("role") != "super_admin" or user.get("preview_by") or user.get("login_as_by"):
            raise HTTPException(status_code=403, detail="Only a super admin can remove an entry")
        if (await db[REG].find_one({"id": row_id}, {"_id": 0, "batch_id": 1}) or {}).get("batch_id"):
            raise HTTPException(status_code=409, detail="This line is in a reimbursement batch. Undo the batch first.")
        from .register_remove import remove_entry  # noqa: PLC0415
        return await remove_entry(db, row_id, user, (body.reason or "").strip() or "correction entry")

    @r.post("/petty/replenish/{ref}/undo")
    async def undo_replenish(ref: str, user=Depends(get_user)):
        """Super admin: reverse a replenishment recorded by mistake. Both rows are removed from the registers and both balances go back."""
        if await db[REG].find_one({"ref": ref, "batch_id": {"$exists": True}}, {"_id": 1}):
            raise HTTPException(status_code=409, detail="This replenishment is in a reimbursement batch. Undo the batch first.")
        if user.get("role") != "super_admin" or user.get("preview_by") or user.get("login_as_by"):
            raise HTTPException(status_code=403, detail="Only a super admin can undo a replenishment")
        rows = await db[REG].find({"kind": "petty_replenish", "ref": ref, "archived": {"$ne": True}}, {"_id": 0}).to_list(5)
        into = next((x for x in rows if x["account_id"] == PETTY), None)
        if not into:
            raise HTTPException(status_code=404, detail="Replenishment not found or already undone")
        petty = await db.bank_accounts.find_one({"id": PETTY}, {"_id": 0, "balance": 1})
        if petty["balance"] < into["amount"] - 0.005:
            raise HTTPException(status_code=409, detail=f"The drawer only holds ${petty['balance']:,.2f} — less than the ${into['amount']:,.2f} replenishment, so it can't be undone")
        ts, who = _now(), {"id": user.get("id"), "email": user.get("email"), "name": user.get("name")}
        claimed = await db[REG].update_many({"kind": "petty_replenish", "ref": ref, "archived": {"$ne": True}},
                                            {"$set": {"archived": True, "archived_at": ts, "archive_reason": "Replenishment undone", "undone_by": who}})
        if claimed.modified_count != len(rows):
            raise HTTPException(status_code=409, detail="This replenishment changed — reload and try again")
        for x in rows:
            await db.bank_accounts.update_one({"id": x["account_id"]}, {"$inc": {"balance": -x["amount"]}, "$set": {"updated_at": ts}})
        for acct in {x["account_id"] for x in rows}:
            await rebalance(db, acct)
        await db.sys_console_audit.insert_one({"id": str(uuid.uuid4()), "at": ts, "actor": who, "target_kind": "bank_account", "target_id": PETTY,
                                               "target_label": "Petty Cash Clearing Drawer", "action": "petty_replenish_undone",
                                               "changes": {"ref": ref, "amount": into["amount"], "date": into["date"], "memo": into["memo"], "rows": [x["id"] for x in rows]}})
        return {"amount": into["amount"], "undone": len(rows)}

    return r
