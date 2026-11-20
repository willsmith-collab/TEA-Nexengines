"""Finance flow report: one month at a time — money in / out / held, every ledger row by category,
a 'needs attention' list, and super-admin fixes (void · fix amount/category · move resident · mark reviewed).
Fixes never edit amounts: they post reversing + replacement rows through post_row / reverse_row."""
from collections import defaultdict
from datetime import date, datetime, timedelta, timezone
from typing import Optional
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel

from .clearinghouse import _enrich as clearinghouse_enrich
from .common import BUCKETS, C, RESIDENTS, TYPES, actor, now, post_row, require_super, resident_or_404, reverse_row
from .obligations import derive as obligation_derive, paid_map

CATS = [
    ("paychecks", "Paychecks", "Earned", "Taken back", "Gross pay reported from residents' paychecks"),
    ("fees", "Program fees", "Charged", "Credited back", "Rent / case management / overhead charged from pay"),
    ("savings", "Savings", "Saved", "Withdrawn", "Residents' protected savings"),
    ("loans", "Line of Credit", "Repaid", "Extended", "Line of credit extended to residents and their repayments"),
    ("penalties", "NCN & penalties", "Cleared", "Charged", "Non-Compliance Notices and other charges"),
    ("accounts", "Cash & rent escrow", "In", "Out", "Cash in hand and rent escrow"),
    ("rent", "Rent", "Withheld", "Paid to landlord", "Rent withheld from pay and checks written to the landlord"),
    ("payouts", "Resident payouts", "In", "Out", "Net wages paid to residents, session payouts and disbursements"),
    ("spending", "Program & staff spending", "Reclaimed", "Spent", "Envelope, staff receipts and program spending (staff hours are tracked separately)"),
    ("archive", "Archive moves", "Returned", "Swept", "Balances moved when a resident is archived or returns"),
    ("fronted", "Fronted by TEA", "Fronted", "Repaid", "Cash in hand given to residents from paychecks whose employer invoice isn't paid yet — TEA is fronting it until the employer pays"),
    ("life_llc", "LIFE LLC", "In", "Out", "Employer invoice billed amount minus resident pay (booked when the invoice is issued) and bills paid to LIFE LLC"),
    ("hours", "Staff hours tracked · no cash", "In", "Tracked", "Staff payroll hours at $15/hr from the statement — tracked only, no money paid or received"),
    ("tracking", "Tracking only · no cash", "In", "Tracked", "CM split into homework slices, session payouts owed and kickbacks — bookkeeping, no money moved"),
]
CAT_KEYS = [c[0] for c in CATS]
BUCKET_CAT = {"payroll": "paychecks", "program_fee": "fees", "overhead": "fees", "savings": "savings", "loan": "loans", "penalty": "penalties",
              "checking": "accounts", "escrow": "accounts", "payout": "payouts", "life_llc": "life_llc"}
HELD = ("savings", "escrow", "checking")
SOURCES = [("paychecks", "Paycheck"), ("penalties", "Penalty / NCN"), ("rent_roll", "Rent roll"), ("program_fees", "Program fee"), ("savings_requests", "Savings request"),
           ("director_credits", "Director credit"), ("fund_requests", "Fund request"), ("session_payouts", "Session payout"), ("payroll", "Payroll run"), ("invoices", "Invoice")]
LIVE = {"excluded_from_balance": {"$ne": True}, "type": {"$nin": ["assessment", "assessment_roll"]}}  # weekly charges are non-cash
SHORT = {"deposit": "Deposit", "withdrawal": "Cash out", "transfer": "Transfer", "fee": "Program fee", "payment": "Payment", "disbursement": "Disbursement",
         "adjustment": "Adjustment", "correction": "Correction", "loan_taken": "Line of credit extended", "loan_repaid": "Line of credit repaid", "savings_deposit": "Saved",
         "savings_withdrawal": "Savings withdrawn", "penalty": "NCN / penalty", "paycheck_split": "Paycheck", "outside_income": "Outside income", "ministry_work": "Ministry Work",
         "recoupment": "Recoupment", "archive_sweep": "Archive sweep", "archive_return": "Archive return", "archive_redirect": "Archive redirect", "life_llc_margin": "LIFE LLC margin"}
ET = ZoneInfo("America/New_York")
_TYPE_HOME = {"loan_taken": "loan", "loan_repaid": "loan", "savings_deposit": "savings", "savings_withdrawal": "savings", "penalty": "penalty", "paycheck_split": "payroll"}


FLOW = {}
# Views inside a category: (key, label, buckets, "Check amount" limit per line / resident-week)
PARTS = {"accounts": [("rent", "Rent escrow", ("escrow",), 175.0), ("cash", "Cash in hand", None, None)],
         "fees": [("cm", "PACT Fee", ("program_fee",), 125.0), ("overhead", "Overhead", None, None)]}


def tag_parts(key: str, rows: list) -> None:
    """Puts each row in its view (rent vs cash, CM vs overhead), flags rent/CM lines or resident-weeks over the limit,
    and marks possible duplicates: two or more rent/CM lines for the same resident and pay week."""
    (pk, _, buckets, limit), (other, *_) = PARTS[key]
    week, lines = defaultdict(float), defaultdict(list)
    for x in rows:
        x["part"] = pk if (x.get("ledger_bucket") or x.get("bucket")) in buckets else other
        live = x["part"] == pk and not x.get("voided") and not x.get("void_of") and x.get("type") not in ("fee", "track")
        pay = x.get("earned_date") or x.get("pay_period_end") or x["effective_date"]
        x["_wk"] = (x.get("resident_id") or x.get("resident_name"), friday(date.fromisoformat(pay[:10])).isoformat()) if live else None
        if live:
            week[x["_wk"]] += x["amount"] if x["direction"] == "credit" else -x["amount"]
            if x["direction"] == "credit" and not str(x.get("type") or "").startswith("dues_week_"):
                lines[x["_wk"]].append(x["id"])
    for x in rows:
        wk = x.pop("_wk")
        if wk and ((x["direction"] == "credit" and x["amount"] > limit + 0.004) or week[wk] > limit + 0.004):
            x["check_amount"] = True
            x["check_reason"] = f"Over ${limit:,.0f}" + (f" · week total ${week[wk]:,.2f}" if week[wk] > limit + 0.004 else "")
        if wk and len(lines[wk]) > 1 and x["id"] in lines[wk]:
            x["dup"] = {"week": wk[1], "ids": [i for i in lines[wk] if i != x["id"]]}


def pay_status(pc: Optional[dict], gross: Optional[dict], invs: dict) -> tuple:
    """('paid' | 'waiting' | None, label) for the money behind a rent / CM line: the labor invoice, else the paycheck's vendor
    check, else the statement's employer-payment line for that paycheck."""
    inv = invs.get((pc or {}).get("invoice_id"))
    if inv:
        return ("paid", f"Invoice #{inv.get('invoice_number')} paid") if inv["status"] == "paid" else ("waiting", f"Invoice #{inv.get('invoice_number')} waiting · {inv['status']}")
    if pc and pc.get("vendor_status") == "waiting":
        return "waiting", "Waiting on vendor check"
    st = str((gross or {}).get("status") or "").lower()
    if gross and (gross.get("section") == 4 or st.startswith("pending")):
        return "waiting", "Waiting · employer funds not received (statement)"
    if pc and pc.get("vendor_status") == "received":
        return "paid", f"Paid · vendor check {pc['vendor_received_at'][:10]}" if pc.get("vendor_check_id") and pc.get("vendor_received_at") else "Paid · paycheck received"
    if gross and gross["kind"] == "payout":
        return "paid", "Paid · resident payout made (statement)"
    if gross:
        return "paid", f"Paid · {st}" if st.startswith("paid ") else "Paid · employer payment received (statement)"
    return None, "Payment status unknown"


