"""The 5 money boxes, worked out from approved paychecks only.
Rent / PACT Fee = total paid from paychecks. Savings / Cash in Hand = paychecks minus withdrawals.
Line of Credit owed = each stay week paychecks didn't fully cover ($175 + $125) + money borrowed or paid on the resident's behalf − repayments."""
from collections import defaultdict
from datetime import date, datetime

from .common import C, RESIDENTS

BORROW_REFS = {None, "", "resident_advance", "ministry_card", "penalty_to_loc", "sit_down_session", "staff_money_move", "manual"}


def _f(d) -> date | None:
    from .dues import friday  # noqa: PLC0415
    try:
        return friday(date.fromisoformat(str(d)[:10]))
    except (TypeError, ValueError):
        return None


async def outside_employment(db, rid: str) -> bool:
    """Paid by an outside employer (logs own paychecks), not through invoices TEA creates."""
    from .pay_source import PINS  # noqa: PLC0415
    pin = await db[PINS].find_one({"resident_id": rid}, {"_id": 0, "mode": 1})
    if pin and pin.get("mode") in ("invoiced", "self_logs"):
        return pin["mode"] == "self_logs"
    return not await db[C["invoice_lines"]].find_one({"resident_id": rid}, {"_id": 1})


async def display_balances(rid: str, db) -> dict:
    """Ledger balances with the 5 resident boxes replaced by their paycheck-only figures."""
    from .common import derive_balances  # noqa: PLC0415
    b = await paycheck_boxes(db, rid)
    return {**await derive_balances(rid, db), **{k: b[k] for k in ("checking", "savings", "escrow", "program_fee", "loan")}}


async def paycheck_boxes(db, rid: str) -> dict:
    from .dues import CM, RENT, friday, move_in, weeks  # noqa: PLC0415
    pcs = await db[C["paychecks"]].find({"resident_id": rid, "status": "verified", "archived": {"$ne": True}},
                                        {"_id": 0, "split": 1, "pay_period_end": 1, "for_week": 1}).to_list(5000)
    tot, per_week = defaultdict(float), defaultdict(float)
    for p in pcs:
        s = p.get("split") or {}
        for k in ("rent", "case_management", "savings", "checking", "tithe", "loan"):
            tot[k] += s.get(k) or 0
        wk = _f(p.get("for_week") or p.get("pay_period_end"))
        if wk:
            per_week[wk] += (s.get("rent") or 0) + (s.get("case_management") or 0)
    out = defaultdict(float)
    async for t in db[C["transactions"]].find({"resident_id": rid, "voided": {"$ne": True}, "archived": {"$ne": True},
                                                "type": {"$in": ["withdrawal", "savings_withdrawal", "loan_taken", "loan_repaid", "transfer"]}},
                                               {"_id": 0, "type": 1, "bucket": 1, "amount": 1, "direction": 1, "reference_type": 1}):
        sign = 1 if t["direction"] == "debit" else -1
        if t["type"] == "transfer":
            if t.get("reference_type") == "staff_money_move" and t["bucket"] in ("checking", "savings"):  # staff moves out of / into Cash in Hand or Savings
                out["cash" if t["bucket"] == "checking" else "savings"] += sign * t["amount"]
        elif t["type"] == "withdrawal" and t["bucket"] == "checking":
            out["cash"] += sign * t["amount"]
        elif t["type"] == "savings_withdrawal" and t["bucket"] == "savings":
            out["savings"] += sign * t["amount"]
        elif t["bucket"] == "loan" and t.get("reference_type") in BORROW_REFS:
            if t["type"] == "loan_taken":
                out["borrowed"] += t["amount"] if t["direction"] == "debit" else -t["amount"]
            else:
                out["repaid"] += t["amount"] if t["direction"] == "credit" else -t["amount"]
    sav = 0.0  # Savings = every savings entry on the ledger (deposits, old-platform carry-over, paycheck savings, withdrawals): same as the week card
    async for t in db[C["transactions"]].find({"resident_id": rid, "bucket": "savings", "excluded_from_balance": {"$ne": True}}, {"_id": 0, "amount": 1, "direction": 1}):
        sav += t["amount"] if t["direction"] == "credit" else -t["amount"]
    res = await db[RESIDENTS].find_one({"id": rid}, {"_id": 0, "intake_date": 1, "created_at": 1, "status": 1, "archived_at": 1}) or {}
    from .pay_source import ET  # noqa: PLC0415
    today = datetime.now(ET).date()
    until = min(today, date.fromisoformat(res["archived_at"][:10])) if res.get("status") == "archived" and res.get("archived_at") else today
    stay = weeks(move_in(res, today), friday(until)) if res else []
    if stay and stay[-1] >= today and await outside_employment(db, rid):  # its paycheck isn't due until the work week ends
        stay = stay[:-1]
    from .dues import DEFER  # noqa: PLC0415
    off = {(d["week"], d["kind"]) async for d in db[DEFER].find({"resident_id": rid}, {"_id": 0, "week": 1, "kind": 1})}  # waived / deferred weeks
    charged = sum((0 if (w.isoformat(), "rent") in off else RENT) + (0 if (w.isoformat(), "cm") in off else CM) for w in stay)
    free = sum(1 for w in stay if (w.isoformat(), "rent") in off and (w.isoformat(), "cm") in off)
    short = max(0.0, charged - tot["rent"] - tot["case_management"])  # total charged for the stay − total Rent + PACT Fee paid by paychecks
    owed = max(0.0, short + out["borrowed"] - out["repaid"] - tot["loan"])
    r2 = lambda v: round(v, 2)  # noqa: E731
    return {"checking": r2(tot["checking"] - out["cash"]), "savings": r2(sav), "escrow": r2(tot["rent"]),
            "program_fee": r2(tot["case_management"]), "loan": r2(-owed), "line_of_credit": r2(owed),
            "detail": {"paychecks": len(pcs), "stay_weeks": len(stay), "waived_weeks": free, "charged": r2(charged), "paid_rent_cm": r2(tot["rent"] + tot["case_management"]), "uncovered": r2(short), "borrowed": r2(out["borrowed"]),
                       "repaid": r2(out["repaid"] + tot["loan"]), "withdrawn_cash": r2(out["cash"]), "withdrawn_savings": r2(out["savings"])}}
