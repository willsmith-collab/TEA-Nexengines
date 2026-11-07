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
                                                "type": {"$in": ["withdrawal", "savings_withdrawal", "loan_taken", "loan_repaid"]}},
                                               {"_id": 0, "type": 1, "bucket": 1, "amount": 1, "direction": 1, "reference_type": 1}):
        sign = 1 if t["direction"] == "debit" else -1
        if t["type"] == "withdrawal" and t["bucket"] == "checking":
            out["cash"] += sign * t["amount"]
        elif t["type"] == "savings_withdrawal" and t["bucket"] == "savings":
            out["savings"] += sign * t["amount"]
        elif t["bucket"] == "loan" and t.get("reference_type") in BORROW_REFS:
            if t["type"] == "loan_taken":
                out["borrowed"] += t["amount"] if t["direction"] == "debit" else -t["amount"]
            else:
                out["repaid"] += t["amount"] if t["direction"] == "credit" else -t["amount"]
    res = await db[RESIDENTS].find_one({"id": rid}, {"_id": 0, "intake_date": 1, "created_at": 1, "status": 1, "archived_at": 1}) or {}
    from .pay_source import ET  # noqa: PLC0415
    today = datetime.now(ET).date()
    until = min(today, date.fromisoformat(res["archived_at"][:10])) if res.get("status") == "archived" and res.get("archived_at") else today
    stay = weeks(move_in(res, today), friday(until)) if res else []
    gaps = [max(0.0, RENT + CM - per_week.get(w, 0.0)) for w in stay]
    short = sum(gaps)
    owed = max(0.0, short + out["borrowed"] - out["repaid"] - tot["loan"])
    r2 = lambda v: round(v, 2)  # noqa: E731
    return {"checking": r2(tot["checking"] - out["cash"]), "savings": r2(tot["savings"] - out["savings"]), "escrow": r2(tot["rent"]),
            "program_fee": r2(tot["case_management"]), "loan": r2(-owed), "line_of_credit": r2(owed),
            "detail": {"paychecks": len(pcs), "stay_weeks": len(stay), "uncovered_weeks": sum(1 for g in gaps if g > 0.005), "uncovered": r2(short), "borrowed": r2(out["borrowed"]),
                       "repaid": r2(out["repaid"] + tot["loan"]), "withdrawn_cash": r2(out["cash"]), "withdrawn_savings": r2(out["savings"])}}
