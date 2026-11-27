"""fin_paychecks — paycheck self-reporting, split verification, and ledger posting on verify."""
import re
from datetime import date
from typing import List, Literal, Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field
from pymongo.errors import DuplicateKeyError

from .common import BUCKETS, C, ENGINE, actor, derive_balances, get_or_404, history_entry, new_id, now, post_row, require_note, resident_or_404
from resident_engine.access import has

SOURCES = {"employer_paycheck": "paycheck_split", "outside_income": "outside_income", "cash_payment": "deposit", "ministry_work": "ministry_work"}
MINISTRY_NOTE = {"rent": "covered by ministry", "case_management": "covered by ministry", "checking": "cash disbursed"}
SPLIT_KEYS = ("tithe", "rent", "case_management", "savings", "loan", "checking")
SPLIT_BUCKET = {"rent": "escrow", "case_management": "program_fee", "savings": "savings", "loan": "loan", "checking": "checking"}
STATUSES = {"pending_verification", "verified", "flagged", "voided"}
EDITABLE = ("pending_verification", "flagged")
INTAKE = "paycheck_intake"
ONLY_INTAKE = "Paychecks are logged only from the Paycheck Intake card"


def require_intake(entry: Optional[str], user: dict) -> None:
    """Paycheck Intake is the one place a paycheck can be created."""
    if entry != INTAKE or user.get("role") in ("resident", "partner_user"):
        raise HTTPException(status_code=403, detail=ONLY_INTAKE)


class Split(BaseModel):
    tithe: float = Field(0, ge=0)
    rent: float = Field(0, ge=0)
    case_management: float = Field(0, ge=0)
    savings: float = Field(0, ge=0)
    loan: float = Field(0, ge=0)  # line of credit payback
    checking: float = Field(0, ge=0)


class Received(BaseModel):
    check: float = Field(0, ge=0)  # deposited into the bank (...1403)
    cash: float = Field(0, ge=0)  # into the Petty Cash drawer
    kept: float = Field(0, ge=0)  # stayed in the resident's own account — never posts to bank or Petty Cash


class ReceiveIn(BaseModel):
    method: Literal["check", "digital", "cash"]


class ClearCashIn(BaseModel):
    ids: List[str] = Field(min_length=1, max_length=500)
    note: str = Field("Paid out of the old portal", min_length=3, max_length=200)


class HandOutIn(BaseModel):
    from_account: Literal["petty", "bank"] = "petty"  # Ministry Work net pay: Petty Cash drawer or the bank


class PaycheckIn(BaseModel):
    resident_id: str
    pay_period_start: str
    pay_period_end: str
    employer: str = ""
    gross_amount: float = Field(gt=0)
    pay_date: str = ""
    hours: Optional[float] = Field(None, ge=0)
    source: str = "employer_paycheck"
    split: Split
    notes: str = ""
    legacy_backfill: bool = False  # a missing old-portal paycheck added while reconciling
    for_week: Optional[str] = None  # week-ending Friday picked in 'Fix this week' — the paycheck counts in that week
    override_reason: Optional[str] = None  # super admin only: log a self-log on an unpaid invoice week, or a split out of payment order
    order_note: Optional[str] = None  # staff reason (5+ letters) when the split skips the payment order
    client_token: Optional[str] = None  # one save = one paycheck (double-click guard)
    entry: Optional[str] = None  # must be 'paycheck_intake'
    no_cash: bool = False  # super admin: historical correction — updates the resident's ledger only, never the bank or petty cash
    received: Optional[Received] = None  # how the resident paid us: check → bank, cash → Petty Cash (must add up to the gross)


class VerifyIn(BaseModel):
    note: Optional[str] = None  # needed to approve an out-of-order split that has no reason yet
    no_cash: bool = False  # super admin: historical correction — no bank / petty cash posting


class FlagIn(BaseModel):
    notes: str


class PaycheckPatch(BaseModel):
    pay_period_start: Optional[str] = None
    pay_period_end: Optional[str] = None
    employer: Optional[str] = None
    gross_amount: Optional[float] = Field(None, gt=0)
    split: Optional[Split] = None
    received: Optional[Received] = None
    notes: Optional[str] = None
    reason: str


def _override_ok(user: dict, reason: Optional[str]) -> bool:
    return user.get("role") == "super_admin" and len(re.findall(r"[A-Za-z]", reason or "")) >= 5


PENDING_NOTICE = "Invoice not yet paid — paycheck logged as pending vendor payment."


async def _week_invoice(db, body) -> Optional[str]:
    """Invoice # of a live labor-invoice line for this resident whose pay date falls in the paycheck's Sat→Fri week."""
    from datetime import timedelta  # noqa: PLC0415

    from .dues import friday as _fri  # noqa: PLC0415
    try:
        fri = date.fromisoformat(body.for_week) if body.for_week else _fri(date.fromisoformat(body.pay_period_end))
    except ValueError:
        return None
    sat = (fri - timedelta(days=6)).isoformat()
    ids = await db[C["invoice_lines"]].distinct("invoice_id", {"resident_id": body.resident_id})
    inv = await db[C["invoices"]].find_one({"id": {"$in": ids}, "status": {"$ne": "voided"}, "voided": {"$ne": True}, "archived": {"$ne": True},
                                            "pay_date": {"$gte": sat, "$lte": fri.isoformat()}}, {"_id": 0, "invoice_number": 1})
    return inv["invoice_number"] if inv else None


async def invoice_pending(db, user: dict, rid: str, ppe: str, gross: float) -> Optional[dict]:
    """A paycheck on an unpaid invoice line is allowed; it's tagged as pending vendor payment."""
    from .selflog_undo import unpaid_line_on  # noqa: PLC0415
    hit = await unpaid_line_on(db, rid, ppe, gross)
    if not hit:
        return None
    return {"invoice_id": hit["inv"]["id"], "invoice_number": hit["inv"]["invoice_number"], "invoice_status": hit["inv"]["status"], "by": actor(user), "at": now()}


