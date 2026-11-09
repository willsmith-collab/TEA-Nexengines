"""
NEX Finance Engine — Banking, Reserve, Governance, Distributions, Forecast, Reports.

Public surface (all routes prefixed /api/finance, JWT-protected):

  Transactions:
    GET   /transactions               — list w/ filters
    POST  /transactions               — manual entry
    PATCH /transactions/{id}          — edit
    DELETE /transactions/{id}
    POST  /transactions/import-csv    — multipart CSV upload

  Reserve:
    GET   /reserve/summary            — total reserved, balance, movements

  Expenses (dual approval when > threshold):
    GET   /expenses
    POST  /expenses                   — auto-flags pending_dual_approval if amount > 1000
    POST  /expenses/{id}/approve      — partner-only
    POST  /expenses/{id}/reject       — partner-only
    DELETE /expenses/{id}             — own drafts only

  Partner distributions:
    GET   /distributions/summary      — YTD net + per-partner split
    POST  /distributions/paid         — record a partner distribution

  Forecast:
    GET   /forecast                   — 3-year revenue projection

  Reports (PDF):
    GET   /reports/pl.pdf             — Profit & Loss for a period
    GET   /reports/k1-summary.pdf     — CPA-ready K-1 summary per partner
    GET   /reports/tax-package.pdf    — bundled tax package (P&L + distributions, Form 1120 inputs)
"""
from __future__ import annotations

import csv
import io
import os
import re
import uuid
from decimal import ROUND_HALF_UP, Decimal
import logging
from datetime import datetime, date, timezone, timedelta
from typing import List, Optional, Any

from fastapi import APIRouter, Depends, HTTPException, Query, UploadFile, File
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field

log = logging.getLogger("finance")

# ============================================================
# CONSTANTS — tune here if governance rules change
# ============================================================
DEPLOYMENT_FEE_USD = 7500.00
RETAINER_FEE_USD = 500.00
RESERVE_RATE = 0.10          # 10% Working Capital Reserve on inbound revenue
COGS_RATE = 0.20             # 20% cost of goods sold (approximation for distribution math)
DUAL_APPROVAL_THRESHOLD = 1000.00

# Pillar Engine homework-verified payouts (mirrors hoh2life case_session_payouts)
CASE_SESSION_AMOUNT = 75.00
CASE_SESSION_RESIDENT_SHARE = 31.25
CASE_SESSION_KICKBACK = 15.00
CASE_SESSION_AGENCY_ID = "life_foundation"


async def post_case_session_payout(db, *, resident_id: str, homework_task_id: str, pillar_id: str,
                                   program_week: int, case_manager: dict) -> list:
    """Post the $75 session payout (31.25 resident / 43.75 TEA) + $15 kickback for one verified homework."""
    if await db.case_session_payouts.find_one({"sts_homework_task_id": homework_task_id, "deleted_at": None}):
        return []
    ts = datetime.now(timezone.utc)
    iso = ts.isocalendar()
    base = {
        "sts_homework_task_id": homework_task_id, "sts_pillar_id": pillar_id, "sts_program_week": program_week,
        "session_id": None, "resident_id": resident_id, "session_date": ts.isoformat(),
        "week_key": f"{iso[0]}-W{iso[1]:02d}", "case_manager_id": case_manager.get("id"),
        "case_manager_name": case_manager.get("name"), "case_manager_role": case_manager.get("role"),
        "agency_id": CASE_SESSION_AGENCY_ID, "agency_fallback_applied": False, "status": "pending",
        "created_at": ts.isoformat(), "updated_at": ts.isoformat(), "deleted_at": None, "is_backfill": False,
    }
    docs = [
        {**base, "id": str(uuid.uuid4()), "source": "homework_verified", "amount": CASE_SESSION_AMOUNT,
         "amount_resident": CASE_SESSION_RESIDENT_SHARE,
         "amount_tea": round(CASE_SESSION_AMOUNT - CASE_SESSION_RESIDENT_SHARE, 2)},
        {**base, "id": str(uuid.uuid4()), "source": "homework_verified_kickback", "amount": CASE_SESSION_KICKBACK},
    ]
    await db.case_session_payouts.insert_many([dict(d) for d in docs])
    return docs

INCOME_CATEGORIES = {
    "deployment_fee":    "Deployment Fee",
    "retainer":          "Infrastructure Retainer",
    "consultation":      "Consultation Fee",
    "other_income":      "Other Income",
}
EXPENSE_CATEGORIES = {
    "operating": "Operating",
    "cogs":      "COGS",
    "reserve":   "Reserve",
}
# Legacy category values that were used before the Global Category
# Mapping consolidation (Sept 2026). Any expense row still tagged with
# one of these on backend boot is remapped to the closest new bucket.
LEGACY_EXPENSE_CATEGORY_MAP = {
    "software":      "operating",
    "contractor":    "operating",
    "advertising":   "operating",
    "office":        "operating",
    "travel":        "operating",
    "other_expense": "operating",
}
ALL_CATEGORIES = {**INCOME_CATEGORIES, **EXPENSE_CATEGORIES}


# ============================================================
# AUTO-CATEGORIZATION RULES
# ============================================================
def auto_categorize(*, amount: float, direction: str, name: str = "") -> str:
    """Deterministic classifier for imported/manual transactions."""
    n = (name or "").lower()
    if direction == "in":
        # Deployment fee is the exact $7,500 signature
        if abs(amount - DEPLOYMENT_FEE_USD) < 0.01 or "deployment" in n:
            return "deployment_fee"
        if abs(amount - RETAINER_FEE_USD) < 0.01 or "retainer" in n:
            return "retainer"
        if "consult" in n:
            return "consultation"
        return "other_income"
    # outbound
    if any(k in n for k in ["aws", "vercel", "stripe", "saas", "software", "subscription"]):
        return "software"
    if any(k in n for k in ["contractor", "freelance", "1099"]):
        return "contractor"
    if any(k in n for k in ["ads", "google", "meta", "linkedin"]):
        return "advertising"
    if any(k in n for k in ["travel", "flight", "hotel", "uber", "lyft"]):
        return "travel"
    return "other_expense"




# ============================================================
# MODELS
# ============================================================
class TransactionCreate(BaseModel):
    amount: float = Field(gt=0)
    direction: str  # "in" | "out"
    date: str       # YYYY-MM-DD
    name: str
    category: Optional[str] = None
    account: Optional[str] = "Manual"
    notes: Optional[str] = None


class TransactionUpdate(BaseModel):
    category: Optional[str] = None
    direction: Optional[str] = None
    name: Optional[str] = None
    notes: Optional[str] = None
    amount: Optional[float] = Field(default=None, gt=0)
    date: Optional[str] = None
    account: Optional[str] = None
    source: Optional[str] = None


class CategoryIn(BaseModel):
    label: str = Field(min_length=2, max_length=60)
    direction: str


TX_CATEGORIES = "fin_tx_categories"
TX_SOURCES = {"manual": "Manual entry", "deposit": "Bank deposit", "check": "Check", "cash": "Cash", "bill_pay": "Bill payment",
              "csv_import": "CSV import", "employer_payment": "Employer payment", "transfer": "Transfer"}


class AllocationConfigIn(BaseModel):
    """Smart Allocation Engine — target buckets for revenue split.
    Percentages must sum to 100 (validated server-side). Dollars are
    free-form and can total more/less than revenue (the UI shows delta)."""
    mode: str = Field("percent", pattern="^(percent|dollars)$")
    operating_pct: float = Field(70, ge=0, le=100)
    growth_pct: float = Field(20, ge=0, le=100)
    reserve_pct: float = Field(10, ge=0, le=100)
    operating_dollars: float = Field(0, ge=0)
    growth_dollars: float = Field(0, ge=0)
    reserve_dollars: float = Field(0, ge=0)


class DistributionUpdate(BaseModel):
    amount: Optional[float] = Field(default=None, gt=0)
    paid_at: Optional[str] = None
    memo: Optional[str] = None


class ExpenseCreate(BaseModel):
    amount: float = Field(gt=0)
    vendor: str
    description: Optional[str] = ""
    category: Optional[str] = "operating"
    incurred_at: Optional[str] = None


class ExpenseUpdate(BaseModel):
    amount: Optional[float] = Field(default=None, gt=0)
    vendor: Optional[str] = None
    description: Optional[str] = None
    category: Optional[str] = None
    incurred_at: Optional[str] = None


class DistributionPaidIn(BaseModel):
    partner_email: str
    amount: float = Field(gt=0)
    paid_at: Optional[str] = None
    note: Optional[str] = ""
    kind: Optional[str] = None  # equity | draw | operational (PMC distributions from Nov 2026)


class PublicTokenIn(BaseModel):
    public_token: str


class BankAccountCreate(BaseModel):
    nickname: str
    institution: Optional[str] = ""
    last4: Optional[str] = ""
    opening_balance: float = 0.0
    is_primary: bool = False


class BankAccountUpdate(BaseModel):
    nickname: Optional[str] = None
    institution: Optional[str] = None
    last4: Optional[str] = None
    balance: Optional[float] = None
    is_primary: Optional[bool] = None


class DepositIn(BaseModel):
    amount: float = Field(gt=0)
    date: Optional[str] = None
    memo: Optional[str] = ""


class BillCreate(BaseModel):
    vendor_name: str
    amount: float = Field(gt=0)
    due_date: str                 # YYYY-MM-DD
    memo: Optional[str] = ""
    document_id: Optional[str] = None
    contact_id: Optional[str] = None


class BillUpdate(BaseModel):
    vendor_name: Optional[str] = None
    amount: Optional[float] = None
    due_date: Optional[str] = None
    memo: Optional[str] = None


class BillPayIn(BaseModel):
    bank_account_id: str
    paid_at: Optional[str] = None  # YYYY-MM-DD, defaults to today
    reference: Optional[str] = ""  # confirmation # from your bank


BILL_PAY_APPROVAL_THRESHOLD_USD = 1000.0