def origin_of(x: dict, pc: Optional[dict] = None) -> str:
    """Where a rent / CM line came from: a labor invoice, a resident's self-logged paycheck, or an employer paycheck."""
    if pc and pc.get("invoice_id"):
        return "Labor invoice attached"
    text = f"{(pc or {}).get('employer') or ''} {x.get('description') or ''}".lower()
    if "self-reported" in text or "resident portal" in text or ((pc or {}).get("self_reported_by") or {}).get("kind") == "resident":
        return "Self-logged by resident"
    if "invoice" in text:
        return "Labor invoice attached"
    emp = (pc or {}).get("employer") or ((x.get("description") or "").split(" · ")[1] if x.get("from_statement") and " · " in (x.get("description") or "") else "")
    return f"Employer paycheck{' · ' + emp if emp else ''}"


async def bucket_balances(db, upto: str) -> dict:
    """bucket → {all, org} balance through `upto` (YYYY-MM-DD). Days inside a locked statement month use the statement."""
    from .statements import locked, statement_rows  # noqa: PLC0415
    stmts = await locked(db)
    out = defaultdict(lambda: {"all": 0.0, "org": 0.0})
    async for g in db[C["transactions"]].aggregate([
            {"$match": {**LIVE, "created_at": {"$lte": f"{upto}T23:59:59.999999+00:00"}}},
            {"$group": {"_id": {"b": "$bucket", "d": {"$substrBytes": ["$created_at", 0, 10]}, "org": {"$eq": [{"$ifNull": ["$resident_id", None]}, None]}},
                        "s": {"$sum": {"$cond": [{"$eq": ["$direction", "credit"]}, "$amount", {"$multiply": ["$amount", -1]}]}}}}]):
        if in_locked_(stmts, g["_id"]["d"]):
            continue
        out[g["_id"]["b"]]["all"] += g["s"]
        if g["_id"]["org"]:
            out[g["_id"]["b"]]["org"] += g["s"]
    for x in await statement_rows(db, stmts, "0000-01-01", upto):
        v = x["amount"] if x["direction"] == "credit" else -x["amount"]
        out[x["ledger_bucket"]]["all"] += v
        if not x["resident_id"]:
            out[x["ledger_bucket"]]["org"] += v
    return {b: {"all": round(v["all"], 2), "org": round(v["org"], 2)} for b, v in out.items()}


def trailing_range(days: int = 30) -> tuple:
    """(from, to) ET dates for the trailing N days ending today — the desk's 'trailing 30d'."""
    t = datetime.now(ET).date()
    return (t - timedelta(days=days - 1)).isoformat(), t.isoformat()


def custom_period(start: str, end: str) -> tuple:
    try:
        f, t = date.fromisoformat(start), date.fromisoformat(end)
    except ValueError:
        raise HTTPException(status_code=422, detail="start and end must be YYYY-MM-DD") from None
    if t < f:
        raise HTTPException(status_code=422, detail="end must be on or after start")
    pt = f - timedelta(days=1)
    return f.isoformat(), t.isoformat(), f"{f.isoformat()}→{t.isoformat()}", (pt - (t - f)).isoformat(), pt.isoformat()


def in_locked_(stmts: list, d: str) -> bool:
    return any(x["header"]["period_start"] <= d <= x["header"]["period_end"] for x in stmts)


def cat_of(t: dict) -> str:
    return "archive" if t["type"].startswith("archive_") else BUCKET_CAT.get(t["bucket"], "accounts")


def month_range(month: str) -> tuple:
    try:
        y, m = (int(x) for x in month.split("-"))
        start = date(y, m, 1)
    except ValueError:
        raise HTTPException(status_code=422, detail="month must be YYYY-MM") from None
    end = (start.replace(day=28) + timedelta(days=4)).replace(day=1) - timedelta(days=1)
    return start.isoformat(), end.isoformat()


def friday(d: date) -> date:
    return d + timedelta(days=(4 - d.weekday()) % 7)


def period(month: Optional[str], week: Optional[str]) -> tuple:
    """(from, to, label, prev_month, prev_week) for a month (YYYY-MM) or a Friday-ending week (any date in it)."""
    if week:
        try:
            end = friday(date.fromisoformat(week))
        except ValueError:
            raise HTTPException(status_code=422, detail="week must be YYYY-MM-DD") from None
        return (end - timedelta(days=6)).isoformat(), end.isoformat(), end.isoformat(), None, (end - timedelta(days=7)).isoformat()
    if not month:
        raise HTTPException(status_code=422, detail="Pick a month or a week")
    if month == "all":
        return ALL_START, datetime.now(ET).date().isoformat(), "all", None, None
    f, t = month_range(month)
    return f, t, month, (date.fromisoformat(f) - timedelta(days=1)).strftime("%Y-%m"), None


ALL_START = "2000-01-01"  # "All time": everything in the ledger (old-portal paychecks date from their pay period)


def _nice(d: str) -> str:
    x = date.fromisoformat(d)
    return f"{x.strftime('%b')} {x.day}, {x.year}"


def _anchor(at: Optional[str], today: date) -> date:
    """A desk period anchor (any date, or YYYY-MM). Bad, missing or future → today."""
    try:
        d = date.fromisoformat(f"{at}-01" if at and len(at) == 7 else at) if at else today
    except ValueError:
        return today
    return today if d > today else d


def named_range(p: str, at: Optional[str] = None) -> dict:
    """The desk's Week / Month / All time (optionally a past week or month via `at`), built from the Finance Report's own
    period() so the two never disagree. Also returns the anchors for the previous / next period and for switching view."""
    today = datetime.now(ET).date()
    d = _anchor(at, today)
    if p == "week":
        f, t, *_ = period(None, d.isoformat())
        fd = date.fromisoformat(f)
        cur = fd <= today <= date.fromisoformat(t)
        return {"period": p, "from": f, "to": t, "label": f"{_nice(f)} to {_nice(t)}", "report": {"week": t}, "current": cur,
                "prev": (fd - timedelta(days=7)).isoformat(), "next": None if cur else (fd + timedelta(days=7)).isoformat(),
                "switch": {"week": f, "month": f[:7], "all": None}}
    if p == "month":
        m = d.strftime("%Y-%m")
        f, t, *_ = period(m, None)
        fd = date.fromisoformat(f)
        cur = m == today.strftime("%Y-%m")
        sat = fd + timedelta(days=(5 - fd.weekday()) % 7)  # first Saturday→Friday week that starts inside the month
        return {"period": p, "from": f, "to": t, "label": f"{_nice(f)} to {_nice(t)}", "report": {"month": m}, "current": cur,
                "prev": (fd - timedelta(days=1)).strftime("%Y-%m"), "next": None if cur else (date.fromisoformat(t) + timedelta(days=1)).strftime("%Y-%m"),
                "switch": {"week": min(sat, today).isoformat(), "month": m, "all": None}}
    if p == "all":
        f, t, *_ = period("all", None)
        return {"period": p, "from": f, "to": t, "label": "All time", "report": {"month": "all"}, "current": True, "prev": None, "next": None,
                "switch": {"week": None, "month": None, "all": None}}
    if p == "30d":  # roles without the toggle keep the old trailing 30 days
        f, t = trailing_range()
        return {"period": p, "from": f, "to": t, "label": "Last 30 days", "report": {"start": f, "end": t}, "current": True}
    raise HTTPException(status_code=422, detail="period must be week, month or all")


