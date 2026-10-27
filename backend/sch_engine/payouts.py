"""Case-management bookings → case_session_payouts: exactly one row per (event, resident), keyed so re-saves and reschedules never pay twice.
A resident removed from the event (or the event cancelled) gets a counter-row; rows are never edited or deleted."""
import uuid
from datetime import datetime, timezone
from zoneinfo import ZoneInfo

ET = ZoneInfo("America/New_York")

PAY_TYPES = {"case_management"}
SOURCE, REVERSAL = "sch_case_session", "sch_case_session_reversal"


async def sync_payouts(db, ev: dict, user: dict) -> None:
    from finance import CASE_SESSION_AGENCY_ID, CASE_SESSION_AMOUNT, CASE_SESSION_RESIDENT_SHARE  # noqa: PLC0415
    from test_accounts import test_ids  # noqa: PLC0415
    want = set(ev.get("assigned_resident_ids") or []) - test_ids() if ev.get("event_type") in PAY_TYPES and ev.get("status") != "cancelled" else set()
    rows = await db.case_session_payouts.find({"session_id": ev["id"], "source": {"$in": [SOURCE, REVERSAL]}}, {"_id": 0}).to_list(500)
    reversed_ids = {x.get("reversal_of") for x in rows if x["source"] == REVERSAL}
    live = {x["resident_id"]: x for x in rows if x["source"] == SOURCE and x["id"] not in reversed_ids}
    ts = datetime.now(timezone.utc)
    when = datetime.fromisoformat(str(ev.get("start_time") or ts.isoformat()).replace("Z", "+00:00")).astimezone(ET)
    iso = when.isocalendar()
    nth = {}
    for x in rows:
        if x["source"] == SOURCE:
            nth[x["resident_id"]] = nth.get(x["resident_id"], 0) + 1
    base = {"session_id": ev["id"], "session_date": ev.get("start_time"), "week_key": f"{iso[0]}-W{iso[1]:02d}", "case_manager_id": user.get("id"),
            "case_manager_name": user.get("name"), "case_manager_role": user.get("role"), "agency_id": CASE_SESSION_AGENCY_ID,
            "agency_fallback_applied": False, "status": "pending", "created_at": ts.isoformat(), "updated_at": ts.isoformat(), "deleted_at": None, "is_backfill": False}
    new = [{**base, "id": str(uuid.uuid4()), "resident_id": rid, "source": SOURCE, "payout_key": f"{ev['id']}:{rid}" + (f":{nth[rid]}" if nth.get(rid) else ""), "amount": CASE_SESSION_AMOUNT,
            "amount_resident": CASE_SESSION_RESIDENT_SHARE, "amount_tea": round(CASE_SESSION_AMOUNT - CASE_SESSION_RESIDENT_SHARE, 2)}
           for rid in sorted(want - set(live))]
    rev = [{**base, "id": str(uuid.uuid4()), "resident_id": rid, "source": REVERSAL, "reversal_of": live[rid]["id"], "payout_key": f"{ev['id']}:{rid}:rev:{live[rid]['id']}",
            "amount": -live[rid]["amount"], "amount_resident": -(live[rid].get("amount_resident") or 0), "amount_tea": -(live[rid].get("amount_tea") or 0)}
           for rid in sorted(set(live) - want)]
    for d in new + rev:
        await db.case_session_payouts.update_one({"payout_key": d["payout_key"]}, {"$setOnInsert": d}, upsert=True)


async def startup(db) -> None:
    await db.case_session_payouts.create_index("payout_key", unique=True, partialFilterExpression={"payout_key": {"$type": "string"}})