# ============================================================
# HELPERS
# ============================================================
def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _past_date(d: Optional[str]) -> Optional[str]:
    """A manually entered transaction date: YYYY-MM-DD, today or earlier (Eastern time)."""
    if not d:
        return d
    from zoneinfo import ZoneInfo  # noqa: PLC0415
    try:
        day = datetime.strptime(d[:10], "%Y-%m-%d").date()
    except ValueError:
        raise HTTPException(status_code=422, detail="Date must be YYYY-MM-DD") from None
    if day > datetime.now(ZoneInfo("America/New_York")).date():
        raise HTTPException(status_code=422, detail="The date can't be in the future")
    return day.isoformat()


def _row_out(doc: dict) -> dict:
    """Strip _id from any Mongo doc for API safety."""
    return {k: v for k, v in doc.items() if k != "_id"}


# ============================================================
# ROUTER FACTORY
# ============================================================
RESERVE_PAYEE = "retained-operating-reserve"


def build_finance_router(*, db, get_current_user, require_partner, send_email_safe,
                        admin_alert_emails, send_admin_sms_alert):
    """All finance routes wired against the injected NEX auth + comms helpers.

    Injecting deps this way keeps this module self-contained without importing
    server.py (avoids circular import)."""

    router = APIRouter(prefix="/finance", tags=["finance"])

    @router.get("/case-session-payouts")
    async def list_case_session_payouts(resident_id: Optional[str] = None, limit: int = Query(200, le=1000),
                                        _=Depends(get_current_user)):
        flt = {"deleted_at": None, **({"resident_id": resident_id} if resident_id else {})}
        rows = await db.case_session_payouts.find(flt, {"_id": 0}).sort("created_at", -1).to_list(limit)
        return {"payouts": rows, "total": round(sum(r.get("amount") or 0 for r in rows), 2)}

    # ─────────────────────────────────────────────────────────
    # TRANSACTIONS
    # ─────────────────────────────────────────────────────────
    @router.get("/transactions")
    async def list_transactions(
        limit: int = Query(200, ge=1, le=1000),
        direction: Optional[str] = None,
        category: Optional[str] = None,
        search: Optional[str] = None,
        include_archived: bool = False,
        _=Depends(get_current_user),
    ):
        q: dict = {"removed": {"$ne": True}}
        if not include_archived:
            q["archived"] = {"$ne": True}
        if direction: q["direction"] = direction
        if category: q["category"] = category
        if search:
            import re as _re
            rx = _re.escape(search.strip())
            q["$or"] = [
                {"name": {"$regex": rx, "$options": "i"}},
                {"notes": {"$regex": rx, "$options": "i"}},
            ]
        docs = await db.fin_bank_transactions.find(q, {"_id": 0}).sort("date", -1).to_list(length=limit)
        cats, groups = await _categories()
        return {"count": len(docs), "items": docs, "categories": cats, "category_groups": groups,
                "sources": TX_SOURCES,
                "accounts": [{"id": a["id"], "label": f"{a.get('nickname') or a['id']}" + (f" ...{a['last4']}" if str(a.get("last4") or "").isdigit() else "")}
                             async for a in db.bank_accounts.find({"archived": {"$ne": True}}, {"_id": 0, "id": 1, "nickname": 1, "last4": 1})]}

    async def _categories():
        custom = await db[TX_CATEGORIES].find({}, {"_id": 0}).sort("label", 1).to_list(500)
        groups = {"in": {**INCOME_CATEGORIES, **{c["key"]: c["label"] for c in custom if c["direction"] == "in"}},
                  "out": {**EXPENSE_CATEGORIES, **{c["key"]: c["label"] for c in custom if c["direction"] == "out"}}}
        return {**groups["in"], **groups["out"]}, groups

    @router.post("/transaction-categories", status_code=201)
    async def add_category(body: CategoryIn, current=Depends(get_current_user)):
        if current.get("role") != "super_admin":
            raise HTTPException(status_code=403, detail="Only super admins can add categories")
        if body.direction not in ("in", "out"):
            raise HTTPException(status_code=400, detail="direction must be 'in' or 'out'")
        label = " ".join(body.label.split())
        key = re.sub(r"[^a-z0-9]+", "_", label.lower()).strip("_")[:40]
        cats, _ = await _categories()
        if not key or key in cats or label.lower() in {v.lower() for v in cats.values()}:
            raise HTTPException(status_code=409, detail="That category already exists")
        doc = {"key": key, "label": label, "direction": body.direction, "created_at": _now_iso(), "created_by": current.get("email")}
        await db[TX_CATEGORIES].insert_one(dict(doc))
        await db.sys_console_audit.insert_one({"id": str(uuid.uuid4()), "at": doc["created_at"], "actor": {"id": current.get("id"), "email": current.get("email"), "name": current.get("name")},
                                               "target_kind": "transaction_category", "target_id": key, "target_label": label, "action": "create",
                                               "changes": {"category": {"from": None, "to": f"{label} ({'Income' if body.direction == 'in' else 'Expense'})"}}})
        return doc

    @router.post("/transactions")
    async def create_manual_transaction(payload: TransactionCreate, current=Depends(get_current_user)):
        if payload.direction not in ("in", "out"):
            raise HTTPException(status_code=400, detail="direction must be 'in' or 'out'")
        category = payload.category or auto_categorize(
            amount=payload.amount, direction=payload.direction, name=payload.name,
        )
        doc = await _upsert_transaction(db, {
            "external_id": f"manual_{uuid.uuid4()}",
            "source": "manual",
            "amount": float(payload.amount),
            "direction": payload.direction,
            "date": _past_date(payload.date),
            "name": payload.name,
            "category": category,
            "account": payload.account or "Manual",
            "notes": payload.notes or "",
            "removed": False,
            "created_by": current["email"],
        })
        if payload.account and await db.bank_accounts.find_one({"id": payload.account, "archived": {"$ne": True}}, {"_id": 1}):
            await _ledger_sync(doc, current["email"])  # posts it into that account's cash ledger (e.g. the Petty Cash drawer)
            doc = await db.fin_bank_transactions.find_one({"id": doc["id"]}, {"_id": 0})
        return {"success": True, "transaction": doc}

    @router.patch("/transactions/{tx_id}")
    async def update_transaction(tx_id: str, payload: TransactionUpdate, current=Depends(get_current_user)):
        """Super admins only. Every change is logged in the audit log (field, before, after, who, when)."""
        if current.get("role") != "super_admin":
            raise HTTPException(status_code=403, detail="Only super admins can edit transactions")
        patch = {k: (v.strip() if isinstance(v, str) else v) for k, v in payload.model_dump().items() if v is not None}
        if not patch:
            raise HTTPException(status_code=400, detail="No fields to update")
        old = await db.fin_bank_transactions.find_one({"id": tx_id, "removed": {"$ne": True}}, {"_id": 0})
        if not old:
            raise HTTPException(status_code=404, detail="Transaction not found")
        if "name" in patch and not patch["name"]:
            raise HTTPException(status_code=422, detail="Description can't be empty")
        if "source" in patch and not patch["source"]:
            raise HTTPException(status_code=422, detail="Source can't be empty")
        if "date" in patch:
            patch["date"] = _past_date(patch["date"])
        if patch.get("direction") and patch["direction"] not in ("in", "out"):
            raise HTTPException(status_code=400, detail="direction must be 'in' or 'out'")
        cats, groups = await _categories()
        if "category" in patch or "direction" in patch:
            if patch.get("category", old.get("category")) not in groups[patch.get("direction") or old.get("direction")]:
                raise HTTPException(status_code=422, detail="Pick a category that matches income or expense")
        if "amount" in patch:
            patch["amount"] = round(float(patch["amount"]), 2)
        accts = {a["id"]: f"{a.get('nickname') or a['id']}" + (f" ...{a['last4']}" if str(a.get("last4") or "").isdigit() else "")
                 async for a in db.bank_accounts.find({"archived": {"$ne": True}}, {"_id": 0, "id": 1, "nickname": 1, "last4": 1})}
        if "account" in patch and patch["account"] not in accts and patch["account"] != old.get("account"):
            raise HTTPException(status_code=422, detail="Pick one of the platform's bank accounts")
        if "source" in patch and patch["source"] not in TX_SOURCES and patch["source"] != old.get("source"):
            raise HTTPException(status_code=422, detail="Pick a source from the list")
        changes = {k: {"from": old.get(k), "to": v} for k, v in patch.items() if old.get(k) != v}
        if not changes:
            return old
        if "account" in changes:
            changes["account"] = {"from": accts.get(old.get("account"), old.get("account")), "to": accts.get(patch["account"], patch["account"])}
        if "category" in changes:  # readable labels in the audit log
            changes["category"] = {"from": cats.get(old.get("category"), old.get("category")), "to": cats.get(patch["category"], patch["category"])}
        ts = _now_iso()
        await db.fin_bank_transactions.update_one({"id": tx_id}, {"$set": {**patch, "updated_at": ts, "updated_by": current["email"]}})
        new = {**old, **patch}
        if {"account", "amount", "direction", "date"} & set(changes) and (new.get("account") in accts or old.get("ledger_ref")):
            await _ledger_sync(new, current["email"])
        if new.get("direction") == "in" and ("amount" in changes or "direction" in changes):  # keep the 10% reserve hold in step
            hold = float((Decimal(str(new["amount"])) * Decimal(str(RESERVE_RATE))).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP))
            r = await db.fin_reserve_movements.update_many({"source_tx_id": tx_id, "type": "hold"},
                                                           {"$set": {"amount": hold, "source_amount": new["amount"], "voided": False, "updated_at": ts}, "$unset": {"voided_at": ""}})
            if not r.matched_count:
                await _upsert_transaction(db, {k: v for k, v in new.items() if k != "_id"})
        elif new.get("direction") == "out" and "direction" in changes:
            await db.fin_reserve_movements.update_many({"source_tx_id": tx_id, "type": "hold"}, {"$set": {"voided": True, "voided_at": ts}})
        await db.sys_console_audit.insert_one({"id": str(uuid.uuid4()), "at": ts, "actor": {"id": current.get("id"), "email": current.get("email"), "name": current.get("name")},
                                               "target_kind": "transaction", "target_id": tx_id, "target_label": f"{old.get('date')} · {old.get('name')}",
                                               "action": "update", "changes": changes})
        return await db.fin_bank_transactions.find_one({"id": tx_id}, {"_id": 0})

    async def _ledger_sync(tx: dict, by: str) -> None:
        """Keep the picked bank account's cash ledger in step: reverse the old posting, post the current amount / date / account."""
        from finance_engine.cash_ledger import post as cash_post, reverse  # noqa: PLC0415
        if tx.get("ledger_ref"):
            await reverse(db, "manual_tx", tx["ledger_ref"], by, "transaction edited")
        upd = {"ledger_ref": None}
        if tx.get("account") and not tx.get("removed") and await db.bank_accounts.find_one({"id": tx["account"]}, {"_id": 1}):
            ver = (tx.get("ledger_ver") or 0) + 1
            ref = f"{tx['id']}#{ver}"
            await cash_post(db, tx["account"], tx["amount"] * (1 if tx.get("direction") == "in" else -1), "manual_tx", ref,
                            f"{tx.get('name') or 'Transaction'} · from Transactions", by, tx.get("date"), auto=False, extra={"transaction_id": tx["id"]})
            upd = {"ledger_ref": ref, "ledger_ver": ver}
        await db.fin_bank_transactions.update_one({"id": tx["id"]}, {"$set": upd})

    @router.delete("/transactions/{tx_id}")
    async def delete_transaction(tx_id: str, current=Depends(get_current_user)):
        if current.get("role") != "super_admin":
            raise HTTPException(status_code=403, detail="Only super admins can void transactions")
        old = await db.fin_bank_transactions.find_one({"id": tx_id, "removed": {"$ne": True}}, {"_id": 0})
        if not old:
            raise HTTPException(status_code=404, detail="Transaction not found")
        ts = _now_iso()
        await db.fin_bank_transactions.update_one({"id": tx_id}, {"$set": {"removed": True, "updated_at": ts, "updated_by": current["email"]}})
        if old.get("ledger_ref"):
            await _ledger_sync({**old, "removed": True}, current["email"])
        await db.sys_console_audit.insert_one({"id": str(uuid.uuid4()), "at": ts, "actor": {"id": current.get("id"), "email": current.get("email"), "name": current.get("name")},
                                               "target_kind": "transaction", "target_id": tx_id, "target_label": f"{old.get('date')} · {old.get('name')}",
                                               "action": "void", "changes": {"status": {"from": "active", "to": "voided"}, "amount": {"from": old.get("amount"), "to": None}}})
        # Also void any reserve movement tied to it (audit-preserving, not hard delete)
        await db.fin_reserve_movements.update_many(
            {"source_tx_id": tx_id}, {"$set": {"voided": True, "voided_at": _now_iso()}},
        )
        return {"success": True}

    @router.post("/transactions/{tx_id}/archive")
    async def archive_transaction(tx_id: str, current=Depends(require_partner)):
        r = await db.fin_bank_transactions.update_one(
            {"id": tx_id},
            {"$set": {"archived": True, "archived_at": _now_iso(), "archived_by": current["email"]}},
        )
        if not r.matched_count:
            raise HTTPException(status_code=404, detail="Transaction not found")
        return {"success": True}

    @router.post("/transactions/{tx_id}/unarchive")
    async def unarchive_transaction(tx_id: str, _=Depends(require_partner)):
        r = await db.fin_bank_transactions.update_one(
            {"id": tx_id},
            {"$set": {"archived": False}, "$unset": {"archived_at": "", "archived_by": ""}},
        )
        if not r.matched_count:
            raise HTTPException(status_code=404, detail="Transaction not found")
        return {"success": True}

    @router.post("/transactions/import-csv")
    async def import_csv(file: UploadFile = File(...), current=Depends(get_current_user)):
        """Accepts a CSV with headers: date, name, amount, direction (in/out).
        Category is auto-inferred; users can edit afterward."""
        if not file.filename.lower().endswith(".csv"):
            raise HTTPException(status_code=400, detail="Please upload a .csv file")
        content = (await file.read()).decode("utf-8-sig", errors="replace")
        reader = csv.DictReader(io.StringIO(content))
        imported = 0
        errors: List[str] = []
        for i, row in enumerate(reader, start=2):
            try:
                d = (row.get("date") or "").strip()
                name = (row.get("name") or row.get("description") or "").strip()
                amount = float(str(row.get("amount") or "0").replace(",", "").replace("$", ""))
                direction = (row.get("direction") or "").strip().lower()
                if direction not in ("in", "out"):
                    # infer from sign
                    direction = "out" if amount < 0 else "in"
                    amount = abs(amount)
                if not (d and name):
                    errors.append(f"row {i}: missing date or name")
                    continue
                cat = auto_categorize(amount=amount, direction=direction, name=name)
                await _upsert_transaction(db, {
                    "external_id": f"csv_{uuid.uuid4()}",
                    "source": "csv",
                    "amount": float(amount),
                    "direction": direction,
                    "date": d,
                    "name": name,
                    "category": cat,
                    "account": "CSV Import",
                    "removed": False,
                    "created_by": current["email"],
                })
                imported += 1
            except Exception as e:  # noqa: BLE001
                errors.append(f"row {i}: {e}")
        return {"imported": imported, "errors": errors[:20]}

    # ─────────────────────────────────────────────────────────
    # RESERVE
    # ─────────────────────────────────────────────────────────
    @router.get("/reserve/summary")
    async def reserve_summary(_=Depends(get_current_user)):
        pipeline = [
            {"$match": {"voided": {"$ne": True}}},
            {"$group": {
                "_id": "$type",
                "total": {"$sum": "$amount"},
                "count": {"$sum": 1},
            }},
        ]
        totals = {"hold": {"total": 0, "count": 0}, "release": {"total": 0, "count": 0}}
        async for row in db.fin_reserve_movements.aggregate(pipeline):
            if row["_id"] in totals:
                totals[row["_id"]] = {"total": row.get("total", 0), "count": row.get("count", 0)}
        held = totals["hold"]["total"]; released = totals["release"]["total"]
        balance = held - released
        recent = await db.fin_reserve_movements.find(
            {"voided": {"$ne": True}}, {"_id": 0}
        ).sort("at", -1).to_list(length=20)
        return {
            "reserve_rate": RESERVE_RATE,
            "total_held": held,
            "total_released": released,
            "balance": balance,
            "recent_movements": recent,
        }

    # ─────────────────────────────────────────────────────────
    # EXPENSES + DUAL APPROVAL
    # ─────────────────────────────────────────────────────────
    @router.get("/expenses")
    async def list_expenses(
        status: Optional[str] = None,
        include_archived: bool = False,
        _=Depends(get_current_user),
    ):
        q: dict = {}
        if status:
            q["status"] = status
        if not include_archived:
            q["archived"] = {"$ne": True}
        docs = await db.fin_expenses.find(q, {"_id": 0}).sort("created_at", -1).to_list(length=300)
        pending_count = await db.fin_expenses.count_documents(
            {"status": "pending_dual_approval", "archived": {"$ne": True}}
        )
        return {
            "count": len(docs),
            "items": docs,
            "pending_dual_approval": pending_count,
            "threshold_usd": DUAL_APPROVAL_THRESHOLD,
        }

    @router.post("/expenses")
    async def create_expense(payload: ExpenseCreate, current=Depends(get_current_user)):
        needs_dual = payload.amount > DUAL_APPROVAL_THRESHOLD
        status = "pending_dual_approval" if needs_dual else "approved"
        doc = {
            "id": str(uuid.uuid4()),
            "amount": float(payload.amount),
            "vendor": payload.vendor.strip(),
            "description": (payload.description or "").strip(),
            "category": payload.category or "other_expense",
            "incurred_at": payload.incurred_at or datetime.now(timezone.utc).strftime("%Y-%m-%d"),
            "status": status,
            "approvals": [],  # list of {partner_email, approved_at}
            "submitted_by": current["email"],
            "created_at": _now_iso(),
        }
        await db.fin_expenses.insert_one({**doc})

        # Alert both partners when dual approval kicks in
        if needs_dual:
            subject = f"[TEA] Expense pending dual approval — {payload.vendor} · ${payload.amount:,.2f}"
            html = _build_expense_alert_html(doc)
            await send_email_safe(admin_alert_emails, subject, html)
            await send_admin_sms_alert(
                f"TEA Governance: ${payload.amount:,.2f} expense for {payload.vendor} pending dual approval — sign off at theexchangealliance.org/admin/finance/expenses",
                category="expense_approval",
            )
        return {"success": True, "expense": doc}

    @router.post("/expenses/{expense_id}/approve")
    async def approve_expense(expense_id: str, current=Depends(require_partner)):
        exp = await db.fin_expenses.find_one({"id": expense_id})
        if not exp:
            raise HTTPException(status_code=404, detail="Expense not found")
        if exp["status"] not in ("pending_dual_approval",):
            raise HTTPException(status_code=400, detail=f"Expense is {exp['status']}, cannot approve")
        approvals = exp.get("approvals", [])
        emails = {a["partner_email"] for a in approvals}
        if current["email"] in emails:
            raise HTTPException(status_code=400, detail="You already approved this expense")
        approvals.append({"partner_email": current["email"], "approved_at": _now_iso()})

        # Need TWO distinct partner sign-offs to finalize
        finalized = len({a["partner_email"] for a in approvals}) >= 2
        new_status = "approved" if finalized else "pending_dual_approval"
        await db.fin_expenses.update_one(
            {"id": expense_id},
            {"$set": {"approvals": approvals, "status": new_status, "updated_at": _now_iso()}},
        )
        return {"success": True, "status": new_status, "approvals": approvals}

    @router.post("/expenses/{expense_id}/reject")
    async def reject_expense(expense_id: str, current=Depends(require_partner)):
        exp = await db.fin_expenses.find_one({"id": expense_id})
        if not exp:
            raise HTTPException(status_code=404, detail="Expense not found")
        # Only pending expenses can be rejected — never approved (dual-signed) or already rejected ones.
        # This preserves the audit trail: once both partners sign, the expense is locked.
        if exp["status"] != "pending_dual_approval":
            raise HTTPException(
                status_code=400,
                detail=f"Cannot reject a {exp['status']} expense. Only pending items can be rejected.",
            )
        await db.fin_expenses.update_one(
            {"id": expense_id},
            {"$set": {
                "status": "rejected",
                "rejected_by": current["email"],
                "rejected_at": _now_iso(),
            }},
        )
        return {"success": True}

    @router.delete("/expenses/{expense_id}")
    async def delete_expense(expense_id: str, current=Depends(get_current_user)):
        exp = await db.fin_expenses.find_one({"id": expense_id})
        if not exp:
            raise HTTPException(status_code=404, detail="Expense not found")
        # Partners can delete any expense at any status (they own the audit trail).
        # Non-partners can only delete their own submissions and only while draft.
        if not (current.get("role") == "partner"):
            if exp.get("submitted_by") != current["email"]:
                raise HTTPException(status_code=403, detail="You can only delete your own submissions")
            if exp["status"] == "approved":
                raise HTTPException(status_code=400, detail="Approved expenses are locked for audit")
            if exp.get("approvals"):
                raise HTTPException(
                    status_code=400,
                    detail="Cannot delete an expense that already carries a partner approval — reject it instead.",
                )
        await db.fin_expenses.delete_one({"id": expense_id})
        return {"success": True}

    @router.patch("/expenses/{expense_id}")
    async def update_expense(expense_id: str, payload: ExpenseUpdate, current=Depends(require_partner)):
        """Partner-only edit of any expense field. Amount, vendor, description,
        category, incurred_at. Partners own the audit trail — this is how
        Will and Rob correct typos, re-categorize, or re-date bookings."""
        exp = await db.fin_expenses.find_one({"id": expense_id})
        if not exp:
            raise HTTPException(status_code=404, detail="Expense not found")
        updates = {k: v for k, v in payload.model_dump(exclude_none=True).items()}
        if not updates:
            return {"success": True}
        updates["updated_at"] = _now_iso()
        updates["updated_by"] = current["email"]
        await db.fin_expenses.update_one({"id": expense_id}, {"$set": updates})
        return {"success": True}

    @router.post("/expenses/{expense_id}/archive")
    async def archive_expense(expense_id: str, current=Depends(require_partner)):
        """Partner-only archive. Row is hidden from the default list but
        remains queryable via ?include_archived=true for reports/audit."""
        r = await db.fin_expenses.update_one(
            {"id": expense_id},
            {"$set": {"archived": True, "archived_at": _now_iso(), "archived_by": current["email"]}},
        )
        if not r.matched_count:
            raise HTTPException(status_code=404, detail="Expense not found")
        return {"success": True}

    @router.post("/expenses/{expense_id}/unarchive")
    async def unarchive_expense(expense_id: str, current=Depends(require_partner)):
        r = await db.fin_expenses.update_one(
            {"id": expense_id},
            {"$set": {"archived": False}, "$unset": {"archived_at": "", "archived_by": ""}},
        )
        if not r.matched_count:
            raise HTTPException(status_code=404, detail="Expense not found")
        return {"success": True}

    # ─────────────────────────────────────────────────────────
    # DISTRIBUTIONS
    # ─────────────────────────────────────────────────────────
    @router.get("/distributions/summary")
    async def distributions_summary(year: Optional[int] = None, current=Depends(get_current_user)):
        year = year or datetime.now(timezone.utc).year
        start = f"{year}-01-01"
        end = f"{year}-12-31"

        # From the bank ledger (TEA-First Reliance ...1403, same rows as Bills & Banking), year to date.
        # Transfers between TEA's own accounts, the opening balance and PMC payouts are not revenue or cost.
        from finance_engine.cash_ledger import OPERATING, PETTY, REG  # noqa: PLC0415
        skip = {"opening_deposit", "opening_balance", "petty_replenish", "imprest_open", "pmc_payout"}
        cogs_kinds = {"payroll_float", "landlord_escrow", "cash_back"}  # resident pay advanced, rent passed to the landlord, resident cash back
        revenue = cogs = op_expenses = 0.0
        async for x in db[REG].find({"account_id": {"$in": [OPERATING, PETTY]}, "archived": {"$ne": True}, "date": {"$gte": start, "$lte": end}},
                                    {"_id": 0, "account_id": 1, "kind": 1, "amount": 1}):
            kind = (x.get("kind") or "").removesuffix("_reversal")
            amt = float(x.get("amount") or 0)
            if kind in skip or (x["account_id"] == PETTY and kind not in cogs_kinds):
                continue
            if kind in cogs_kinds:
                cogs -= amt
            elif kind in ("check_deposit", "employer_payment", "manual_deposit") or (amt > 0 and kind != "bill_payment"):
                revenue += amt
            else:
                op_expenses -= amt
        revenue, cogs, op_expenses = round(revenue, 2), round(cogs, 2), round(op_expenses, 2)
        reserve = round(revenue * RESERVE_RATE, 2)  # 10% Working Capital Reserve on revenue
        other_expenses = 0.0
        # Real balance — NO floor at $0. Partners see actual position.
        net_distributable = round(revenue - (cogs + reserve + op_expenses), 2)

        # Partners known to the system — dedupe by name so accounts with
        # multiple emails (e.g. workspace + personal) count once.
        raw_partners = await db.users.find({"role": "partner"}, {"_id": 0, "email": 1, "name": 1}).to_list(length=10)
        if year >= 2026:
            raw_partners += [{"email": p["email"], "name": f"{p['first_name']} {p['last_name']}"}
                             async for p in db.par_partners.find({"type": "pmc_lead", "status": "active"}, {"_id": 0, "email": 1, "first_name": 1, "last_name": 1}).sort("pmc_order", 1)]
        partners_by_name: dict = {}
        for p in raw_partners:
            key = (p.get("name") or p["email"]).strip().lower()
            if key not in partners_by_name:
                partners_by_name[key] = {"emails": [p["email"]], "name": p.get("name") or p["email"]}
            else:
                partners_by_name[key]["emails"].append(p["email"])
        partners = list(partners_by_name.values())
        per_partner_share = net_distributable / max(1, len(partners))

        # Sum distributions already paid this year (across ALL emails for a partner)
        paid_by_email: dict = {}
        paid_agg = db.fin_distributions.aggregate([
            {"$match": {"paid_at": {"$gte": start, "$lte": end}}},
            {"$group": {"_id": "$partner_email", "paid": {"$sum": "$amount"}}},
        ])
        async for r in paid_agg:
            paid_by_email[r["_id"]] = float(r.get("paid", 0))

        def _paid_for(emails):
            return sum(paid_by_email.get(e.lower(), 0.0) for e in emails)

        return {
            "year": year,
            "revenue": revenue,
            "cogs": cogs,
            "reserve": reserve,
            "op_expenses": op_expenses,
            "other_expenses": other_expenses,
            "expenses": cogs + reserve + op_expenses + other_expenses,  # legacy total for consumers
            "net_distributable": net_distributable,
            "per_partner_share": per_partner_share,
            "payees": await _payees(),  # who a distribution can be recorded to: the 3 PMC partners + the Retained Operating Reserve
            "partners": [
                {
                    "email": p["emails"][0],
                    "emails": p["emails"],
                    "name": p["name"],
                    "share": per_partner_share,
                    "paid": _paid_for(p["emails"]),
                    "remaining": per_partner_share - _paid_for(p["emails"]),
                } for p in partners
            ],
        }

    async def _payees() -> list:
        from closeout import RESERVE_LABEL  # noqa: PLC0415
        out = [{"email": p["email"].lower(), "name": f"{p.get('first_name', '')} {p.get('last_name', '')}".strip()}
               async for p in db.par_partners.find({"type": "pmc_lead", "status": "active"}, {"_id": 0, "email": 1, "first_name": 1, "last_name": 1}).sort("pmc_order", 1)]
        return out + [{"email": RESERVE_PAYEE, "name": RESERVE_LABEL}]

    @router.post("/distributions/paid")
    async def record_distribution(payload: DistributionPaidIn, current=Depends(require_partner)):
        partner_email = payload.partner_email.lower().strip()
        # Only the PMC partners and the Retained Operating Reserve can receive a recorded distribution.
        target = partner_email in {p["email"] for p in await _payees()}
        if payload.kind and payload.kind not in ("equity", "draw", "operational"):
            raise HTTPException(status_code=422, detail="kind must be equity, draw or operational")
        if not target:
            raise HTTPException(
                status_code=400,
                detail="Distributions can only be recorded to a PMC partner or the Retained Operating Reserve",
            )
        doc = {
            "id": str(uuid.uuid4()),
            "partner_email": partner_email,
            "amount": float(payload.amount),
            "paid_at": payload.paid_at or datetime.now(timezone.utc).strftime("%Y-%m-%d"),
            "note": payload.note or "",
            "kind": payload.kind,
            "recorded_by": current["email"],
            "created_at": _now_iso(),
        }
        await db.fin_distributions.insert_one({**doc})
        return {"success": True, "distribution": doc}

    @router.get("/distributions")
    async def list_distributions(
        year: Optional[int] = None,
        include_archived: bool = False,
        _=Depends(get_current_user),
    ):
        q: dict = {}
        if year:
            q["paid_at"] = {"$regex": f"^{year}-"}
        if not include_archived:
            q["archived"] = {"$ne": True}
        docs = await db.fin_distributions.find(q, {"_id": 0}).sort("paid_at", -1).to_list(length=500)
        return {"items": docs}

    @router.patch("/distributions/{dist_id}")
    async def update_distribution(dist_id: str, payload: DistributionUpdate, current=Depends(require_partner)):
        updates = {k: v for k, v in payload.model_dump(exclude_none=True).items()}
        if not updates:
            return {"success": True}
        updates["updated_at"] = _now_iso()
        updates["updated_by"] = current["email"]
        r = await db.fin_distributions.update_one({"id": dist_id}, {"$set": updates})
        if not r.matched_count:
            raise HTTPException(status_code=404, detail="Distribution not found")
        return {"success": True}

    @router.delete("/distributions/{dist_id}")
    async def delete_distribution(dist_id: str, _=Depends(require_partner)):
        r = await db.fin_distributions.delete_one({"id": dist_id})
        if not r.deleted_count:
            raise HTTPException(status_code=404, detail="Distribution not found")
        return {"success": True}

    @router.post("/distributions/{dist_id}/archive")
    async def archive_distribution(dist_id: str, current=Depends(require_partner)):
        r = await db.fin_distributions.update_one(
            {"id": dist_id},
            {"$set": {"archived": True, "archived_at": _now_iso(), "archived_by": current["email"]}},
        )
        if not r.matched_count:
            raise HTTPException(status_code=404, detail="Distribution not found")
        return {"success": True}

    @router.post("/distributions/{dist_id}/unarchive")
    async def unarchive_distribution(dist_id: str, _=Depends(require_partner)):
        r = await db.fin_distributions.update_one(
            {"id": dist_id},
            {"$set": {"archived": False}, "$unset": {"archived_at": "", "archived_by": ""}},
        )
        if not r.matched_count:
            raise HTTPException(status_code=404, detail="Distribution not found")
        return {"success": True}

    # ─────────────────────────────────────────────────────────
    # SMART ALLOCATION ENGINE
    # A planning layer on top of Distributions — target percentages
    # (or dollar amounts) for how revenue should split into
    # Operating / Growth / Reserve. Stored as a single config row
    # so refresh + browser reload survive. Read-only for staff,
    # writable by partners only.
    # ─────────────────────────────────────────────────────────
    @router.get("/allocation-config")
    async def get_allocation_config(_=Depends(get_current_user)):
        doc = await db.allocation_config.find_one({"_singleton": True}, {"_id": 0})
        if not doc:
            doc = {
                "mode": "percent",
                "operating_pct": 70.0,
                "growth_pct": 20.0,
                "reserve_pct": 10.0,
                "operating_dollars": 0.0,
                "growth_dollars": 0.0,
                "reserve_dollars": 0.0,
            }
        return doc

    @router.patch("/allocation-config")
    async def update_allocation_config(payload: AllocationConfigIn, current=Depends(require_partner)):
        # Server-side guardrail: sum of percentages must == 100 (small
        # rounding tolerance). Prevents a bad UI state from ever getting
        # persisted and breaking downstream math.
        total_pct = payload.operating_pct + payload.growth_pct + payload.reserve_pct
        if payload.mode == "percent" and abs(total_pct - 100.0) > 0.05:
            raise HTTPException(
                status_code=400,
                detail=f"Percentages must total 100 (got {total_pct:.2f})",
            )
        data = payload.model_dump()
        data["_singleton"] = True
        data["updated_at"] = _now_iso()
        data["updated_by"] = current["email"]
        await db.allocation_config.update_one(
            {"_singleton": True}, {"$set": data}, upsert=True,
        )
        return {"success": True, **data}

    # ─────────────────────────────────────────────────────────
    # FORECAST (3-year revenue projection)
    # ─────────────────────────────────────────────────────────
    @router.get("/forecast")
    async def forecast(
        months: int = Query(36, ge=6, le=60),
        growth_rate: float = Query(0.10, ge=-0.5, le=1.0),
        _=Depends(get_current_user),
    ):
        # Baseline = last 3 months average of retainer + deployment revenue
        since = (datetime.now(timezone.utc) - timedelta(days=90)).strftime("%Y-%m-%d")
        retainer_agg = db.fin_bank_transactions.aggregate([
            {"$match": {"direction": "in", "category": "retainer", "removed": {"$ne": True}, "date": {"$gte": since}}},
            {"$group": {"_id": None, "sum": {"$sum": "$amount"}, "count": {"$sum": 1}}},
        ])
        deployment_agg = db.fin_bank_transactions.aggregate([
            {"$match": {"direction": "in", "category": "deployment_fee", "removed": {"$ne": True}, "date": {"$gte": since}}},
            {"$group": {"_id": None, "sum": {"$sum": "$amount"}, "count": {"$sum": 1}}},
        ])
        retainer_monthly = 0; retainer_count = 0
        async for r in retainer_agg:
            retainer_monthly = float(r.get("sum", 0)) / 3.0
            retainer_count = int(r.get("count", 0))
        deployment_monthly = 0; deployment_count = 0
        async for r in deployment_agg:
            deployment_monthly = float(r.get("sum", 0)) / 3.0
            deployment_count = int(r.get("count", 0))

        base_monthly = retainer_monthly + deployment_monthly
        monthly_growth = (1.0 + growth_rate) ** (1/12) - 1  # annualized → monthly

        series = []
        today = datetime.now(timezone.utc).replace(day=1)
        for i in range(months):
            month_date = (today.replace(day=1) + timedelta(days=32 * i)).replace(day=1)
            projected = base_monthly * ((1 + monthly_growth) ** i)
            cogs = projected * COGS_RATE
            reserve = projected * RESERVE_RATE
            net = projected - cogs - reserve
            series.append({
                "month": month_date.strftime("%Y-%m"),
                "revenue": round(projected, 2),
                "cogs": round(cogs, 2),
                "reserve": round(reserve, 2),
                "net": round(net, 2),
            })

        return {
            "months": months,
            "annual_growth_rate": growth_rate,
            "baseline_monthly": round(base_monthly, 2),
            "baseline_retainer_monthly": round(retainer_monthly, 2),
            "baseline_deployment_monthly": round(deployment_monthly, 2),
            "recent_retainer_count": retainer_count,
            "recent_deployment_count": deployment_count,
            "series": series,
        }

    # ─────────────────────────────────────────────────────────
    # REPORTS (PDF)
    # ─────────────────────────────────────────────────────────
    @router.get("/reports/pl.pdf")
    async def report_pl_pdf(
        start: Optional[str] = None,
        end: Optional[str] = None,
        _=Depends(get_current_user),
    ):
        year = datetime.now(timezone.utc).year
        start = start or f"{year}-01-01"
        end = end or f"{year}-12-31"
        income, expense = await _pl_data(db, start, end)
        pdf_bytes = _build_pl_pdf(start, end, income, expense)
        return StreamingResponse(
            io.BytesIO(pdf_bytes),
            media_type="application/pdf",
            headers={"Content-Disposition": f'attachment; filename="TEA-PL-{start}-to-{end}.pdf"'},
        )

    @router.get("/reports/k1-summary.pdf")
    async def report_k1_summary_pdf(year: Optional[int] = None, _=Depends(get_current_user)):
        year = year or datetime.now(timezone.utc).year
        summary = await _distributions_data(db, year)
        pdf_bytes = _build_k1_pdf(year, summary)
        return StreamingResponse(
            io.BytesIO(pdf_bytes),
            media_type="application/pdf",
            headers={"Content-Disposition": f'attachment; filename="TEA-K1-Summary-{year}.pdf"'},
        )

    @router.get("/reports/tax-package.pdf")
    async def report_tax_package_pdf(year: Optional[int] = None, _=Depends(get_current_user)):
        year = year or datetime.now(timezone.utc).year
        start = f"{year}-01-01"; end = f"{year}-12-31"
        income, expense = await _pl_data(db, start, end)
        dist = await _distributions_data(db, year)
        pdf_bytes = _build_tax_package_pdf(year, income, expense, dist)
        return StreamingResponse(
            io.BytesIO(pdf_bytes),
            media_type="application/pdf",
            headers={"Content-Disposition": f'attachment; filename="TEA-Tax-Package-{year}.pdf"'},
        )

    # ─────────────────────────────────────────────────────────
    # BANK ACCOUNTS · registry of accounts that hold your money.
    # Manual entry (business checking, petty cash, PayPal balance, etc.).
    # ─────────────────────────────────────────────────────────
    @router.get("/bank-accounts")
    async def list_bank_accounts(_=Depends(get_current_user)):
        from cutover import apply_scheduled_primary  # noqa: PLC0415
        await apply_scheduled_primary(db)
        from recurring import refresh as recurring_refresh  # noqa: PLC0415
        await recurring_refresh(db)
        docs = await db.bank_accounts.find({}, {"_id": 0}).sort([("is_primary", -1), ("nickname", 1)]).to_list(length=100)
        return {"items": docs}

    @router.post("/bank-accounts")
    async def create_bank_account(payload: BankAccountCreate, current=Depends(get_current_user)):
        # If this is being marked primary, demote any existing primary.
        if payload.is_primary:
            await db.bank_accounts.update_many({"is_primary": True}, {"$set": {"is_primary": False}})
        # If there's no primary yet, auto-elect this one.
        has_primary = await db.bank_accounts.find_one({"is_primary": True})
        doc = {
            "id":         str(uuid.uuid4()),
            "nickname":   payload.nickname.strip(),
            "institution": (payload.institution or "").strip(),
            "last4":      (payload.last4 or "").strip(),
            "balance":    float(payload.opening_balance),
            "is_primary": payload.is_primary or (not has_primary),
            "source":     "manual",
            "created_at": _now_iso(),
            "created_by": current["email"],
            "updated_at": _now_iso(),
        }
        await db.bank_accounts.insert_one({**doc})
        return {"success": True, "account": doc}

    @router.patch("/bank-accounts/{account_id}")
    async def update_bank_account(account_id: str, payload: BankAccountUpdate, _=Depends(get_current_user)):
        updates = {k: v for k, v in payload.model_dump(exclude_none=True).items()}
        if not updates:
            return {"success": True}
        if "balance" in updates:
            from finance_engine.cash_ledger import protected_account  # noqa: PLC0415
            if await protected_account(db, account_id):
                raise HTTPException(status_code=409, detail="This account's balance comes from its cash ledger (locked opening balance + postings) and can't be typed over")
        if updates.get("is_primary"):
            await db.bank_accounts.update_many(
                {"is_primary": True, "id": {"$ne": account_id}},
                {"$set": {"is_primary": False}},
            )
        updates["updated_at"] = _now_iso()
        result = await db.bank_accounts.update_one({"id": account_id}, {"$set": updates})
        if not result.matched_count:
            raise HTTPException(status_code=404, detail="Account not found")
        return {"success": True}

    @router.delete("/bank-accounts/{account_id}")
    async def delete_bank_account(account_id: str, _=Depends(require_partner)):
        from finance_engine.cash_ledger import protected_account  # noqa: PLC0415
        if await protected_account(db, account_id):
            raise HTTPException(status_code=409, detail="This account is part of the cash ledger (it has postings or is a cutover / petty cash account) and can't be deleted")
        result = await db.bank_accounts.delete_one({"id": account_id})
        if not result.deleted_count:
            raise HTTPException(status_code=404, detail="Account not found")
        return {"success": True}

    @router.post("/bank-accounts/{account_id}/deposit")
    async def log_deposit(account_id: str, payload: DepositIn, current=Depends(get_current_user)):
        """Log a deposit into a bank account. Increments balance + writes
        a corresponding finance_transaction so it shows up in the ledger."""
        acct = await db.bank_accounts.find_one({"id": account_id})
        if not acct:
            raise HTTPException(status_code=404, detail="Account not found")
        if acct.get("kind") == "petty_cash":
            raise HTTPException(status_code=409, detail="Petty Cash is topped up with 'Replenish drawer' (a transfer from TEA-First Reliance), not a deposit")
        deposit_date = _past_date(payload.date) or _now_iso()[:10]
        from finance_engine.cash_ledger import post as cash_post  # noqa: PLC0415
        dep_ref = str(uuid.uuid4())
        await cash_post(db, account_id, float(payload.amount), "manual_deposit", dep_ref, (payload.memo or f"Deposit · {acct['nickname']}").strip(),
                        current["email"], deposit_date, auto=False)
        # Ledger entry so it lands in Transactions + reserve rule fires (own external id: a shared None id overwrote one row every time)
        await _upsert_transaction(db, {
            "external_id": f"deposit:{dep_ref}",
            "source": "deposit",
            "amount": float(payload.amount),
            "direction": "in",
            "date": deposit_date,
            "name": (payload.memo or f"Deposit · {acct['nickname']}").strip(),
            "category": "other_income",
            "account": acct["nickname"],
            "bank_account_id": account_id,
            "pending": False,
            "removed": False,
            "raw": None,
        })
        return {"success": True}

    # ─────────────────────────────────────────────────────────
    # BILLS · Accounts Payable dashboard.
    # A Bill is a payable — it can be created ad-hoc OR linked to an
    # invoice document already in the Doc Center. Pay flow decrements
    # a bank account's balance and writes a finance transaction.
    # ─────────────────────────────────────────────────────────
    @router.get("/bills")
    async def list_bills(
        status: Optional[str] = None,   # pending | scheduled | paid | cancelled
        include_archived: bool = False,
        _=Depends(get_current_user),
    ):
        from cutover import ensure_debt_bills  # noqa: PLC0415
        await ensure_debt_bills(db)
        from recurring import refresh as recurring_refresh  # noqa: PLC0415
        await recurring_refresh(db)
        q: dict = {}
        if status:
            q["status"] = status
        if not include_archived:
            q["archived"] = {"$ne": True}
        docs = await db.bills.find(q, {"_id": 0}).sort([("due_date", 1)]).to_list(length=500)
        # Enrich with linked document filename + contact name for the UI
        doc_ids = list({b["document_id"] for b in docs if b.get("document_id")})
        contact_ids = list({b["contact_id"] for b in docs if b.get("contact_id")})
        doc_map = {}
        if doc_ids:
            async for d in db.documents.find(
                {"id": {"$in": doc_ids}}, {"_id": 0, "id": 1, "original_filename": 1}
            ):
                doc_map[d["id"]] = d
        contact_map = {}
        if contact_ids:
            async for c in db.crm_contacts.find(
                {"id": {"$in": contact_ids}}, {"_id": 0, "id": 1, "full_name": 1, "business_name": 1}
            ):
                contact_map[c["id"]] = c
        for b in docs:
            if b.get("document_id") and b["document_id"] in doc_map:
                b["document"] = doc_map[b["document_id"]]
            if b.get("contact_id") and b["contact_id"] in contact_map:
                b["contact"] = contact_map[b["contact_id"]]
        # Aggregate summary for the top-of-page metric cards
        summary = {"pending_count": 0, "pending_total": 0.0, "overdue_count": 0, "paid_this_month": 0.0}
        today = datetime.now(timezone.utc).date().isoformat()
        month_prefix = today[:7]
        for b in docs:
            if b.get("status") == "pending":
                summary["pending_count"] += 1
                summary["pending_total"] += float(b.get("amount") or 0)
                if (b.get("due_date") or "9999") < today:
                    summary["overdue_count"] += 1
            elif b.get("status") == "paid":
                if (b.get("paid_at") or "")[:7] == month_prefix:
                    summary["paid_this_month"] += float(b.get("amount") or 0)
        return {"items": docs, "summary": summary}

    @router.post("/bills")
    async def create_bill(payload: BillCreate, current=Depends(get_current_user)):
        # If linking to a document, verify it exists and tag it pending in
        # the Doc Center so the same status shows in both places.
        if payload.document_id:
            doc = await db.documents.find_one({"id": payload.document_id, "is_deleted": False})
            if not doc:
                raise HTTPException(status_code=404, detail="Document not found")
            await db.documents.update_one(
                {"id": payload.document_id},
                {"$set": {"invoice_status": "pending", "invoice_status_updated_at": _now_iso(),
                          "invoice_status_updated_by": current["email"]}},
            )
        bill = {
            "id":          str(uuid.uuid4()),
            "vendor_name": payload.vendor_name.strip(),
            "amount":      float(payload.amount),
            "due_date":    payload.due_date,
            "memo":        (payload.memo or "").strip(),
            "document_id": payload.document_id,
            "contact_id":  payload.contact_id,
            "status":      "pending",
            "created_at":  _now_iso(),
            "created_by":  current["email"],
        }
        await db.bills.insert_one({**bill})
        return {"success": True, "bill": bill}

    @router.patch("/bills/{bill_id}")
    async def update_bill(bill_id: str, payload: BillUpdate, current=Depends(get_current_user)):
        bill = await db.bills.find_one({"id": bill_id})
        if not bill:
            raise HTTPException(status_code=404, detail="Bill not found")
        # Partners can edit paid bills (audit-trail correction). Staff cannot.
        if bill.get("status") == "paid" and not (current.get("role") == "partner"):
            raise HTTPException(status_code=400, detail="Only partners can edit a paid bill")
        updates = {k: v for k, v in payload.model_dump(exclude_none=True).items()}
        if not updates:
            return {"success": True}
        updates["updated_at"] = _now_iso()
        updates["updated_by"] = current["email"]
        await db.bills.update_one({"id": bill_id}, {"$set": updates})
        return {"success": True}

    @router.delete("/bills/{bill_id}")
    async def delete_bill(bill_id: str, current=Depends(get_current_user)):
        """Cancel/void a bill. Partners can delete a paid bill (voids the
        original ledger transaction). Staff can only delete pending bills."""
        bill = await db.bills.find_one({"id": bill_id})
        if not bill:
            raise HTTPException(status_code=404, detail="Bill not found")
        if bill.get("status") == "paid" and not (current.get("role") == "partner"):
            raise HTTPException(status_code=400, detail="Only partners can delete a paid bill")
        # If it was linked to a doc, clear the pending tag on the doc
        if bill.get("document_id"):
            await db.documents.update_one(
                {"id": bill["document_id"]},
                {"$set": {"invoice_status": "none", "invoice_status_updated_at": _now_iso(),
                          "invoice_status_updated_by": current["email"]}},
            )
        # If it was paid, void the corresponding ledger transaction (audit-preserving)
        if bill.get("transaction_id"):
            await db.fin_bank_transactions.update_one(
                {"id": bill["transaction_id"]},
                {"$set": {"removed": True, "voided_reason": f"bill {bill_id} deleted by {current['email']}"}},
            )
        await db.bills.delete_one({"id": bill_id})
        return {"success": True}

    @router.post("/bills/{bill_id}/archive")
    async def archive_bill(bill_id: str, current=Depends(require_partner)):
        r = await db.bills.update_one(
            {"id": bill_id},
            {"$set": {"archived": True, "archived_at": _now_iso(), "archived_by": current["email"]}},
        )
        if not r.matched_count:
            raise HTTPException(status_code=404, detail="Bill not found")
        return {"success": True}

    @router.post("/bills/{bill_id}/unarchive")
    async def unarchive_bill(bill_id: str, _=Depends(require_partner)):
        r = await db.bills.update_one(
            {"id": bill_id},
            {"$set": {"archived": False}, "$unset": {"archived_at": "", "archived_by": ""}},
        )
        if not r.matched_count:
            raise HTTPException(status_code=404, detail="Bill not found")
        return {"success": True}

    @router.post("/bills/{bill_id}/pay")
    async def pay_bill(bill_id: str, payload: BillPayIn, current=Depends(get_current_user)):
        """Mark a bill paid from a specific bank account. Decrements the
        account balance, writes a finance transaction, updates the linked
        Doc Center invoice status. Partner-only for anything ≥ $1,000."""
        bill = await db.bills.find_one({"id": bill_id})
        if not bill:
            raise HTTPException(status_code=404, detail="Bill not found")
        if bill.get("status") == "paid":
            raise HTTPException(status_code=400, detail="Bill already paid")
        amount = float(bill["amount"])
        # Dual-approval gate: matches the existing Expenses > $1,000 rule
        if amount >= BILL_PAY_APPROVAL_THRESHOLD_USD and not (current.get("role") == "partner"):
            raise HTTPException(
                status_code=403,
                detail=f"Bills of ${BILL_PAY_APPROVAL_THRESHOLD_USD:.0f}+ require a partner to pay.",
            )
        acct = await db.bank_accounts.find_one({"id": payload.bank_account_id})
        if not acct:
            raise HTTPException(status_code=404, detail="Bank account not found")

        paid_at = (_past_date(payload.paid_at) or _now_iso()[:10])
        tx = await settle_bill(db, bill, acct, current["email"], paid_at, payload.reference)
        return {"success": True, "transaction_id": tx.get("id")}

    return router


