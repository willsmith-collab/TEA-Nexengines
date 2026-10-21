"""Participant-state rollup, phase auto-advance and payout posting for the Pillar Engine."""
import math
from datetime import date, datetime, timezone

from finance import post_case_session_payout

from .common import C, PHASES, new_id, now
from .pillar_seed import PILLAR_IDS

MAX_WEEKS = 104


def program_clock(intake_date) -> tuple:
    try:
        start = date.fromisoformat(str(intake_date)[:10])
    except (TypeError, ValueError):
        start = datetime.now(timezone.utc).date()
    day = max((datetime.now(timezone.utc).date() - start).days + 1, 1)
    return start.isoformat(), day, min(math.ceil(day / 7), MAX_WEEKS)


async def recompute_state(db, resident: dict) -> dict:
    enrollment, day, expected = program_clock(resident.get("intake_date"))
    done = await db[C["pillar_assignments"]].find(
        {"resident_id": resident["id"], "archived": {"$ne": True}, "status": "staff_assessed"}, {"pillar_id": 1, "program_week": 1}).to_list(5000)
    progress = {}
    for pid in PILLAR_IDS:
        weeks = sorted({a["program_week"] for a in done if a["pillar_id"] == pid})
        progress[pid] = {"assessed": len(weeks), "last_week": weeks[-1] if weeks else 0,
                         "pct": round(len(weeks) / MAX_WEEKS * 100, 2)}
    total = sum(p["assessed"] for p in progress.values())
    state = {"resident_id": resident["id"], "enrollment_date": enrollment, "program_day_current": day,
             "expected_week": expected, "completion_pct": round(total / (MAX_WEEKS * len(PILLAR_IDS)) * 100, 2),
             "pace_status": "ON_TRACK" if min(p["last_week"] for p in progress.values()) >= expected - 1 else "BEHIND",
             "pillar_progress": progress, "updated_at": now()}
    await db[C["participant_state"]].update_one({"resident_id": resident["id"]}, {"$set": state}, upsert=True)
    return state


async def maybe_advance_phase(db, resident: dict, week: int, actor: dict) -> dict | None:
    assessed = await db[C["pillar_assignments"]].distinct(
        "pillar_id", {"resident_id": resident["id"], "archived": {"$ne": True}, "program_week": week, "status": "staff_assessed"})
    if set(assessed) != set(PILLAR_IDS):
        return None
    if await db[C["phase_history"]].find_one({"resident_id": resident["id"], "reason": "pillar_completion",
                                              "program_week": week}):
        return None
    cur = resident.get("current_phase") or "I"
    idx = PHASES.index(cur) if cur in PHASES else 0
    if idx >= len(PHASES) - 1:
        return None
    nxt, ts = PHASES[idx + 1], now()
    entry = {"id": new_id(), "resident_id": resident["id"], "from_phase": cur, "to_phase": nxt,
             "reason": "pillar_completion", "program_week": week, "changed_by": actor, "changed_at": ts,
             "created_at": ts}
    await db[C["phase_history"]].insert_one(dict(entry))
    await db[C["residents"]].update_one({"id": resident["id"]}, {"$set": {"current_phase": nxt, "updated_at": ts}})
    return entry


async def post_revenue(db, resident: dict, assignment: dict, staff: dict) -> list:
    cm = resident.get("case_manager") or {}
    return await post_case_session_payout(
        db, resident_id=resident["id"], homework_task_id=assignment["homework_task_id"],
        pillar_id=assignment["pillar_id"], program_week=assignment["program_week"],
        case_manager={"id": staff.get("id"), "name": cm.get("name") or staff.get("name"),
                      "role": staff.get("role")})
