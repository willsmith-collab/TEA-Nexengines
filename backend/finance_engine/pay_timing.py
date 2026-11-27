"""Pay timing per resident (owner, Nov 2026): 'same week' = the check they turn in pays this week's rent and cash;
'next week' = the check turned in this week pays NEXT week's rent, and Hand Out Cash is next week too.
A paycheck or invoice landing on the other week is blocked until the week is fixed."""
from datetime import date, datetime, timedelta
from typing import Optional

from fastapi import HTTPException

from .common import RESIDENTS
from .dues import friday

TIMINGS = {"this_week": "paid the same week they turn in their check", "next_week": "paid the following week"}


def turned_in(ts: Optional[str]) -> date:
    from .pay_source import ET  # noqa: PLC0415
    return datetime.fromisoformat(ts).astimezone(ET).date() if ts else datetime.now(ET).date()


def expected_week(timing: Optional[str], on: date) -> Optional[date]:
    """Week-ending Friday a check turned in on `on` must count toward (None = timing not set, nothing to check)."""
    if timing not in TIMINGS:
        return None
    return friday(on) + timedelta(days=7 if timing == "next_week" else 0)


def fmt(d: date) -> str:
    return d.strftime("%b %-d")


async def resident_timing(db, rid: str) -> tuple:
    r = await db[RESIDENTS].find_one({"id": rid}, {"_id": 0, "first_name": 1, "last_name": 1, "fin_pay_timing": 1}) or {}
    return r.get("fin_pay_timing"), f"{r.get('first_name', '')} {r.get('last_name', '')}".strip() or "This resident"


async def check_invoice_week(db, inv: dict, rid: str) -> None:
    """Logging the paycheck from an invoice: the invoice must pay the resident's right week."""
    from .selflog_undo import pay_week  # noqa: PLC0415
    timing, name = await resident_timing(db, rid)
    want = expected_week(timing, turned_in(inv.get("created_at")))
    got = pay_week(inv)
    if want and got and got != want:
        raise HTTPException(status_code=409, detail=f"Invoice {inv.get('invoice_number')} pays the week ending {fmt(got)}, but {name} is {TIMINGS[timing]}, "
                                                    f"so it has to be the week ending {fmt(want)}. Move the invoice to that week on the Paycheck board first.")


async def check_paycheck_week(db, rid: str, week: Optional[date]) -> None:
    """A paycheck logged by hand for this week or later must count toward the resident's right week (catch-ups for past weeks are left alone)."""
    timing, name = await resident_timing(db, rid)
    want = expected_week(timing, turned_in(None))
    if not want or not week or week < friday(turned_in(None)) or week == want:
        return
    raise HTTPException(status_code=409, detail=f"This paycheck counts toward the week ending {fmt(week)}, but {name} is {TIMINGS[timing]}, "
                                                f"so it has to count toward the week ending {fmt(want)}. Pick that week before saving.")