BILL_CATEGORIES = {"debt_service": "debt service", "operating_overhead": "operating overhead"}


async def settle_bill(db, bill: dict, acct: dict, by: str, paid_at: str, reference: Optional[str] = None, auto: bool = False) -> dict:
    """Pay a bill from one bank account: cash register + balance, finance transaction, bill marked paid, Doc Center synced."""
    amount = float(bill["amount"])
    cat = bill.get("category") if bill.get("category") in BILL_CATEGORIES else None
    claim = await db.bills.update_one({"id": bill["id"], "status": {"$ne": "paid"}}, {"$set": {"status": "paid", "paid_at": paid_at, "paid_by": by, "paid_from_account_id": acct["id"],
                                                                                           "reference": (reference or "").strip(), "auto_paid": auto, "updated_at": _now_iso()}})
    if not claim.modified_count:
        raise HTTPException(status_code=400, detail="Bill already paid")
    from finance_engine.cash_ledger import post as cash_post  # noqa: PLC0415
    await cash_post(db, acct["id"], -amount, "bill_payment", bill["id"], f"{'Auto-draft' if auto else 'Bill paid'} · {bill['vendor_name']}" + (f" · {BILL_CATEGORIES[cat]}" if cat else ""),
                    by, paid_at, auto=False, extra={"bill_id": bill["id"], "category": cat})
    tx = await _upsert_transaction(db, {
        "external_id": f"bill:{bill['id']}", "source": "bill_pay", "amount": amount, "direction": "out", "date": paid_at, "name": f"Bill · {bill['vendor_name']}",
        "category": cat or "other_expense", "account": acct["nickname"], "bank_account_id": acct["id"], "bill_id": bill["id"],
        "pending": False, "removed": False, "raw": None,
    })
    await db.bills.update_one({"id": bill["id"]}, {"$set": {"transaction_id": tx.get("id")}})
    if bill.get("document_id"):
        await db.documents.update_one({"id": bill["document_id"]}, {"$set": {"invoice_status": "paid", "invoice_status_updated_at": _now_iso(), "invoice_status_updated_by": by}})
    return tx