def _staff_only(p: dict, user: dict) -> dict:
    """The out-of-order reason is staff-only: partners and residents see the amounts, not the note."""
    if user.get("role") in ("partner_user", "resident") and p.get("waterfall"):
        p["waterfall"] = {k: v for k, v in p["waterfall"].items() if k not in ("note", "reviewed")}
    return p


async def _no_duplicate(db, body) -> None:
    """Hard stop: same resident, same week ending, same employer and same total (voided / archived don't count)."""
    from .dues import friday as _fri  # noqa: PLC0415

    def wk(p):
        try:
            return p.get("for_week") or _fri(date.fromisoformat(p["pay_period_end"])).isoformat()
        except (ValueError, TypeError, KeyError):
            return None
    mine, emp = wk(body.model_dump()), (body.employer or "").strip().lower()
    async for p in db[C["paychecks"]].find({"resident_id": body.resident_id, "gross_amount": round(body.gross_amount, 2), "status": {"$ne": "voided"}, "archived": {"$ne": True}},
                                           {"_id": 0, "id": 1, "for_week": 1, "pay_period_end": 1, "employer": 1}):
        if (p.get("employer") or "").strip().lower() == emp and wk(p) == mine:
            raise HTTPException(status_code=409, detail=f"Duplicate paycheck — {p.get('employer') or 'this employer'} ${body.gross_amount:,.2f} is already logged for the week ending {mine}")


def _balanced(split: dict, gross: float) -> None:
    if abs(sum(split.values()) - gross) > 0.005:
        raise HTTPException(status_code=422, detail=f"Split must sum to the gross amount "
                                                    f"(${sum(split.values()):,.2f} ≠ ${gross:,.2f})")


async def _editable(db, pid: str) -> dict:
    pc = await get_or_404(db, "paychecks", pid, "Paycheck")
    if pc["status"] not in EDITABLE:
        raise HTTPException(status_code=409, detail=f"A {pc['status']} paycheck is locked — post a ledger correction instead")
    return pc


class CorrectionEntry(BaseModel):
    bucket: str
    direction: str
    amount: float = Field(..., gt=0)
    original_txn_id: Optional[str] = None


class CorrectionIn(BaseModel):
    reason: str
    entries: list[CorrectionEntry] = Field(..., min_length=1, max_length=10)


def _not_posted(pc: dict, what: str) -> None:
    if pc.get("ledger_already_posted") and not pc.get("ledger_corrected"):
        raise HTTPException(status_code=409, detail=f"This paycheck's money is already in the ledger. Post a ledger correction before you {what} it")


async def apply_correction(db, user: dict, pc: dict, new: dict, reason: str, balance: bool = True) -> dict:
    """Change a verified paycheck's numbers; only the differences post to the ledger."""
    if "split" in new:
        new["split"] = {k: round(v, 2) for k, v in new["split"].items()}
    if "gross_amount" in new:
        new["gross_amount"] = round(new["gross_amount"], 2)
    merged = {**pc, **new}
    if merged["pay_period_start"] > merged["pay_period_end"]:
        raise HTTPException(status_code=422, detail="Pay period start must be on or before the end")
    left = lambda p: round(p["gross_amount"] - sum((p.get("split") or {}).values()), 2)  # noqa: E731
    if balance and not (pc.get("legacy_import") and left(pc) == left(merged)):
        _balanced(merged["split"], merged["gross_amount"])
    changes = {k: {"from": pc.get(k), "to": v} for k, v in new.items() if pc.get(k) != v}
    if not changes:
        raise HTTPException(status_code=422, detail="Nothing changed")
    old = pc.get("split") or {}
    rows = []
    for key, bucket in SPLIT_BUCKET.items():
        d = round(merged["split"].get(key, 0) - (old.get(key) or 0), 2)
        if d:
            rows.append(await post_row(db, user, resident_id=pc["resident_id"], type="correction", bucket=bucket, amount=abs(d),
                                       direction="credit" if d > 0 else "debit", description=f"Paycheck correction · {merged['pay_period_end']} · {reason}",
                                       reference_id=pc["id"], reference_type="paycheck_correction", reason=reason))
    summary = ", ".join(f"{'−' if x['direction'] == 'debit' else '+'}${x['amount']:,.2f} {x['bucket']}" for x in rows) or "no bucket change"
    await db[C["paychecks"]].update_one({"id": pc["id"]}, {
        "$set": {**new, "ledger_corrected": True, "updated_at": now()},
        "$push": {"correction_txn_ids": {"$each": [x["id"] for x in rows]},
                  "history": {**history_entry(user, pc["status"], pc["status"], f"Ledger correction · {summary} · {reason}"),
                              "changes": changes, "correction_txn_ids": [x["id"] for x in rows]}}})
    return {"paycheck": await get_or_404(db, "paychecks", pc["id"], "Paycheck"), "rows": rows}


async def truth(db, rid: str) -> None:
    from .pc_truth import after_change  # noqa: PLC0415
    await after_change(db, rid)


def _received(rec, gross: float) -> dict:
    """Check + cash the resident handed over must add up to the paycheck."""
    if rec is None:
        raise HTTPException(status_code=422, detail="Enter how the resident paid: the check amount (goes to the bank) and the cash amount (goes to Petty Cash)")
    out = {"check": round(rec.check, 2), "cash": round(rec.cash, 2), "kept": round(rec.kept, 2)}
    if abs(out["check"] + out["cash"] + out["kept"] - round(gross, 2)) > 0.005:
        raise HTTPException(status_code=422, detail=f"Bank ${out['check']:,.2f} + Petty Cash ${out['cash']:,.2f} + kept ${out['kept']:,.2f} must add up to the paycheck ${gross:,.2f}")
    return out