def et_bounds(f: str, t: str) -> dict:
    """created_at filter for ET calendar days f..t (inclusive)."""
    lo = datetime.fromisoformat(f"{f}T00:00:00").replace(tzinfo=ET).astimezone(timezone.utc).isoformat()
    hi = datetime.fromisoformat(f"{(date.fromisoformat(t) + timedelta(days=1)).isoformat()}T00:00:00").replace(tzinfo=ET).astimezone(timezone.utc).isoformat()
    return {"created_at": {"$gte": lo, "$lt": hi}}


async def active_residents_with_activity(db, f: str, t: str) -> int:
    """Distinct residents with a ledger row created in f..t who are not archived (Archive card rule: status 'archived')."""
    from resident_engine.archive import archived_ids  # noqa: PLC0415
    gone = set(await archived_ids(db))
    rids = await db[C["transactions"]].distinct("resident_id", et_bounds(f, t) if f != ALL_START else {})
    return len([r for r in rids if r and r not in gone])


def _et(ts: str) -> date:
    try:
        return datetime.fromisoformat(ts).astimezone(ET).date()
    except (TypeError, ValueError):
        return date.fromisoformat(ts[:10])


class Recv(dict):
    """paycheck id → date it counts as cash in. `waiting` = paychecks still waiting on the vendor check (not Money in yet)."""
    waiting: set = set()


async def received_map(db) -> dict:
    """Received paychecks land on their vendor check date (old ones on the date they came in); waiting ones are flagged."""
    m = Recv()
    m.waiting = set()
    async for p in db[C["paychecks"]].find({}, {"_id": 0, "id": 1, "self_reported_at": 1, "created_at": 1, "legacy_import": 1, "pay_period_end": 1,
                                                 "vendor_status": 1, "vendor_received_at": 1}):
        if p.get("vendor_status") == "waiting":
            m.waiting.add(p["id"])
            m[p["id"]] = received_on(p)
        else:
            m[p["id"]] = date.fromisoformat(p["vendor_received_at"][:10]) if p.get("vendor_received_at") else received_on(p)
    return m


def received_on(p: dict) -> date:
    """Old-platform imports carry the import time as their report date, so use their pay period end instead."""
    if p.get("legacy_import") and p.get("pay_period_end"):
        return date.fromisoformat(p["pay_period_end"][:10])
    return _et(p.get("self_reported_at") or p["created_at"])


def eff_date(t: dict, recv: dict) -> date:
    return recv.get(t.get("reference_id")) or _et(t["created_at"])


def _r(v) -> float:
    return round(v or 0, 2)


class ReasonIn(BaseModel):
    reason: str


class FixIn(BaseModel):
    reason: str
    amount: Optional[float] = None
    type: Optional[str] = None
    bucket: Optional[str] = None


class MoveIn(BaseModel):
    reason: str
    resident_id: str


class ReviewIn(BaseModel):
    key: str
    note: str = ""