async def migrate_legacy_expense_categories(db):
    """Global Category Mapping migration (Sept 2026): fold every legacy
    Expense-ledger category value into one of the three canonical buckets
    (Operating / COGS / Reserve). Runs on every backend boot but only
    touches rows whose category is still on the legacy list — idempotent."""
    legacy_keys = list(LEGACY_EXPENSE_CATEGORY_MAP.keys())
    to_migrate = await db.fin_expenses.find(
        {"category": {"$in": legacy_keys}}, {"_id": 0, "id": 1, "category": 1}
    ).to_list(length=5000)
    if not to_migrate:
        return {"migrated": 0}
    migrated = 0
    for row in to_migrate:
        new_cat = LEGACY_EXPENSE_CATEGORY_MAP.get(row["category"], "operating")
        await db.fin_expenses.update_one(
            {"id": row["id"]},
            {"$set": {
                "category": new_cat,
                "category_migrated_from": row["category"],
                "category_migrated_at": _now_iso(),
            }},
        )
        migrated += 1
    return {"migrated": migrated}


# ============================================================
# INTERNAL: upsert transaction + 10% reserve on income
# ============================================================
async def _upsert_transaction(db, base: dict) -> dict:
    """Upsert a transaction by external_id. On income tx creation, generate
    a paired 10% Working Capital Reserve hold entry (idempotent per tx)."""
    now = _now_iso()
    external_id = base["external_id"]
    existing = await db.fin_bank_transactions.find_one({"external_id": external_id}, {"_id": 0})
    if existing:
        # update mutable fields only, preserve id + reserve linkage
        update = {**base, "updated_at": now}
        update.pop("external_id", None)
        await db.fin_bank_transactions.update_one({"external_id": external_id}, {"$set": update})
        doc = await db.fin_bank_transactions.find_one({"external_id": external_id}, {"_id": 0})
    else:
        tx_id = str(uuid.uuid4())
        doc = {**base, "id": tx_id, "created_at": now, "updated_at": now}
        await db.fin_bank_transactions.insert_one({**doc})

    # Auto-generate 10% reserve hold for INCOME rows once per tx
    if doc.get("direction") == "in" and not doc.get("removed"):
        already = await db.fin_reserve_movements.find_one({"source_tx_id": doc["id"], "type": "hold"})
        if not already:
            hold_amount = float((Decimal(str(doc["amount"])) * Decimal(str(RESERVE_RATE))).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP))
            await db.fin_reserve_movements.insert_one({
                "id": str(uuid.uuid4()),
                "type": "hold",
                "amount": hold_amount,
                "rate": RESERVE_RATE,
                "source_tx_id": doc["id"],
                "source_amount": float(doc["amount"]),
                "source_name": doc.get("name", ""),
                "at": now,
            })
    return _row_out(doc)