async def hand_out(db, pid: str, body, user: dict) -> dict:
    """Hand out an approved paycheck's Cash in Hand: Petty Cash (or, Ministry Work / TEA Stipend only, the bank) drops by it."""
    pc = await get_or_404(db, "paychecks", pid, "Paycheck")
    from .cash_ledger import OPERATING, PETTY, REG  # noqa: PLC0415
    posted = await db[REG].find_one({"account_id": {"$in": [PETTY, OPERATING]}, "kind": {"$in": ["payroll_float", "cash_back", "cash_receipt", "ministry_payout"]}, "ref": pid, "archived": {"$ne": True}}, {"_id": 1})
    if pc["status"] != "verified" or pc.get("archived") or pc.get("cash_cleared") or pc.get("received_at") or (posted and not pc.get("no_cash")):
        raise HTTPException(status_code=409, detail="Only an approved paycheck whose cash isn't on the Petty Cash register yet can be recorded")
    from .cash_ledger import cash_out  # noqa: PLC0415
    split = dict(pc["split"])
    unplaced = round(pc["gross_amount"] - sum(v or 0 for v in split.values()), 2)
    if unplaced >= 0.01:  # auto-log left the rest unplaced: it is the resident's Cash in Hand
        split["checking"] = round((split.get("checking") or 0) + unplaced, 2)
    n = cash_out(split)
    if n <= 0:
        raise HTTPException(status_code=422, detail="This paycheck has no Cash in Hand — fix the split with a ledger correction first")
    claim = await db[C["paychecks"]].update_one({"id": pid, "no_cash": pc.get("no_cash"), "cash_handed_at": {"$exists": False}}, {
        "$set": {"no_cash": False, "split": split, "cash_handed_by": actor(user), "cash_handed_at": now()},
        "$push": {"history": history_entry(user, "verified", "verified", f"{'TEA Stipend' if pc.get('stipend') else 'Ministry Work'} net pay · ${n:,.2f} cash disbursed from {'the bank' if body and body.from_account == 'bank' else 'Petty Cash'}"
                                           if pc.get("source") == "ministry_work" else f"Cash handed out · ${n:,.2f} from the Petty Cash drawer")}})
    if not claim.modified_count:
        raise HTTPException(status_code=409, detail="Cash was already handed out — reload")
    if unplaced >= 0.01:
        await post_row(db, user, resident_id=pc["resident_id"], type=SOURCES[pc["source"]], bucket="checking", amount=unplaced, direction="credit",
                       description=f"{pc.get('employer') or 'Paycheck'} · checking · {pc['pay_period_start']}→{pc['pay_period_end']} · cash handed out",
                       reference_id=pid, reference_type="fin_paychecks")
    from .cash_ledger import PETTY as _P, is_invoiced, post as reg_post  # noqa: PLC0415
    if pc.get("source") == "ministry_work":  # only the net is real money: paid out from the bank or the Petty Cash drawer
        src = (body.from_account if body else None) or "petty"
        acct = OPERATING if src == "bank" else _P
        await db[C["paychecks"]].update_one({"id": pid}, {"$set": {"disbursed_from": src}})
        await reg_post(db, acct, -n, "ministry_payout", pid, f"{'TEA Stipend' if pc.get('stipend') else 'Ministry Work'} net pay · cash disbursed to resident ({'bank' if src == 'bank' else 'Petty Cash'}) · {pc.get('employer') or 'Ministry'} · {pc['pay_period_start']}→{pc['pay_period_end']}",
                       user.get("email"), now(), auto=False, extra={"resident_id": pc["resident_id"], "paycheck_id": pid})
        return await get_or_404(db, "paychecks", pid, "Paycheck")
    inv = await is_invoiced(db, pc)
    await reg_post(db, _P, -n, "payroll_float" if inv else "cash_back", pid,
                   f"{'Payday float' if inv else 'Cash-back to resident'} · cash handed out · {pc.get('employer') or 'Paycheck'} · {pc['pay_period_start']}→{pc['pay_period_end']}",
                   user.get("email"), now(), auto=False, extra={"resident_id": pc["resident_id"], "paycheck_id": pid})
    return await get_or_404(db, "paychecks", pid, "Paycheck")