def build(db, get_user) -> APIRouter:
    r = APIRouter(prefix="/fin/flow", tags=["finance-flow"])
    T = db[C["transactions"]]

    def sup(user):
        require_super(user, "use the finance report")

    async def names(ids) -> dict:
        return {x["id"]: {"name": f"{x.get('first_name', '')} {x.get('last_name', '')}".strip(), "status": x.get("status"), "archived_at": x.get("archived_at")}
                async for x in db[RESIDENTS].find({"id": {"$in": list({i for i in ids if i})}}, {"_id": 0, "id": 1, "first_name": 1, "last_name": 1, "status": 1, "archived_at": 1})}

    async def held_at(end: str) -> dict:
        bal = await bucket_balances(db, end)
        return {b: bal[b]["all"] for b in (*HELD, "loan") if b in bal}

    async def rows_in(f: str, t: str, flt: dict, proj: Optional[dict] = None, recv: Optional[dict] = None) -> list:
        recv = recv if recv is not None else await received_map(db)
        fd, td = date.fromisoformat(f), date.fromisoformat(t)
        lo, hi = (fd - timedelta(days=1)).isoformat(), (td + timedelta(days=2)).isoformat()
        pids = [k for k, d in recv.items() if fd <= d <= td]
        out = []
        async for x in T.find({**LIVE, **flt, "$or": [{"created_at": {"$gte": lo, "$lte": hi}}, {"reference_id": {"$in": pids}}]}, proj or {"_id": 0}):
            d = eff_date(x, recv)
            if fd <= d <= td:
                x["effective_date"] = d.isoformat()
                out.append(x)
        return out

    async def card_rows(f: str, t: str, flt: dict, recv=None, proj=None) -> list:
        """Ledger rows, except days covered by a locked statement — those come straight from the statement (source of truth)."""
        from .statements import extra_rows, locked, statement_rows  # noqa: PLC0415
        stmts = await locked(db)
        # LIFE LLC margin is never on an old-portal statement, so it always counts on top of it
        rows = [x for x in await rows_in(f, t, flt, proj, recv) if x.get("type") == "life_llc_margin" or not in_locked_(stmts, x["effective_date"])]
        for x in rows:
            x["category"] = cat_of(x)
        rows += await statement_rows(db, stmts, f, t, cards=True)
        rows += [x for x in await extra_rows(db, f, t) if x.get("pay_landlord") or not in_locked_(stmts, x["effective_date"])]
        rows += await vendor_rows(f, t)  # new-portal paychecks are never in an uploaded statement, so they count on top of it
        return rows

    async def vendor_rows(f: str, t: str) -> list:
        """New-portal paychecks have no employer-pay ledger row: they show under Paychecks from their own record — Received ones on the
        vendor check date (Money in), Waiting ones on the day they were logged (listed, never counted)."""
        pcs = await db[C["paychecks"]].find({"status": "verified", "archived": {"$ne": True}, "$or": [{"vendor_status": "waiting"}, {"vendor_check_id": {"$nin": [None, ""]}},
                                                                                                    {"invoice_id": {"$nin": [None, ""]}}]},
                                            {"_id": 0, "id": 1, "resident_id": 1, "employer": 1, "gross_amount": 1, "vendor_status": 1, "vendor_received_at": 1, "created_at": 1,
                                             "self_reported_at": 1, "pay_period_start": 1, "pay_period_end": 1, "invoice_id": 1, "vendor_check_id": 1}).to_list(20000)
        inv_paid = {i["id"]: _et(i["paid_at"]).isoformat() async for i in db[C["invoices"]].find(
            {"id": {"$in": list({p["invoice_id"] for p in pcs if p.get("invoice_id")})}, "status": "paid", "paid_at": {"$nin": [None, ""]}}, {"_id": 0, "id": 1, "paid_at": 1})}
        has_pay = set(await T.distinct("reference_id", {"reference_id": {"$in": [p["id"] for p in pcs]}, "bucket": "payroll"})) if pcs else set()
        from .statements import locked  # noqa: PLC0415
        stmts = await locked(db)
        out = []
        for p in pcs:
            if p["id"] in has_pay:
                continue
            by_inv = p.get("invoice_id") and not p.get("vendor_check_id") and p.get("vendor_status") != "waiting"
            if by_inv and (p["invoice_id"] not in inv_paid or in_locked_(stmts, inv_paid[p["invoice_id"]])):
                continue  # employer hasn't paid the invoice yet (not cash in), or the month's locked statement already counts it
            d = inv_paid[p["invoice_id"]] if by_inv else (p.get("vendor_received_at") or "")[:10] if p.get("vendor_status") == "received" else received_on(p).isoformat()
            if d and f <= d <= t:
                out.append({"id": f"pc:{p['id']}", "resident_id": p["resident_id"], "type": "paycheck_received", "bucket": "payroll", "category": "paychecks",
                            "amount": round(p.get("gross_amount") or 0, 2), "direction": "credit", "effective_date": d, "created_at": p["created_at"], "from_vendor": True,
                            "reference_id": p["id"], "reference_type": "fin_paychecks",
                            "description": f"{p.get('employer') or 'Paycheck'} · {p.get('pay_period_start')}→{p.get('pay_period_end')}",
                            "type_label": "Paycheck", "vendor_status": p.get("vendor_status") or "received"})
        nm = await names([x["resident_id"] for x in out]) if out else {}
        for x in out:
            x["resident_name"] = nm.get(x["resident_id"], {}).get("name", "—")
        return out

    async def month_cats(f: str, t: str, recv: dict) -> dict:
        agg = {k: {"in": 0.0, "out": 0.0, "count": 0} for k in CAT_KEYS}
        waiting = getattr(recv, "waiting", set())
        for x in await card_rows(f, t, {"voided": {"$ne": True}, "void_of": None}, recv,
                                 {"_id": 0, "type": 1, "bucket": 1, "amount": 1, "direction": 1, "reference_id": 1, "created_at": 1, "description": 1}):
            if x["category"] == "paychecks" and x.get("reference_id") in waiting:
                continue  # still waiting on the vendor check: not cash in yet
            g = agg[x["category"]]
            g["in" if x["direction"] == "credit" else "out"] += x["amount"]
            g["count"] += 1
            if x["category"] == "spending" and x.get("ledger_bucket") == "life_llc":
                agg["life_llc"]["out"] += x["amount"]  # bills paid to LIFE LLC: also shown on the LIFE LLC card (money out still counts them once)
                agg["life_llc"]["count"] += 1
        return agg

    def out_parts(agg: dict) -> list:
        """Where Money Out went (and Money In came from) — each part opens its category list."""
        sp = agg["spending"]
        return [{"key": k, "cat": c, "label": lbl, "amount": _r(v)} for k, c, lbl, v in (
            ("payouts", "payouts", "Resident payouts (net wages)", agg["payouts"]["out"] - agg["payouts"]["in"]),
            ("landlord", "rent", "Landlord rent checks", agg["rent"]["out"]),
            ("program", "spending", "Program spending & receipts", sp["out"]),
            ("reclaimed", "spending", "Reclaimed / refunds back", -(sp["in"])),
        ) if abs(v) > 0.004]

    def summary(agg: dict) -> dict:
        """Actual cash only (same as the statement PDF): in = employer pay received; out = resident payouts, landlord checks,
        program spending. Staff hours at $15/hr are tracked, not paid. Everything else moved money between buckets without crossing the program boundary."""
        money_in = agg["paychecks"]["in"] - agg["paychecks"]["out"]
        money_out = agg["payouts"]["out"] - agg["payouts"]["in"] + agg["rent"]["out"] + agg["spending"]["out"] - agg["spending"]["in"]
        return {"in": _r(money_in), "out": _r(money_out), "internal": _r(sum(v["amount"] for v in internal(agg))), "out_parts": out_parts(agg),
                "in_parts": [x for x in ({"key": "employer", "cat": "paychecks", "label": "Employer payments for resident labor", "amount": _r(agg["paychecks"]["in"])},
                                         {"key": "corrections", "cat": "paychecks", "label": "Paycheck corrections", "amount": _r(-agg["paychecks"]["out"])}) if abs(x["amount"]) > 0.004]}

    def internal(agg: dict) -> list:
        return [{"key": k, "label": lbl, "amount": _r(v)} for k, lbl, v in (
            ("rent", "Rent withheld from pay", agg["rent"]["in"]), ("cm", "PACT Fee & program fees", agg["fees"]["in"] - agg["fees"]["out"]),
            ("saved", "Saved", agg["savings"]["in"]), ("unsaved", "Savings withdrawn", agg["savings"]["out"]),
            ("loc_out", "Line of credit extended", agg["loans"]["out"]), ("loc_in", "Line of credit repaid", agg["loans"]["in"]),
            ("deposit", "Resident account deposits", agg["accounts"]["in"]), ("withdrawal", "Resident account withdrawals", agg["accounts"]["out"]),
            ("ncn", "NCN & penalties", agg["penalties"]["in"] + agg["penalties"]["out"]),
            ("tracking", "Tracking only (CM slices, payouts owed)", agg["tracking"]["in"] + agg["tracking"]["out"]),
            ("hours", "Staff hours tracked ($15/hr)", agg["hours"]["in"] + agg["hours"]["out"]))]

    async def totals(f: str, t: str) -> dict:
        """Money in / out / internal for any date range — the one shared helper the report and the desk both use."""
        return summary(await month_cats(f, t, await received_map(db)))

    async def collected(f: str, t: str) -> dict:
        """Real money that landed in Rent / PACT Fee / Line of Credit, from the same rows as the report (voids and their
        reversals both drop out, so corrections show at once). Weekly charges and rolls are non-cash and never counted."""
        out = {"rent": 0.0, "cm": 0.0, "loc": 0.0}
        for x in await card_rows(f, t, {"voided": {"$ne": True}, "void_of": None}, None,
                                 {"_id": 0, "type": 1, "bucket": 1, "amount": 1, "direction": 1, "reference_id": 1, "created_at": 1}):
            if str(x.get("type") or "").startswith("archive_") or x.get("type") == "fee":
                continue
            b = x.get("ledger_bucket") or x.get("bucket")
            k = "rent" if b == "escrow" or (x.get("category") == "rent" and x["direction"] == "credit") else "cm" if b == "program_fee" else "loc" if b == "loan" else None
            if not k or (k == "loc" and x.get("type") not in ("loan_repaid", "correction")):  # LOC: only real repayments, never balance adjustments
                continue
            if x["direction"] == "credit":
                out[k] += x["amount"]
            elif x.get("type") == "correction":
                out[k] -= x["amount"]
        return {k: _r(v) for k, v in out.items()}

    FLOW.update(card_rows=card_rows, summary=summary, totals=totals, collected=collected)

    @r.get("/months")
    async def months(user=Depends(get_user)):
        sup(user)
        first = await T.find_one(LIVE, {"_id": 0, "created_at": 1}, sort=[("created_at", 1)])
        start = date.fromisoformat((first or {"created_at": date.today().isoformat()})["created_at"][:10]).replace(day=1)
        out, d, today = [], start, date.today().replace(day=1)
        while d <= today:
            out.append(d.strftime("%Y-%m"))
            d = (d + timedelta(days=32)).replace(day=1)
        weeks, w = [], friday(start)
        while w <= friday(date.today()):
            weeks.append(w.isoformat())
            w += timedelta(days=7)
        return {"months": out, "weeks": weeks}

    @r.get("")
    async def overview(month: Optional[str] = None, week: Optional[str] = None, start: Optional[str] = None, end: Optional[str] = None, user=Depends(get_user)):
        sup(user)
        if start and end:
            f, t, label, pf, pt = custom_period(start, end)
        elif month == "all":
            f, t, label, *_ = period(month, week)
            pf = pt = (date.fromisoformat(f) - timedelta(days=1)).isoformat()
        else:
            f, t, label, pm, pw = period(month, week)
            pf, pt, *_ = period(pm, pw)
        recv = await received_map(db)
        agg, pagg = await month_cats(f, t, recv), await month_cats(pf, pt, recv)
        held, pheld = await held_at(t), await held_at(pt)
        cats = [{"key": k, "label": lbl, "in_label": il, "out_label": ol, "hint": h, "in": _r(agg[k]["in"]), "out": _r(agg[k]["out"]),
                 "net": _r(agg[k]["in"] - agg[k]["out"]), "count": agg[k]["count"]} for k, lbl, il, ol, h in CATS]
        fr = await category_rows("fronted", f, t)
        for c in cats:
            if c["key"] == "fronted":
                c.update({"in": _r(sum(x["amount"] for x in fr)), "out": 0, "net": _r(sum(x["amount"] for x in fr)), "count": len(fr)})
        from .statements import locked  # noqa: PLC0415
        stmt = next(({"id": x["id"], "month": x["header"]["month"]} for x in await locked(db) if x["header"]["period_start"] <= t and x["header"]["period_end"] >= f), None)
        hsum = lambda h: _r(sum(h.get(b, 0) for b in HELD))  # noqa: E731
        residents_active = await active_residents_with_activity(db, f, t)
        from .vendor_checks import waiting_summary  # noqa: PLC0415
        return {"waiting": await waiting_summary(db), "residents_active": residents_active, "month": month, "week": week and t, "kind": "range" if start and end else "week" if week else "all" if month == "all" else "month", "label": label, "date_from": f, "date_to": t, "categories": cats,
                "summary": {**summary(agg), "held": hsum(held), "loans_out": _r(-held.get("loan", 0)), "held_by_bucket": {b: held.get(b, 0) for b in HELD}},
                "previous": {**summary(pagg), "held": hsum(pheld), "loans_out": _r(-pheld.get("loan", 0))},
                "attention": len(await attention_items(f, t)),
                "internal": internal(agg), "statement": stmt}

    def _pretty(o: dict) -> dict:
        k, lb = o["kind"], o["label"]
        o["label"] = "All time" if k == "all" else f"Week ending {_nice(o['date_to'])}" if k == "week" else datetime.strptime(o["date_from"][:7], "%Y-%m").strftime("%B %Y") if k == "month" else lb
        return o

    @r.get("/statement-pdf")
    async def statement_pdf(month: Optional[str] = None, week: Optional[str] = None, ai: bool = True, user=Depends(get_user)):
        """Financial Statement PDF for a bank, lender or investor: this month / week / all time vs the one before, totals only."""
        from fastapi.responses import Response  # noqa: PLC0415
        from . import statement_pdf as sp  # noqa: PLC0415
        from .ministry_card import summary as card_summary  # noqa: PLC0415
        from .spend_report import _BUDGETS_NONE, gather, summarize  # noqa: PLC0415
        sup(user)
        ov = _pretty(await overview(month=month, week=week, start=None, end=None, user=user))
        _, _, _, pm, pw = period(month, week)
        pov = _pretty(await overview(month=pm, week=pw, start=None, end=None, user=user)) if (pm or pw) else None
        org = summarize(await gather(db, ov["date_from"], ov["date_to"]), ov["date_from"], ov["date_to"], _BUDGETS_NONE)
        porg = summarize(await gather(db, pov["date_from"], pov["date_to"]), pov["date_from"], pov["date_to"], _BUDGETS_NONE) if pov else None
        cash, card = await sp.cash_at(db, ov["date_to"]), await card_summary(db)

        async def earned(o):
            if not o:
                return None
            q = {"status": "verified", "archived": {"$ne": True}, "pay_period_end": {"$gte": o["date_from"], "$lte": o["date_to"] + "T23:59:59"}}
            return _r(sum([p.get("gross_amount") or 0 async for p in db[C["paychecks"]].find(q, {"_id": 0, "gross_amount": 1})]))
        ov["earned"] = await earned(ov)
        if pov:
            pov["earned"] = await earned(pov)
        from .statements import locked as _locked  # noqa: PLC0415
        lk = await _locked(db)

        def cm_alloc(o):  # PACT Fee paid out of residents' accounts on the old portal (statement 'cm allocation' lines)
            return _r(sum(x["amount"] for st in lk for x in st["lines"] if not x.get("removed") and "cm allocation" in (x.get("category") or "").lower()
                          and o["date_from"] <= (x.get("date_moved") or x.get("date_earned") or "") <= o["date_to"]))
        for o in filter(None, (ov, pov)):
            o["internal"] = [{**x, "amount": _r(x["amount"] + cm_alloc(o))} if x["key"] == "cm" else x for x in o["internal"]]
            # Rent held in trust = all rent withheld from pay to date − all landlord rent checks to date (the raw escrow bucket also carries
            # historical 'rent share repair' corrections and weekly charges, so it overstates what TEA actually holds)
            a = await month_cats("2000-01-01", o["date_to"], await received_map(db))
            hb = o["summary"].get("held_by_bucket") or {}
            rent_held = _r(a["rent"]["in"] - a["rent"]["out"])
            o["summary"] = {**o["summary"], "held_by_bucket": {"savings": hb.get("savings", 0), "escrow": rent_held},
                            "held": _r(hb.get("savings", 0) + rent_held), "cash_in_hand": hb.get("checking", 0)}
        first = await db[sp.REG].find_one({"archived": {"$ne": True}}, {"_id": 0, "date": 1}, sort=[("date", 1)])
        org_start = (first or {}).get("date")
        notes = ""
        if ai:
            facts = {"period": ov["label"], "previous_period": pov and pov["label"], "org_registers_start": org_start, "org": {k: org[k] for k in ("money_in", "money_out", "net", "income")},
                     "org_expenses": [[c["category"], c["spent"]] for c in org["categories"]][:12], "org_previous": porg and {k: porg[k] for k in ("money_in", "money_out", "net")},
                     "program": ov["summary"] | {"residents_served": ov.get("residents_active"), "wages_earned_verified_paychecks": ov.get("earned"), "employer_pay_received": ov["summary"]["in"],
                                                 "rent_collected": sp._int(ov, "rent"), "pact_fee_case_management_collected": sp._int(ov, "cm")},
                     "program_previous": pov and pov["summary"] | {"residents_served": pov.get("residents_active"), "wages_earned_verified_paychecks": pov.get("earned")},
                     "cash_accounts": cash, "ministry_card_owed": card.get("owed")}
            try:
                notes = await sp.summary_text(facts)
            except Exception:  # noqa: BLE001
                notes = ""
        body = sp.build(ov, pov, org, porg, cash, card, notes, user.get("name") or user.get("email") or "TEA", org_start)
        tag = ov["label"].replace(" ", "_").replace(",", "")
        return Response(body, media_type="application/pdf", headers={"Content-Disposition": f'attachment; filename="TEA_Financial_Statement_{tag}.pdf"'})

    async def rows_view(rows: list) -> list:
        nm = await names([x["resident_id"] for x in rows])
        return [{**x, "category": cat_of(x), "resident_name": nm.get(x["resident_id"], {}).get("name", "—"), "type_label": SHORT.get(x["type"], x["type"])} for x in rows]

    @r.get("/category/{key}")
    async def category(key: str, month: Optional[str] = None, week: Optional[str] = None, start: Optional[str] = None, end: Optional[str] = None, user=Depends(get_user)):
        sup(user)
        if key not in CAT_KEYS:
            raise HTTPException(status_code=404, detail="Unknown category")
        f, t, *_ = custom_period(start, end) if start and end else period(month, week)
        rows = await category_rows(key, f, t)
        out = {"category": key, "parts": [{"key": k, "label": lbl, "limit": lim} for k, lbl, _, lim in PARTS.get(key, [])],
               "month": month, "week": week and t, "transactions": rows}
        if key == "paychecks":  # read-only, one batched lookup of each resident's current status
            ids = list({x.get("resident_id") for x in rows if x.get("resident_id")})
            found = {x["id"]: x.get("status") async for x in db[RESIDENTS].find({"id": {"$in": ids}}, {"_id": 0, "id": 1, "status": 1})}
            out["resident_status"] = {i: ("none" if i not in found else "active" if found[i] == "active" else "archived") for i in ids}
        return out

    async def category_rows(key: str, f: str, t: str) -> list:
        if key == "fronted":  # money handed to residents (payout / cash in hand) on paychecks whose employer invoice isn't paid yet
            rows = [x for x in await card_rows(f, t, {}, await received_map(db)) if not x.get("voided") and not x.get("void_of") and (
                (x["category"] == "payouts" and x["direction"] == "debit") or ((x.get("ledger_bucket") or x.get("bucket")) == "checking" and x["direction"] == "credit"
                                                                              and x.get("type") in ("paycheck_split", "payout", "deposit")))]
            pcs, by_ref, stmt_ref, gross = await pay_sources(rows)
            out = []
            for x in rows:
                pc = pcs.get(x.get("reference_id")) or by_ref.get(stmt_ref.get(x["id"]) or "")
                x["pay_status"], x["pay_status_label"] = pay_status(pc, gross.get(stmt_ref.get(x["id"]) or ""), invs)
                if x["pay_status"] == "waiting":
                    x.update(direction="credit", origin=origin_of(x, pc), type_label=f"Fronted · {x.get('type_label') or x.get('type')}")
                    out.append(x)
            return sorted(out, key=lambda x: x["effective_date"], reverse=True)
        flt = {}
        if key == "archive":
            flt["type"] = {"$regex": "^archive_"}
        else:
            flt["bucket"] = {"$in": [b for b, c in BUCKET_CAT.items() if c == key]}
            flt["type"] = {"$not": {"$regex": "^(archive_|assessment)"}}
        recv = await received_map(db)
        # Rent escrow also lists the statement's rent-withheld lines (locked or not); they stay on the Rent card too
        rows = [x for x in await card_rows(f, t, flt, recv) if x["category"] == key or (key == "accounts" and x.get("from_statement") and x.get("type") in ("rent", "landlord"))
                or (key == "life_llc" and x.get("ledger_bucket") == "life_llc")]
        if key == "paychecks":
            for x in rows:
                x["vendor_status"] = "waiting" if x.get("reference_id") in recv.waiting else "received"
        led = await rows_view([x for x in rows if not x.get("from_statement") and not x.get("from_vendor")])
        rows = sorted(led + [x for x in rows if x.get("from_statement") or x.get("from_vendor")], key=lambda x: (x["effective_date"], x["created_at"]), reverse=True)
        if key in PARTS:
            pcs, by_ref, stmt_ref, gross = await pay_sources(rows)
            for x in rows:
                pc = pcs.get(x.get("reference_id")) or by_ref.get(stmt_ref.get(x["id"]) or "")
                x["pay_status"], x["pay_status_label"] = pay_status(pc, gross.get(stmt_ref.get(x["id"]) or ""), invs)
                if pc and pc.get("pay_period_end"):
                    x["pay_period_end"] = pc["pay_period_end"]
                elif x.get("from_statement") and x.get("earned_date"):
                    x["pay_period_end"] = x["earned_date"]
                if x.get("from_statement") or pc:
                    x["origin"] = origin_of(x, pc)
            tag_parts(key, rows)
        for x in rows:
            if x.get("type") == "life_llc_margin":
                x["resident_name"] = (x.get("description") or "").split(" · ")[2] if (x.get("description") or "").count(" · ") >= 2 else "LIFE LLC"
        return rows

    FLOW["category_rows"] = category_rows

    async def pay_sources(rows: list) -> tuple:
        """Paychecks behind rent / CM rows (ledger rows by reference id, statement rows by their #reference) and each statement
        paycheck's employer-payment line, so the card can say whether the money behind it was paid or is still waiting."""
        from .statements import COLL as STMTS, _refs  # noqa: PLC0415
        pcs, by_ref = {}, {}
        async for p in db[C["paychecks"]].find({}, {"_id": 0, "id": 1, "employer": 1, "invoice_id": 1, "pay_period_end": 1, "self_reported_by": 1, "vendor_status": 1,
                                                     "vendor_received_at": 1, "vendor_check_id": 1, "statement_ref": 1, "legacy": 1, "archived": 1}):
            pcs[p["id"]] = p
            for ref in _refs(p["id"], (p.get("legacy") or {}).get("source_id"), (p.get("legacy") or {}).get("id")) | ({p["statement_ref"].upper()} if p.get("statement_ref") else set()):
                if not p.get("archived") or ref not in by_ref:
                    by_ref[ref] = p
        stmt_ref, gross = {}, {}
        sids = {x["statement_id"] for x in rows if x.get("statement_id")}
        async for st in db[STMTS].find({"status": "ready", "archived": {"$ne": True}}, {"_id": 0, "id": 1, "lines.n": 1, "lines.kind": 1, "lines.reference": 1, "lines.status": 1, "lines.section": 1, "lines.removed": 1}):
            ln = {y["n"]: y for y in st["lines"]}
            for y in st["lines"]:
                if y["kind"] in ("gross", "payout") and y.get("reference") and not y.get("removed") and (y["kind"] == "gross" or y["reference"].upper() not in gross):
                    gross[y["reference"].upper()] = y
            for x in rows if st["id"] in sids else []:
                if x.get("statement_id") == st["id"]:
                    y = ln.get(int(x["id"].rsplit(":", 1)[1])) if x["id"].startswith("stmt:") else None
                    if y and y.get("reference"):
                        stmt_ref[x["id"]] = y["reference"].upper()
        ids = [p["invoice_id"] for p in pcs.values() if p.get("invoice_id")]
        invs.clear()
        invs.update({i["id"]: i async for i in db[C["invoices"]].find({"id": {"$in": ids}}, {"_id": 0, "id": 1, "status": 1, "invoice_number": 1, "paid_at": 1})})
        return pcs, by_ref, stmt_ref, gross

    invs = {}

    async def txn_or_404(tid: str) -> dict:
        t = await T.find_one({"id": tid}, {"_id": 0})
        if not t:
            raise HTTPException(status_code=404, detail="Transaction not found")
        return t

    @r.get("/txn/{tid}")
    async def txn_detail(tid: str, user=Depends(get_user)):
        sup(user)
        t = await txn_or_404(tid)
        source = None
        if t.get("reference_id"):
            for coll, label in SOURCES:
                doc = await db[C[coll]].find_one({"id": t["reference_id"]}, {"_id": 0, "history": 0, "legacy": 0})
                if doc:
                    keep = ("status", "gross_amount", "amount", "amount_due", "employer", "pay_period_start", "pay_period_end", "period_start", "period_end",
                            "penalty_type", "fee_type", "notes", "description", "reason", "split", "issued_at", "created_at", "invoice_number", "total_amount")
                    source = {"collection": coll, "label": label, "id": doc["id"], **{k: doc[k] for k in keep if doc.get(k) not in (None, "", {})}}
                    break
        ids = {x for x in (t.get("original_txn_id"), t.get("void_of"), t.get("voided_by_txn"), t.get("corrected_from"), t.get("moved_from")) if x}
        related = await T.find({"$or": [{"id": {"$in": list(ids)}}, {"original_txn_id": tid}, {"void_of": tid}, {"corrected_from": tid}, {"moved_from": tid},
                                        *([{"reference_id": t["reference_id"]}] if t.get("reference_id") else [])], "id": {"$ne": tid}}, {"_id": 0}).sort("created_at", 1).to_list(200)
        res = await db[RESIDENTS].find_one({"id": t["resident_id"]}, {"_id": 0, "id": 1, "first_name": 1, "last_name": 1, "status": 1})
        return {"transaction": (await rows_view([t]))[0], "resident": res, "source": source, "related": await rows_view(related),
                "can_fix": not t.get("voided") and not t.get("void_of") and not t.get("excluded_from_balance") and not t["type"].startswith("archive_"),
                "types": TYPES, "buckets": list(BUCKETS)}

    async def fixable(tid: str, reason: str) -> tuple:
        t = await txn_or_404(tid)
        reason = (reason or "").strip()
        if len(reason) < 3:
            raise HTTPException(status_code=422, detail="Write a short reason for this fix")
        if t.get("voided"):
            raise HTTPException(status_code=409, detail="This row is already voided")
        if t.get("void_of"):
            raise HTTPException(status_code=409, detail="This is a reversal entry. Open the original entry to fix it")
        if t.get("excluded_from_balance") or t["type"].startswith("archive_"):
            raise HTTPException(status_code=409, detail="This row is a mirror or archive move and can't be fixed here")
        return t, reason

    @r.post("/txn/{tid}/void")
    async def void(tid: str, body: ReasonIn, user=Depends(get_user)):
        sup(user)
        t, reason = await fixable(tid, body.reason)
        row = await reverse_row(db, user, t, reason, f"Void · {t.get('description') or t['type']}")
        return {"ok": True, "reversal": row}

    @r.post("/txn/{tid}/fix")
    async def fix(tid: str, body: FixIn, user=Depends(get_user)):
        sup(user)
        t, reason = await fixable(tid, body.reason)
        amount = round(body.amount, 2) if body.amount is not None else t["amount"]
        typ, bucket = body.type or t["type"], body.bucket or t["bucket"]
        if amount <= 0:
            raise HTTPException(status_code=422, detail="Amount must be more than $0")
        if typ not in TYPES or typ.startswith("archive_") or typ == "correction":
            raise HTTPException(status_code=422, detail="Pick a valid category type")
        if bucket not in BUCKETS:
            raise HTTPException(status_code=422, detail="Pick a valid bucket")
        home = _TYPE_HOME.get(typ)
        if home and body.bucket is None:
            bucket = home
        if home and bucket != home:
            raise HTTPException(status_code=422, detail=f"{TYPES[typ]} entries belong in the {home.replace('_', ' ')} bucket")
        if (amount, typ, bucket) == (t["amount"], t["type"], t["bucket"]):
            raise HTTPException(status_code=422, detail="Nothing changed")
        rev = await reverse_row(db, user, t, reason, f"Fix · reversing {t.get('description') or t['type']}")
        new = await post_row(db, user, resident_id=t["resident_id"], type=typ, bucket=bucket, amount=amount, direction=t["direction"],
                             description=t.get("description") or "", reference_id=t.get("reference_id"), reference_type=t.get("reference_type"),
                             reason=reason, corrected_from=t["id"], **({"staff_id": t["staff_id"]} if t.get("staff_id") else {}))
        return {"ok": True, "reversal": rev, "replacement": new}

    @r.post("/txn/{tid}/move")
    async def move(tid: str, body: MoveIn, user=Depends(get_user)):
        sup(user)
        t, reason = await fixable(tid, body.reason)
        if body.resident_id == t["resident_id"]:
            raise HTTPException(status_code=422, detail="That's the same resident")
        to = await resident_or_404(db, body.resident_id)
        if to.get("status") == "archived":
            raise HTTPException(status_code=422, detail="That resident is archived. Unarchive them first or pick another resident")
        rev = await reverse_row(db, user, t, reason, f"Moved to {to['first_name']} {to['last_name']} · {t.get('description') or t['type']}")
        new = await post_row(db, user, resident_id=to["id"], type=t["type"], bucket=t["bucket"], amount=t["amount"], direction=t["direction"],
                             description=t.get("description") or "", reference_id=t.get("reference_id"), reference_type=t.get("reference_type"),
                             reason=reason, moved_from=t["id"], **({"staff_id": t["staff_id"]} if t.get("staff_id") else {}))
        return {"ok": True, "reversal": rev, "replacement": new}

    # ── Needs attention ──
    async def attention_items(f: str, t: str) -> list:
        items = []
        rows = await rows_in(f, t, {"voided": {"$ne": True}, "void_of": None, "type": {"$nin": ["correction", "assessment", "assessment_roll", "life_llc_margin"]}})
        nm = await names([x["resident_id"] for x in rows])
        groups = defaultdict(list)
        for x in rows:
            groups[(x["resident_id"], x["type"], x["bucket"], x["direction"], x["amount"], x["created_at"][:10])].append(x)
        for k, g in groups.items():
            if len(g) > 1:
                items.append({"key": "dup:" + ",".join(sorted(x["id"] for x in g)), "kind": "duplicate", "title": f"Possible duplicate · {len(g)}× ${k[4]:,.2f}",
                              "detail": f"{TYPES.get(k[1], k[1])} on {k[5]} · {g[0].get('description') or ''}".strip(" ·"), "amount": k[4],
                              "resident_id": k[0], "resident_name": nm.get(k[0], {}).get("name", "—"), "txn_ids": [x["id"] for x in g]})
        for x in rows:
            info = nm.get(x["resident_id"], {})
            if info.get("status") == "archived" and not x["type"].startswith("archive_") and (not info.get("archived_at") or x["created_at"] > info["archived_at"]):
                items.append({"key": f"arch:{x['id']}", "kind": "archived", "title": f"Money on an archived resident · ${x['amount']:,.2f}",
                              "detail": f"{TYPES.get(x['type'], x['type'])} · {x.get('description') or ''} · posted {x['created_at'][:10]}", "amount": x["amount"],
                              "resident_id": x["resident_id"], "resident_name": info.get("name", "—"), "txn_ids": [x["id"]]})
        bal = defaultdict(float)
        async for g in T.aggregate([{"$match": {**LIVE, "bucket": {"$in": list(HELD)}, "created_at": {"$lte": f"{t}T23:59:59.999999+00:00"}}},
                                    {"$group": {"_id": {"r": "$resident_id", "b": "$bucket"}, "s": {"$sum": {"$cond": [{"$eq": ["$direction", "credit"]}, "$amount", {"$multiply": ["$amount", -1]}]}}}}]):
            if g["s"] < -0.005:
                bal[(g["_id"]["r"], g["_id"]["b"])] = g["s"]
        nb = await names([k[0] for k in bal])
        for (rid, b), v in bal.items():
            recent = [x["id"] async for x in T.find({**LIVE, "resident_id": rid, "bucket": b, "created_at": {"$lte": f"{t}T23:59:59.999999+00:00"}}, {"_id": 0, "id": 1}).sort("created_at", -1).limit(6)]
            items.append({"key": f"neg:{rid}:{b}:{t}", "kind": "negative", "title": f"Balance below $0 · {b} {v:,.2f}", "detail": f"{b.title()} balance is negative at the end of this period ({t})",
                          "amount": _r(v), "resident_id": rid, "resident_name": nb.get(rid, {}).get("name", "—"), "bucket": b, "txn_ids": recent})
        async for p in db[C["paychecks"]].find({"status": {"$ne": "voided"}, "archived": {"$ne": True}, "legacy_import": {"$ne": True}, "pay_period_end": {"$gte": f, "$lte": t}}, {"_id": 0}):
            s = sum((p.get("split") or {}).values())
            if abs(s - p["gross_amount"]) > 0.01:
                items.append({"key": f"split:{p['id']}", "kind": "split", "title": f"Paycheck split doesn't add up · ${s:,.2f} of ${p['gross_amount']:,.2f}",
                              "detail": f"{p.get('employer') or 'Paycheck'} · week ending {p['pay_period_end']}", "amount": _r(p["gross_amount"] - s),
                              "resident_id": p["resident_id"], "resident_name": (await names([p["resident_id"]])).get(p["resident_id"], {}).get("name", "—"),
                              "source": {"collection": "paychecks", "id": p["id"]}})
        async for x in db.fin_pc_placement.find({"status": "unclear"}, {"_id": 0}):
            items.append({"key": f"place:{x['row_id']}", "kind": "placement", "title": f"Paycheck placement unclear · ${x['amount']:,.2f} {'rent' if x['kind'] == 'rent' else 'CM'}",
                          "detail": f"Statement line posted week ending {x['from_week']}{' · #' + x['reference'] if x.get('reference') else ''} · fix it with me on the resident's week board → Paycheck placement",
                          "amount": x["amount"], "resident_id": x["resident_id"], "resident_name": (await names([x["resident_id"]])).get(x["resident_id"], {}).get("name", "—"),
                          "source": {"collection": "pc_placement", "id": x["row_id"]}})
        chs = await clearinghouse_enrich(db, await db[C["clearinghouse"]].find({"status": {"$ne": "voided"}, "period_start": {"$lte": t}, "period_end": {"$gte": f}}, {"_id": 0}).to_list(500))
        for c in chs:
            if abs(c.get("total_variance") or 0) > 0.005:
                items.append({"key": f"ch:{c['id']}", "kind": "clearinghouse", "title": f"Clearinghouse mismatch · {c['total_variance']:+,.2f}",
                              "detail": f"{c.get('label') or 'Period'} · expected ${c['total_expected']:,.2f}, received ${c['total_received']:,.2f}",
                              "amount": c["total_variance"], "source": {"collection": "clearinghouse", "id": c["id"]}})
        for coll, ref, ttype, label in (("program_fees", "program_fee", "fee", "Program fee"),):
            recs = await db[C[coll]].find({"period_start": {"$lte": t}, "period_end": {"$gte": f}, "archived": {"$ne": True}}, {"_id": 0}).to_list(20000)
            paid = await paid_map(db, ref, ttype, [x["id"] for x in recs])
            over = [x for x in (obligation_derive(x, paid.get(x["id"], 0.0)) for x in recs) if x["status"] == "overdue"]
            no = await names([x["resident_id"] for x in over])
            items += [{"key": f"od:{coll}:{x['id']}", "kind": "overdue", "title": f"{label} overdue · ${x['balance_due']:,.2f}", "detail": f"Period {x['period_start']} → {x['period_end']}",
                       "amount": x["balance_due"], "resident_id": x["resident_id"], "resident_name": no.get(x["resident_id"], {}).get("name", "—"),
                       "source": {"collection": coll, "id": x["id"]}} for x in over]
        today = date.today()
        async for i in db[C["invoices"]].find({"status": {"$in": ["submitted", "approved"]}, "archived": {"$ne": True}, "invoice_date": {"$lte": t}}, {"_id": 0}):
            days = (today - date.fromisoformat((i.get("submitted_at") or i["invoice_date"])[:10])).days
            if days > 30:
                items.append({"key": f"inv:{i['id']}", "kind": "overdue", "title": f"Invoice {i['invoice_number']} unpaid {days} days",
                              "detail": f"Balance due ${i['total_amount'] - i['paid_amount']:,.2f}", "amount": _r(i["total_amount"] - i["paid_amount"]),
                              "source": {"collection": "invoices", "id": i["id"]}})
        reviewed = set(await db.fin_flow_reviews.distinct("key", {"key": {"$in": [x["key"] for x in items]}}))
        return [x for x in items if x["key"] not in reviewed]

    @r.get("/attention")
    async def attention(month: Optional[str] = None, week: Optional[str] = None, user=Depends(get_user)):
        sup(user)
        f, t, *_ = period(month, week)
        items = await attention_items(f, t)
        async for c in db.fin_vendor_checks.find({"status": "recorded", "variance": {"$nin": [0, 0.0, None]}, "check_date": {"$gte": f, "$lte": t}}, {"_id": 0}):
            items.append({"key": f"vc:{c['id']}", "kind": "vendor_variance", "title": f"Vendor check difference · ${c['variance']:,.2f}", "amount": c["variance"],
                          "detail": f"{c['employer']} check ${c['amount']:,.2f} on {c['check_date']} vs paychecks ${c['selected_total']:,.2f} · {c.get('note') or ''}".strip(" ·")})
        seen = set(await db.fin_flow_reviews.distinct("key", {"key": {"$regex": "^vc:"}}))
        items = [x for x in items if x["key"] not in seen]
        order = {"placement": 1, "duplicate": 0, "split": 1, "negative": 2, "archived": 3, "clearinghouse": 4, "overdue": 5, "vendor_variance": 6}
        return {"month": month, "week": week and t, "items": sorted(items, key=lambda x: (order[x["kind"]], -abs(x.get("amount") or 0)))}

    @r.post("/review")
    async def review(body: ReviewIn, user=Depends(get_user)):
        sup(user)
        await db.fin_flow_reviews.update_one({"key": body.key}, {"$set": {"key": body.key, "note": body.note.strip(), "by": actor(user), "at": now()}}, upsert=True)
        return {"ok": True}

    async def void_row(tid: str, reason: str, user: dict) -> dict:
        t, reason = await fixable(tid, reason)
        return await reverse_row(db, user, t, reason, f"Void · {t.get('description') or t['type']}")

    FLOW.update(attention_items=attention_items, void_row=void_row)

    return r