# ============================================================
# INTERNAL: P&L + Distributions data (used by API + PDFs)
# ============================================================
async def _pl_data(db, start: str, end: str) -> tuple[dict, dict]:
    income = {"total": 0.0, "by_category": {}}
    expense = {"total": 0.0, "by_category": {}}

    async for r in db.fin_bank_transactions.aggregate([
        {"$match": {"direction": "in", "removed": {"$ne": True}, "date": {"$gte": start, "$lte": end}}},
        {"$group": {"_id": "$category", "sum": {"$sum": "$amount"}}},
    ]):
        cat = r["_id"] or "other_income"
        income["by_category"][cat] = float(r.get("sum", 0))
        income["total"] += float(r.get("sum", 0))

    # Approved expenses
    async for r in db.fin_expenses.aggregate([
        {"$match": {"status": "approved", "incurred_at": {"$gte": start, "$lte": end}}},
        {"$group": {"_id": "$category", "sum": {"$sum": "$amount"}}},
    ]):
        cat = r["_id"] or "other_expense"
        expense["by_category"][cat] = float(r.get("sum", 0))
        expense["total"] += float(r.get("sum", 0))

    return income, expense


async def _distributions_data(db, year: int) -> dict:
    """Mirror of distributions_summary but standalone for PDF generation.
    Uses the SAME category-driven math so the K-1 PDF matches the dashboard
    exactly. NO auto-percentages, NO floor at $0."""
    start = f"{year}-01-01"; end = f"{year}-12-31"
    income, _expense_unused = await _pl_data(db, start, end)
    revenue = income["total"]

    buckets = {"cogs": 0.0, "reserve": 0.0, "operating": 0.0, "other": 0.0}
    async for r in db.fin_expenses.aggregate([
        {"$match": {"status": "approved", "incurred_at": {"$gte": start, "$lte": end}, "archived": {"$ne": True}}},
        {"$group": {"_id": "$category", "total": {"$sum": "$amount"}}},
    ]):
        cat = (r["_id"] or "").lower()
        key = cat if cat in ("cogs", "reserve", "operating") else "other"
        buckets[key] += float(r.get("total", 0))

    cogs = buckets["cogs"]
    reserve = buckets["reserve"]
    op_expenses = buckets["operating"]
    other_expenses = buckets["other"]
    net_distributable = revenue - (cogs + reserve + op_expenses + other_expenses)

    raw_partners = await db.users.find({"role": "partner"}, {"_id": 0, "email": 1, "name": 1}).to_list(length=10)
    partners_by_name: dict = {}
    for p in raw_partners:
        key = (p.get("name") or p["email"]).strip().lower()
        if key not in partners_by_name:
            partners_by_name[key] = {"emails": [p["email"]], "name": p.get("name") or p["email"]}
        else:
            partners_by_name[key]["emails"].append(p["email"])
    partners = list(partners_by_name.values())
    per_partner_share = net_distributable / max(1, len(partners))

    paid_by_email: dict = {}
    async for r in db.fin_distributions.aggregate([
        {"$match": {"paid_at": {"$gte": start, "$lte": end}}},
        {"$group": {"_id": "$partner_email", "paid": {"$sum": "$amount"}}},
    ]):
        paid_by_email[r["_id"]] = float(r.get("paid", 0))

    def _paid_for(emails):
        return sum(paid_by_email.get(e.lower(), 0.0) for e in emails)

    return {
        "year": year,
        "revenue": revenue,
        "cogs": cogs,
        "reserve": reserve,
        "op_expenses": op_expenses,
        "other_expenses": other_expenses,
        "expenses": cogs + reserve + op_expenses + other_expenses,
        "net_distributable": net_distributable,
        "per_partner_share": per_partner_share,
        "partners": [
            {
                "email": p["emails"][0],
                "name": p["name"],
                "share": per_partner_share,
                "paid": _paid_for(p["emails"]),
                "remaining": per_partner_share - _paid_for(p["emails"]),
            } for p in partners
        ],
    }