def build(db, get_user) -> APIRouter:
    r = APIRouter(prefix="/fin/paychecks", tags=["finance-engine"])

    @r.post("", status_code=201)
    async def submit_paycheck(body: PaycheckIn, user=Depends(get_user)):
        require_intake(body.entry, user)
        kept = (body.received.kept if body.received else 0) or 0  # stayed in the resident's own account — may be their Cash in Hand / tithe
        if body.source == "cash_payment" and (body.split.checking or 0) + (body.split.tithe or 0) > kept + 0.005:
            raise HTTPException(status_code=422, detail="A cash payment stays with TEA — put it in Rent, PACT Fee, Line of Credit payback or Savings, not Cash in Hand or tithe"
                                                        + (f" (only the ${kept:,.2f} kept in the resident's account can be Cash in Hand or tithe)" if kept else ""))
        if body.source in ("employer_paycheck", "outside_income", "ministry_work") and not body.legacy_backfill:  # owner: every paycheck comes from an invoice
            raise HTTPException(status_code=422, detail="Every paycheck must come from an invoice. Create the employer invoice first "
                                                        "(use LIFE LLC / OUTSIDE SOURCE INCOME when the employer isn't known), then log it from that invoice.")
        if body.source == "employer_paycheck":
            num = await _week_invoice(db, body)
            if num:
                raise HTTPException(status_code=409, detail=f"This week already has invoice pay (#{num}). Pick that invoice in the form instead of typing a paycheck — otherwise the pay counts twice.")
        if body.source not in SOURCES:
            raise HTTPException(status_code=422, detail=f"source must be one of {sorted(SOURCES)}")
        if body.pay_period_start > body.pay_period_end:
            raise HTTPException(status_code=422, detail="Pay period start must be on or before the end")
        split = {k: round(v, 2) for k, v in body.split.model_dump().items()}
        _balanced(split, body.gross_amount)
        await resident_or_404(db, body.resident_id)
        if body.no_cash and not has(user, "paycheck_corrections"):
            raise HTTPException(status_code=403, detail="You need the Paycheck corrections permission to mark a historical correction")
        from .waterfall import letters, record_skip  # noqa: PLC0415
        if body.client_token:
            same = await db[C["paychecks"]].find_one({"client_token": body.client_token}, {"_id": 0})
            if same:
                return same
        await _no_duplicate(db, body)
        if not body.legacy_backfill and not body.no_cash and body.source != "outside_income":
            from .dues import friday as _fw  # noqa: PLC0415
            from .pay_timing import check_paycheck_week  # noqa: PLC0415
            try:
                _wk = date.fromisoformat(body.for_week) if body.for_week else _fw(date.fromisoformat(body.pay_period_end[:10]))
            except ValueError:
                _wk = None
            await check_paycheck_week(db, body.resident_id, _wk)
        inv_ov = await invoice_pending(db, user, body.resident_id, body.pay_period_end, body.gross_amount) if body.source == "employer_paycheck" else None
        if split["loan"]:
            from .box_truth import paycheck_boxes  # noqa: PLC0415
            owed = (await paycheck_boxes(db, body.resident_id))["line_of_credit"]
            if split["loan"] > owed + 0.005:
                raise HTTPException(status_code=422, detail=f"Line of credit payback is more than what's owed (${max(owed, 0):,.2f})")
        ts = now()
        seen = ts
        if body.for_week:
            from .dues import friday as _fri  # noqa: PLC0415
            from .week_loc import arrived_at  # noqa: PLC0415
            try:
                wk = date.fromisoformat(body.for_week)
            except ValueError:
                raise HTTPException(status_code=422, detail="for_week must be a date") from None
            if wk != _fri(wk):
                raise HTTPException(status_code=422, detail="for_week must be a week-ending Friday")
            lk = await db["fin_dues_week_locks"].find_one({"resident_id": body.resident_id, "week": wk.isoformat(), "active": True}, {"_id": 0})
            if lk:
                if not has(user, "paycheck_corrections"):
                    raise HTTPException(status_code=409, detail="That week was hand-locked — it needs the Paycheck corrections permission to log a paycheck on it")
                from .week_locks import release  # noqa: PLC0415
                await release(db, lk, actor(user), "Paycheck logged from Paycheck Intake — the paycheck now decides this week")
            seen = arrived_at(wk)
        from .cash_ledger import is_invoiced  # noqa: PLC0415
        rec = None
        if not body.no_cash and not body.legacy_backfill and not await is_invoiced(db, {"resident_id": body.resident_id, "pay_period_end": body.pay_period_end, "invoice_pending": inv_ov}):
            rec = _received(body.received, body.gross_amount)
        doc = {"id": new_id(), **body.model_dump(), "received": rec, "gross_amount": round(body.gross_amount, 2), "split": split,
               "self_reported_at": seen, "self_reported_by": actor(user), "verified_by": None, "verified_at": None,
               "status": "pending_verification", "ledger_txn_ids": [], "engine_recommendation": ENGINE,
               "created_at": ts, "history": [history_entry(user, None, "pending_verification", "Submitted")],
               "vendor_status": "waiting", "vendor_received_at": None, "vendor_check_id": None}  # counts as Money in once its vendor check is recorded
        from .waterfall import check  # noqa: PLC0415
        doc["waterfall"] = await check(db, body.resident_id, {k: v for k, v in split.items() if k in SPLIT_BUCKET or k == "tithe"}, body.for_week)
        skip_note = None
        if doc["waterfall"]["breaks"]:
            ex = doc["waterfall"]["expected"]
            skip_note = (body.order_note or body.override_reason or "").strip() or None
            if letters(skip_note) < 5:
                if not has(user, "paycheck_corrections"):
                    raise HTTPException(status_code=422, detail=f"This split skips the payment order (PACT Fee → Rent → Line of Credit → Cash in Hand): {' · '.join(b['text'] for b in doc['waterfall']['breaks'])}. "
                                                                f"Add a reason (at least 5 letters) to log it anyway, or use the normal order — PACT Fee ${ex['case_management']:,.2f} · Rent ${ex['rent']:,.2f} · LOC ${ex['loan']:,.2f} · Cash ${ex['checking']:,.2f}.")
                skip_note = None  # super admin without a real reason: stays a Problems Inbox item
        if inv_ov:
            doc["invoice_pending"] = inv_ov
        if body.client_token:
            doc["client_token"] = body.client_token
        try:
            await db[C["paychecks"]].insert_one(dict(doc))
        except DuplicateKeyError:
            return await db[C["paychecks"]].find_one({"client_token": body.client_token}, {"_id": 0})
        if doc["waterfall"]["breaks"]:
            await record_skip(db, user, doc, skip_note, at_log=True)
            doc = {**await get_or_404(db, "paychecks", doc["id"], "Paycheck"), **({"notice": doc["notice"]} if doc.get("notice") else {})}
        if inv_ov:
            await db.fin_audit_log.insert_one({"id": new_id(), "action": "paycheck_on_unpaid_invoice", "by": actor(user), "at": now(), "resident_id": body.resident_id, "paycheck_id": doc["id"],
                                               "pay_period_end": body.pay_period_end, "gross": doc["gross_amount"], "invoice_id": inv_ov["invoice_id"]})
            doc["notice"] = PENDING_NOTICE
        if body.source == "cash_payment":  # cash handed over in person: counts right away, Petty Cash goes up
            return await verify_paycheck(doc["id"], VerifyIn(note="Cash payment from the resident — counts right away"), user)
        return doc

    @r.get("")
    async def list_paychecks(resident_id: Optional[str] = None, status: Optional[str] = None, view: str = "active",
                             limit: int = Query(1000, ge=1, le=5000), user=Depends(get_user)):
        if status and status not in STATUSES:
            raise HTTPException(status_code=422, detail=f"status must be one of {sorted(STATUSES)}")
        arch = {"archived": True} if view == "archived" else {} if view == "all" else {"archived": {"$ne": True}}
        flt = {**arch, **{k: v for k, v in {"resident_id": resident_id, "status": status}.items() if v}}
        if not resident_id and view != "archived":
            from resident_engine.archive import archived_ids, not_archived  # noqa: PLC0415
            flt.update(not_archived(await archived_ids(db)))
        pcs = await db[C["paychecks"]].find(flt, {"_id": 0}).sort("created_at", -1).to_list(limit)
        pcs.sort(key=lambda p: (p.get("for_week") or p.get("pay_period_end") or "", p.get("created_at") or ""), reverse=True)  # by pay week, not by when it was typed
        from .cash_ledger import PETTY, REG  # noqa: PLC0415
        from .cash_ledger import OPERATING  # noqa: PLC0415
        on_reg = set(await db[REG].distinct("ref", {"account_id": {"$in": [PETTY, OPERATING]}, "kind": {"$in": ["payroll_float", "cash_back", "cash_receipt", "ministry_payout"]}, "archived": {"$ne": True},
                                                    "ref": {"$in": [p["id"] for p in pcs if p.get("status") == "verified"]}}))
        two = set(await db[C["invoice_lines"]].distinct("paycheck_id", {"paycheck_id": {"$in": [p["id"] for p in pcs]}, "covers_week": {"$exists": True}}))
        for p in pcs:
            p["two_weeks_half"] = p["id"] in two
            p["cash_registered"] = p["id"] in on_reg
            p["invoice_backed"] = (p.get("source_info") or {}).get("kind") == "invoice" or bool(p.get("invoice_pending") or p.get("invoice_id"))
        lines = {}
        async for t in db[C["transactions"]].find({"bucket": "loan", "paycheck_id": {"$in": [p["id"] for p in pcs]}, "excluded_from_balance": {"$ne": True}, "archived": {"$ne": True}},
                                                  {"_id": 0, "id": 1, "paycheck_id": 1, "amount": 1, "direction": 1, "reason": 1, "description": 1, "created_by": 1, "created_at": 1}).sort("created_at", 1):
            lines.setdefault(t["paycheck_id"], []).append(t)
        return {"paychecks": [_staff_only({**p, "loan_lines": lines.get(p["id"], [])}, user) for p in pcs]}

    @r.get("/{pid}")
    async def get_paycheck(pid: str, user=Depends(get_user)):
        return _staff_only(await get_or_404(db, "paychecks", pid, "Paycheck"), user)

    @r.patch("/{pid}/verify")
    async def verify_paycheck(pid: str, body: Optional[VerifyIn] = None, user=Depends(get_user)):
        pc = await _editable(db, pid)
        if body and body.no_cash:
            if not has(user, "paycheck_corrections"):
                raise HTTPException(status_code=403, detail="You need the Paycheck corrections permission to mark a historical correction")
            pc = {**pc, "no_cash": True}  # saved with the approval below, so a failed approve leaves nothing behind
        w = pc.get("waterfall") or {}
        new_path = bool(w.get("order_skipped"))
        if w.get("breaks") and not w.get("reviewed"):
            from .waterfall import letters, record_skip  # noqa: PLC0415
            note = ((body.note if body else None) or "").strip() or None
            if user.get("role") != "super_admin" and letters(note) < 5:
                raise HTTPException(status_code=422, detail="This paycheck's split skips the payment order — add a reason (at least 5 letters) to approve it")
            if note or not w.get("order_skipped"):
                await record_skip(db, user, pc, note)
            new_path = True
        if pc.get("ledger_already_posted"):
            await db[C["paychecks"]].update_one({"id": pid, "status": pc["status"]}, {
                "$set": {"status": "verified", "verified_by": actor(user), "verified_at": now()},
                "$push": {"history": history_entry(user, pc["status"], "verified", "Kept · money already in the ledger, nothing posted")}})
            await truth(db, pc["resident_id"])
            return await get_or_404(db, "paychecks", pid, "Paycheck")
        _balanced(pc["split"], pc["gross_amount"])
        claim = await db[C["paychecks"]].update_one({"id": pid, "status": pc["status"]},
                                                    {"$set": {"status": "verified", "verified_by": actor(user),
                                                              "verified_at": now(), **({"no_cash": True} if pc.get("no_cash") else {})},
                                                     "$push": {"history": history_entry(user, pc["status"], "verified", "Approved · posted to ledger" + (" · historical correction, no cash movement" if pc.get("no_cash") else ""))}})
        if not claim.modified_count:
            raise HTTPException(status_code=409, detail="Paycheck changed — reload and try again")
        ids = []
        tithe = round(pc["split"].get("tithe", 0) or 0, 2)
        for key, bucket in SPLIT_BUCKET.items():
            amt = round((pc["split"].get(key, 0) or 0) + (tithe if key == "checking" else 0), 2)
            if amt > 0:
                loan = key == "loan"
                row = await post_row(db, user, resident_id=pc["resident_id"], type="loan_repaid" if loan else SOURCES[pc["source"]],
                                     bucket=bucket, amount=amt, direction="credit",
                                     description=f"{pc.get('employer') or 'Paycheck'} · {key.replace('_', ' ')} · "
                                                 f"{pc['pay_period_start']}→{pc['pay_period_end']}",
                                     reference_id=pid, reference_type="fin_paychecks", **({"paycheck_id": pid} if loan else {}))
                ids.append(row["id"])
        if tithe > 0:  # tithe is paid out of Cash in Hand: money out, never rent / CM
            row = await post_row(db, user, resident_id=pc["resident_id"], type="tithe", bucket="checking", amount=tithe, direction="debit", tag="tithe",
                                 description=f"{pc.get('employer') or 'Paycheck'} · tithe given · {pc['pay_period_start']}→{pc['pay_period_end']}",
                                 reference_id=pid, reference_type="fin_paychecks")
            ids.append(row["id"])
        await db[C["paychecks"]].update_one({"id": pid}, {"$set": {"ledger_txn_ids": ids}})
        from .cash_ledger import on_paycheck_verified  # noqa: PLC0415
        await on_paycheck_verified(db, {**pc, "verified_at": now()}, user.get("email"))
        from .funding import evaluate  # noqa: PLC0415
        await evaluate(db, user, pc["resident_id"], "paycheck verified")
        from .assessments import settle  # noqa: PLC0415
        await settle(db, user, pc["resident_id"])
        if not new_path:
            await truth(db, pc["resident_id"])
        return await get_or_404(db, "paychecks", pid, "Paycheck")

    @r.post("/clear-cash")
    async def clear_cash(body: ClearCashIn, user=Depends(get_user)):
        """Reconciled outside the new Petty Cash (e.g. paid out of the old portal): clears the Hand Out Cash warning, no money moves."""
        from .cash_ledger import OPERATING, PETTY, REG  # noqa: PLC0415
        on_reg = set(await db[REG].distinct("ref", {"account_id": {"$in": [PETTY, OPERATING]}, "ref": {"$in": body.ids}, "archived": {"$ne": True},
                                                    "kind": {"$in": ["payroll_float", "cash_back", "cash_receipt", "ministry_payout"]}}))
        stamp = {"by": actor(user), "at": now(), "note": body.note.strip()}
        done = []
        for pid in body.ids:
            pc = await db[C["paychecks"]].find_one({"id": pid}, {"_id": 0, "status": 1, "archived": 1, "no_cash": 1, "cash_cleared": 1, "received_at": 1})
            if not pc or pc["status"] != "verified" or pc.get("archived") or pc.get("cash_cleared") or pc.get("received_at") or (pid in on_reg and not pc.get("no_cash")):
                continue
            await db[C["paychecks"]].update_one({"id": pid}, {"$set": {"cash_cleared": stamp},
                                                              "$push": {"history": history_entry(user, "verified", "verified", f"Reconciled · {stamp['note']} · Petty Cash not touched")}})
            done.append(pid)
        return {"cleared": done, "skipped": [i for i in body.ids if i not in done]}

    @r.post("/{pid}/receive")
    async def receive_paycheck(pid: str, body: ReceiveIn, user=Depends(get_user)):
        """Resident paid us (not invoice-backed). Check: bank + face value, Petty Cash − Cash in Hand. Digital: bank + amount due only.
        Cash: Petty Cash + (paycheck − Cash in Hand). Amount due = everything in the split except Cash in Hand."""
        from .cash_ledger import OPERATING, PETTY, REG, cash_out, is_invoiced, on_paycheck_verified, post as reg_post  # noqa: PLC0415
        pc = await get_or_404(db, "paychecks", pid, "Paycheck")
        posted = await db[REG].find_one({"account_id": {"$in": [PETTY, OPERATING]}, "ref": pid, "archived": {"$ne": True},
                                         "kind": {"$in": ["payroll_float", "cash_back", "cash_receipt", "ministry_payout", "check_deposit", "digital_payment"]}}, {"_id": 1})
        if pc["status"] != "verified" or pc.get("archived") or pc.get("cash_cleared") or pc.get("received_at") or (posted and not pc.get("no_cash")):
            raise HTTPException(status_code=409, detail="Only an approved paycheck that hasn't been reconciled yet can be received")
        if pc.get("source") == "ministry_work" or await is_invoiced(db, pc):
            raise HTTPException(status_code=409, detail="Invoice-backed: the employer pays the invoice into the bank — use Hand Out Cash or Reconciled (old portal)")
        g, n = pc["gross_amount"], cash_out(pc["split"])
        due = round(g - n, 2)
        ts = now()
        rec = {"method": body.method, "reported_total": g, "due": due, **({"check": g} if body.method == "check" else {"cash": g} if body.method == "cash" else {"digital": due})}
        claim = await db[C["paychecks"]].update_one({"id": pid, "received_at": {"$exists": False}}, {
            "$set": {"received": rec, "received_at": ts, "received_by": actor(user), "no_cash": False},
            "$push": {"history": history_entry(user, "verified", "verified", {
                "check": f"Check ${g:,.2f} deposited to the bank · ${n:,.2f} Cash in Hand from Petty Cash",
                "cash": f"Cash ${g:,.2f} received · ${g - n:,.2f} into Petty Cash (${n:,.2f} kept as Cash in Hand)",
                "digital": f"Zelle/Cash App ${due:,.2f} into the bank · ${g:,.2f} reported income tracked only · Petty Cash not touched"}[body.method])}})
        if not claim.modified_count:
            raise HTTPException(status_code=409, detail="Already received — reload")
        if body.method == "digital":
            who = f"{pc.get('employer') or 'Paycheck'} · {pc['pay_period_start']}→{pc['pay_period_end']}"
            await reg_post(db, OPERATING, due, "digital_payment", pid, f"Zelle / Cash App from the resident (amount due) · {who}", user.get("email"), ts,
                           auto=False, extra={"resident_id": pc["resident_id"], "paycheck_id": pid, "reported_total": g})
        else:
            await on_paycheck_verified(db, {**pc, "received": rec, "no_cash": False, "verified_at": ts}, user.get("email"))
        return await get_or_404(db, "paychecks", pid, "Paycheck")

    @r.post("/{pid}/hand-out-cash")
    async def hand_out_cash(pid: str, body: Optional[HandOutIn] = None, user=Depends(get_user)):
        """Auto-logged invoice paychecks were approved ledger-only; a super admin hands out the Cash in Hand now and Petty Cash drops by it."""
        if not has(user, "hand_out_cash"):
            raise HTTPException(status_code=403, detail="You need the Hand out cash permission — the Financial Admin uses her board")
        return await hand_out(db, pid, body, user)


    @r.patch("/{pid}/flag")
    async def flag_paycheck(pid: str, body: FlagIn, user=Depends(get_user)):
        if not body.notes.strip():
            raise HTTPException(status_code=422, detail="Notes are required to flag a paycheck")
        pc = await _editable(db, pid)
        await db[C["paychecks"]].update_one({"id": pid}, {"$set": {"status": "flagged", "notes": body.notes.strip(),
                                                                   "flagged_by": actor(user), "flagged_at": now()},
                                                          "$push": {"history": history_entry(user, pc["status"], "flagged", body.notes.strip())}})
        out = await get_or_404(db, "paychecks", pid, "Paycheck")
        from .funding import evaluate  # noqa: PLC0415
        await evaluate(db, user, out["resident_id"], "paycheck flagged")
        return out

    @r.patch("/{pid}")
    async def edit_paycheck(pid: str, body: PaycheckPatch, user=Depends(get_user)):
        reason = require_note(body.reason, "edit a paycheck")
        pc = await _editable(db, pid)
        _not_posted(pc, "edit")
        new = {k: v for k, v in body.model_dump(exclude={"reason"}, exclude_none=True).items()}
        if "split" in new:
            new["split"] = {k: round(v, 2) for k, v in new["split"].items()}
        if "gross_amount" in new:
            new["gross_amount"] = round(new["gross_amount"], 2)
        changes = {k: {"from": pc.get(k), "to": v} for k, v in new.items() if pc.get(k) != v}
        if not changes:
            raise HTTPException(status_code=422, detail="Nothing changed")
        merged = {**pc, **new}
        if merged["pay_period_start"] > merged["pay_period_end"]:
            raise HTTPException(status_code=422, detail="Pay period start must be on or before the end")
        _balanced(merged["split"], merged["gross_amount"])
        if merged.get("received"):
            new["received"] = _received(Received(**merged["received"]), merged["gross_amount"])
        elif "gross_amount" in new and pc.get("received"):
            raise HTTPException(status_code=422, detail="Update the check and cash amounts to match the new paycheck amount")
        entry = {**history_entry(user, pc["status"], pc["status"], reason), "changes": changes}
        res = await db[C["paychecks"]].update_one({"id": pid, "status": pc["status"]},
                                                  {"$set": {**new, "updated_at": now()}, "$push": {"history": entry}})
        if not res.modified_count:
            raise HTTPException(status_code=409, detail="Paycheck changed — reload and try again")
        return await get_or_404(db, "paychecks", pid, "Paycheck")

    async def _ledger_rows(pc: dict) -> list:
        ors = [{"id": {"$in": pc.get("ledger_txn_ids") or []}}, {"reference_id": pc["id"]}]
        if (pc.get("legacy") or {}).get("source_id"):
            ors.append({"legacy.linked_paycheck_id": pc["legacy"]["source_id"]})
        return await db[C["transactions"]].find({"resident_id": pc["resident_id"], "$or": ors, "excluded_from_balance": {"$ne": True}},
                                                {"_id": 0, "legacy": 0}).sort("created_at", 1).to_list(200)

    @r.get("/{pid}/ledger")
    async def paycheck_ledger(pid: str, user=Depends(get_user)):  # noqa: ARG001
        pc = await get_or_404(db, "paychecks", pid, "Paycheck")
        return {"rows": await _ledger_rows(pc), "buckets": list(BUCKETS)}

    @r.post("/{pid}/corrections", status_code=201)
    async def post_correction(pid: str, body: CorrectionIn, user=Depends(get_user)):
        from resident_engine.access import has  # noqa: PLC0415
        if not has(user, "ledger_corrections"):
            raise HTTPException(status_code=403, detail="Only a super admin or someone with the Ledger corrections permission can post ledger corrections")
        reason = require_note(body.reason, "post a ledger correction")
        pc = await get_or_404(db, "paychecks", pid, "Paycheck")
        if pc["status"] == "voided":
            raise HTTPException(status_code=409, detail="Paycheck is voided")
        linked = {t["id"] for t in await _ledger_rows(pc)}
        for e in body.entries:
            if e.bucket not in BUCKETS:
                raise HTTPException(status_code=422, detail=f"bucket must be one of {list(BUCKETS)}")
            if e.direction not in ("debit", "credit"):
                raise HTTPException(status_code=422, detail="direction must be 'debit' or 'credit'")
            if e.original_txn_id and e.original_txn_id not in linked:
                raise HTTPException(status_code=422, detail="original_txn_id must be one of this paycheck's ledger rows")
        rows = [await post_row(db, user, resident_id=pc["resident_id"], type="correction", bucket=e.bucket, amount=e.amount,
                               direction=e.direction, description=f"Paycheck correction · {pc['pay_period_end']} · {reason}",
                               reference_id=pid, reference_type="paycheck_correction", reason=reason,
                               original_txn_id=e.original_txn_id) for e in body.entries]
        summary = ", ".join(f"{'−' if x['direction'] == 'debit' else '+'}${x['amount']:,.2f} {x['bucket']}" for x in rows)
        await db[C["paychecks"]].update_one({"id": pid}, {
            "$set": {"ledger_corrected": True, "updated_at": now()},
            "$push": {"correction_txn_ids": {"$each": [x["id"] for x in rows]},
                      "history": {**history_entry(user, pc["status"], pc["status"], f"Ledger correction · {summary} · {reason}"),
                                  "correction_txn_ids": [x["id"] for x in rows]}}})
        return {"paycheck": await get_or_404(db, "paychecks", pid, "Paycheck"), "rows": rows}

    @r.post("/{pid}/correct-split", status_code=201)
    async def correct_split(pid: str, body: PaycheckPatch, user=Depends(get_user)):
        """Ledger correction in the Edit layout: change the numbers, and only the differences post to the ledger."""
        from resident_engine.access import has  # noqa: PLC0415
        if not has(user, "ledger_corrections"):
            raise HTTPException(status_code=403, detail="Only a super admin or someone with the Ledger corrections permission can post ledger corrections")
        reason = require_note(body.reason, "post a ledger correction")
        pc = await get_or_404(db, "paychecks", pid, "Paycheck")
        if pc["status"] != "verified" or pc.get("archived"):
            raise HTTPException(status_code=409, detail="Only a verified paycheck can get a ledger correction — edit it before approving")
        new = {k: v for k, v in body.model_dump(exclude={"reason", "notes"}, exclude_none=True).items()}
        return await apply_correction(db, user, pc, new, reason)

    @r.patch("/{pid}/void")
    async def void_paycheck(pid: str, body: FlagIn, user=Depends(get_user)):
        note = require_note(body.notes, "void a paycheck")
        pc = await _editable(db, pid)
        _not_posted(pc, "void")
        res = await db[C["paychecks"]].update_one({"id": pid, "status": pc["status"]}, {
            "$set": {"status": "voided", "voided_by": actor(user), "voided_at": now()},
            "$push": {"history": history_entry(user, pc["status"], "voided", note)}})
        if not res.modified_count:
            raise HTTPException(status_code=409, detail="Paycheck changed — reload and try again")
        out = await get_or_404(db, "paychecks", pid, "Paycheck")
        from .funding import evaluate  # noqa: PLC0415
        await evaluate(db, user, out["resident_id"], "paycheck voided")
        await truth(db, out["resident_id"])
        return out

    async def _reverse(pc: dict, user: dict, note: str) -> int:
        """Reverse every ledger row a verified paycheck posted (and its Petty Cash / bank rows)."""
        pid = pc["id"]
        n = 0
        for t in await _ledger_rows(pc):
            if t.get("voided") or t.get("void_of"):
                continue
            row = await post_row(db, user, resident_id=t["resident_id"], type="correction", bucket=t["bucket"], amount=t["amount"],
                                 direction="credit" if t["direction"] == "debit" else "debit", description=f"Paycheck voided · {pc['pay_period_end']} · {note}",
                                 reference_id=pid, reference_type="paycheck_correction", reason=note, original_txn_id=t["id"], void_of=t["id"])
            await db[C["transactions"]].update_one({"id": t["id"]}, {"$set": {"voided": True, "voided_by_txn": row["id"]}})
            n += 1
        await db.fin_expected_paychecks.update_many({"paycheck_id": pid, "status": "posted"}, {"$set": {"status": "expected", "locked_at": None, "reopened_at": now()},
                                                                                              "$unset": {"paycheck_id": 1, "ledger_txn_ids": 1, "posted_amount": 1, "posted_at": 1}})
        from .cash_ledger import on_paycheck_voided  # noqa: PLC0415
        await on_paycheck_voided(db, pid, user.get("email"), note)
        await truth(db, pc["resident_id"])
        return n

    async def _take_down(pid: str, user: dict, note: str, verb: str) -> dict:
        if not has(user, "paycheck_take_down"):
            raise HTTPException(status_code=403, detail=f"You need the Take down & restore paychecks permission to {verb} a paycheck")
        from .waterfall import letters  # noqa: PLC0415
        if letters(note) < 5:
            raise HTTPException(status_code=422, detail=f"Say why you {verb} it (5+ letters)")
        pc = await get_or_404(db, "paychecks", pid, "Paycheck")
        if pc["status"] == "verified" and not pc.get("archived"):
            claim = await db[C["paychecks"]].update_one({"id": pid, "status": "verified"}, {
                "$set": {"status": "voided", "voided_by": actor(user), "voided_at": now(), "updated_at": now()},
                "$push": {"history": history_entry(user, "verified", "voided", f"Voided to {verb} · ledger reversed · {note}")}})
            if not claim.modified_count:
                raise HTTPException(status_code=409, detail="Paycheck changed — reload and try again")
            await _reverse(pc, user, note)
        elif pc["status"] in EDITABLE:
            await db[C["paychecks"]].update_one({"id": pid, "status": pc["status"]}, {"$set": {"status": "voided", "voided_by": actor(user), "voided_at": now()},
                                                             "$push": {"history": history_entry(user, pc["status"], "voided", f"Voided to {verb} · {note}")}})
        return pc

    @r.post("/{pid}/archive")
    async def archive_paycheck(pid: str, body: FlagIn, user=Depends(get_user)):
        note = require_note(body.notes, "archive a paycheck")
        pc = await _take_down(pid, user, note, "archive")
        await db[C["paychecks"]].update_one({"id": pid}, {"$set": {"archived": True, "archived_by": actor(user), "archived_at": now(), "archive_note": note},
                                                         "$push": {"history": history_entry(user, "voided", "voided", f"Archived · {note}")}})
        await truth(db, pc["resident_id"])
        return await get_or_404(db, "paychecks", pid, "Paycheck")

    @r.post("/{pid}/unarchive")
    async def unarchive_paycheck(pid: str, user=Depends(get_user)):
        if not has(user, "paycheck_take_down"):
            raise HTTPException(status_code=403, detail="You need the Take down & restore paychecks permission to restore a paycheck")
        if not (await get_or_404(db, "paychecks", pid, "Paycheck")).get("archived"):
            raise HTTPException(status_code=409, detail="That paycheck isn't archived")
        await db[C["paychecks"]].update_one({"id": pid}, {"$set": {"archived": False}, "$push": {"history": history_entry(user, "voided", "voided", "Restored from archive · stays voided")}})
        return await get_or_404(db, "paychecks", pid, "Paycheck")

    @r.post("/{pid}/delete")
    async def delete_paycheck(pid: str, body: FlagIn, user=Depends(get_user)):
        note = require_note(body.notes, "delete a paycheck")
        pc = await _take_down(pid, user, note, "delete")
        final = await get_or_404(db, "paychecks", pid, "Paycheck")
        await db.fin_audit_log.insert_one({"id": new_id(), "action": "paycheck_deleted", "by": actor(user), "at": now(), "note": note,
                                           "resident_id": pc["resident_id"], "paycheck_id": pid, "snapshot": final})
        await db[C["invoice_lines"]].update_many({"paycheck_id": pid}, {"$unset": {"paycheck_id": 1}})
        await db[C["paychecks"]].delete_one({"id": pid})
        await truth(db, pc["resident_id"])
        return {"ok": True, "deleted": pid}

    @r.post("/{pid}/void-posted")
    async def void_posted(pid: str, body: FlagIn, user=Depends(get_user)):
        """Void a verified paycheck: every ledger row it posted is reversed, then the paycheck is marked voided."""
        from resident_engine.access import has  # noqa: PLC0415
        if not has(user, "ledger_corrections"):
            raise HTTPException(status_code=403, detail="Only a super admin or someone with the Ledger corrections permission can void a posted paycheck")
        note = require_note(body.notes, "void a paycheck")
        pc = await get_or_404(db, "paychecks", pid, "Paycheck")
        if pc["status"] != "verified" or pc.get("archived"):
            raise HTTPException(status_code=409, detail="Only a verified paycheck can be voided this way")
        claim = await db[C["paychecks"]].update_one({"id": pid, "status": "verified"}, {
            "$set": {"status": "voided", "voided_by": actor(user), "voided_at": now(), "updated_at": now()},
            "$push": {"history": history_entry(user, "verified", "voided", f"Voided · ledger reversed · {note}")}})
        if not claim.modified_count:
            raise HTTPException(status_code=409, detail="Paycheck changed — reload and try again")
        n = await _reverse(pc, user, note)
        return {**await get_or_404(db, "paychecks", pid, "Paycheck"), "reversed_rows": n}

    return r