# ============================================================
# INTERNAL: HTML for email alerts
# ============================================================
def _build_expense_alert_html(exp: dict) -> str:
    return f"""
    <div style="font-family:Georgia,serif;background:#0B0F19;color:#E2E8F0;padding:40px;max-width:560px;margin:0 auto">
      <div style="font-family:'JetBrains Mono',monospace;font-size:11px;letter-spacing:3px;color:#D4AF37;text-transform:uppercase;">
        THE EXCHANGE ALLIANCE // GOVERNANCE · DUAL APPROVAL REQUIRED
      </div>
      <h1 style="color:#F8FAFC;margin:12px 0 20px;font-size:22px;">Expense pending your sign-off</h1>
      <table cellpadding="8" style="border-collapse:collapse;font-size:14px;">
        <tr><td style="color:#94A3B8">Vendor</td><td>{exp['vendor']}</td></tr>
        <tr><td style="color:#94A3B8">Amount</td><td style="color:#D4AF37;font-weight:700;">${exp['amount']:,.2f}</td></tr>
        <tr><td style="color:#94A3B8">Category</td><td>{ALL_CATEGORIES.get(exp['category'], exp['category'])}</td></tr>
        <tr><td style="color:#94A3B8">Submitted by</td><td>{exp['submitted_by']}</td></tr>
        <tr><td style="color:#94A3B8">Description</td><td>{exp.get('description','') or '—'}</td></tr>
      </table>
      <p style="margin-top:24px"><a href="https://theexchangealliance.org/admin/finance/expenses"
        style="background:#D4AF37;color:#0B0F19;padding:14px 28px;text-decoration:none;font-weight:bold;letter-spacing:0.05em">
        REVIEW &amp; APPROVE →</a></p>
      <p style="color:#64748B;font-size:11px;margin-top:32px">
        This message was sent to both partners. Both must approve before this expense is finalized.
      </p>
    </div>
    """


# ============================================================
# PDF BUILDERS (ReportLab)
# ============================================================
def _pdf_style():
    from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle
    from reportlab.lib.enums import TA_LEFT
    styles = getSampleStyleSheet()
    styles.add(ParagraphStyle("NexH1", parent=styles["Heading1"], fontSize=22, textColor="#0B0F19",
                              spaceAfter=8, alignment=TA_LEFT))
    styles.add(ParagraphStyle("NexH2", parent=styles["Heading2"], fontSize=14, textColor="#334155",
                              spaceBefore=14, spaceAfter=6))
    styles.add(ParagraphStyle("NexMono", parent=styles["Normal"], fontName="Courier",
                              fontSize=9, textColor="#64748B", spaceAfter=4))
    styles.add(ParagraphStyle("NexLabel", parent=styles["Normal"], fontSize=8, textColor="#94A3B8",
                              spaceAfter=2))
    return styles


def _pdf_header(story, title: str, subtitle: str):
    from reportlab.platypus import Paragraph, Spacer
    styles = _pdf_style()
    story.append(Paragraph("THE EXCHANGE ALLIANCE", styles["NexMono"]))
    story.append(Paragraph(title, styles["NexH1"]))
    story.append(Paragraph(subtitle, styles["NexMono"]))
    story.append(Spacer(1, 12))


def _pl_table(income: dict, expense: dict):
    from reportlab.platypus import Table, TableStyle
    from reportlab.lib import colors
    rows = [["Category", "Amount"]]
    rows.append(["INCOME", ""])
    for k, v in sorted(income["by_category"].items(), key=lambda x: -x[1]):
        rows.append([f"  {ALL_CATEGORIES.get(k, k)}", f"${v:,.2f}"])
    rows.append(["  Total Income", f"${income['total']:,.2f}"])
    rows.append(["EXPENSES", ""])
    for k, v in sorted(expense["by_category"].items(), key=lambda x: -x[1]):
        rows.append([f"  {ALL_CATEGORIES.get(k, k)}", f"${v:,.2f}"])
    rows.append(["  Total Expenses", f"${expense['total']:,.2f}"])
    rows.append(["NET INCOME", f"${(income['total'] - expense['total']):,.2f}"])
    t = Table(rows, colWidths=[320, 140])
    t.setStyle(TableStyle([
        ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
        ("FONTNAME", (0, -1), (-1, -1), "Helvetica-Bold"),
        ("FONTSIZE", (0, 0), (-1, -1), 10),
        ("TEXTCOLOR", (0, 0), (-1, 0), colors.HexColor("#0B0F19")),
        ("LINEBELOW", (0, 0), (-1, 0), 1, colors.HexColor("#0B0F19")),
        ("LINEBELOW", (0, -1), (-1, -1), 1.5, colors.HexColor("#D4AF37")),
        ("BACKGROUND", (0, -1), (-1, -1), colors.HexColor("#FDF6E3")),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 6),
        ("TOPPADDING", (0, 0), (-1, -1), 6),
    ]))
    return t


def _distributions_table(dist: dict):
    from reportlab.platypus import Table, TableStyle
    from reportlab.lib import colors
    rows = [["Partner", "Share (50%)", "Paid YTD", "Remaining"]]
    for p in dist["partners"]:
        rows.append([p["name"], f"${p['share']:,.2f}", f"${p['paid']:,.2f}", f"${p['remaining']:,.2f}"])
    t = Table(rows, colWidths=[220, 100, 90, 90])
    t.setStyle(TableStyle([
        ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
        ("FONTSIZE", (0, 0), (-1, -1), 10),
        ("LINEBELOW", (0, 0), (-1, 0), 1, colors.HexColor("#0B0F19")),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 6),
        ("TOPPADDING", (0, 0), (-1, -1), 6),
    ]))
    return t


def _build_pl_pdf(start: str, end: str, income: dict, expense: dict) -> bytes:
    from reportlab.platypus import SimpleDocTemplate, Paragraph, Spacer
    buf = io.BytesIO()
    doc = SimpleDocTemplate(buf, pagesize=(612, 792), leftMargin=48, rightMargin=48, topMargin=48, bottomMargin=48)
    story: List[Any] = []
    _pdf_header(story, "Profit &amp; Loss Statement", f"Period: {start} → {end}")
    story.append(_pl_table(income, expense))
    story.append(Spacer(1, 24))
    styles = _pdf_style()
    story.append(Paragraph(
        f"Generated {datetime.now(timezone.utc).strftime('%Y-%m-%d %H:%M UTC')} · "
        f"The Exchange Alliance · Internal management report",
        styles["NexMono"],
    ))
    doc.build(story)
    return buf.getvalue()


def _build_k1_pdf(year: int, dist: dict) -> bytes:
    from reportlab.platypus import SimpleDocTemplate, Paragraph, Spacer, Table, TableStyle
    from reportlab.lib import colors
    buf = io.BytesIO()
    doc = SimpleDocTemplate(buf, pagesize=(612, 792), leftMargin=48, rightMargin=48, topMargin=48, bottomMargin=48)
    story: List[Any] = []
    styles = _pdf_style()
    _pdf_header(story, f"Schedule K-1 Summary · {year}", "CPA-ready member share summary · not IRS-filed")

    story.append(Paragraph("Partnership summary", styles["NexH2"]))
    partnership_rows = [
        ["Gross Revenue",           f"${dist['revenue']:,.2f}"],
        ["COGS",                    f"$({dist['cogs']:,.2f})"],
        ["Reserve",                 f"$({dist['reserve']:,.2f})"],
        ["Operating Expenses",      f"$({dist['op_expenses']:,.2f})"],
    ]
    if dist.get("other_expenses"):
        partnership_rows.append(["Other Approved Expenses", f"$({dist['other_expenses']:,.2f})"])
    partnership_rows.append(["Net Distributable", f"${dist['net_distributable']:,.2f}"])
    t = Table(partnership_rows, colWidths=[320, 140])
    t.setStyle(TableStyle([
        ("FONTSIZE", (0, 0), (-1, -1), 10),
        ("FONTNAME", (0, -1), (-1, -1), "Helvetica-Bold"),
        ("LINEBELOW", (0, -1), (-1, -1), 1.5, colors.HexColor("#D4AF37")),
        ("BACKGROUND", (0, -1), (-1, -1), colors.HexColor("#FDF6E3")),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 6),
        ("TOPPADDING", (0, 0), (-1, -1), 6),
    ]))
    story.append(t)

    story.append(Paragraph("Partner distributions", styles["NexH2"]))
    story.append(_distributions_table(dist))
    story.append(Spacer(1, 20))
    story.append(Paragraph(
        "This is a management summary intended for your CPA. The IRS Schedule K-1 must be filed by "
        "your accountant using this data as inputs. Ownership: 50% / 50% between the two partners "
        "listed. Ordinary business income share equals Net Distributable Income divided by two.",
        styles["NexMono"],
    ))
    doc.build(story)
    return buf.getvalue()


def _build_tax_package_pdf(year: int, income: dict, expense: dict, dist: dict) -> bytes:
    from reportlab.platypus import SimpleDocTemplate, Paragraph, PageBreak, Spacer
    buf = io.BytesIO()
    doc = SimpleDocTemplate(buf, pagesize=(612, 792), leftMargin=48, rightMargin=48, topMargin=48, bottomMargin=48)
    story: List[Any] = []
    styles = _pdf_style()

    _pdf_header(story, f"Tax Package · {year}", "P&amp;L + Distributions Ledger · Form 1120 inputs")
    story.append(Paragraph("Section 1 · Profit &amp; Loss", styles["NexH2"]))
    story.append(_pl_table(income, expense))
    story.append(PageBreak())

    _pdf_header(story, f"Section 2 · Distributions · {year}", "Distributions paid year-to-date")
    story.append(_distributions_table(dist))
    story.append(Spacer(1, 20))
    story.append(Paragraph(f"Net distributable: ${dist['net_distributable']:,.2f}", styles["NexMono"]))
    story.append(PageBreak())

    _pdf_header(story, f"Section 3 · Cover Letter", "For your CPA")
    story.append(Paragraph(
        f"To whom it may concern: enclosed is the {year} tax package for The Exchange Alliance "
        f"(EIN 43-2209994), 7433 Springside Drive, Myrtle Beach, SC 29588. "
        f"The Exchange Alliance is a corporation with a Form 1120 filing requirement. "
        f"This package includes the Profit &amp; Loss statement and distributions paid year-to-date. "
        f"Please prepare the Form 1120 return using these figures.",
        styles["NexMono"],
    ))
    doc.build(story)
    return buf.getvalue()
