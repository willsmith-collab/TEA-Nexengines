"""Pure scheduling logic: recurrence expansion and conflict/capacity evaluation (no FastAPI)."""
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

from .common import EVENT_TYPES, MAX_OCCURRENCES, MAX_WEEKS, TZ, is_group

LOCAL = ZoneInfo(TZ)


def expand(start: str, end: str, rule: dict | None) -> list[tuple[str, str]]:
    """Occurrences (UTC ISO start, end) for a rule {freq: daily|weekly|custom, interval, days:[0=Mon..6], until}.
    Expansion happens in America/New_York wall time so DST shifts keep the same local clock time."""
    s = datetime.fromisoformat(start).astimezone(LOCAL)
    dur = datetime.fromisoformat(end) - datetime.fromisoformat(start)
    if not rule or not rule.get("enabled"):
        return [(start, end)]
    freq, interval = rule.get("freq", "weekly"), max(1, int(rule.get("interval") or 1))
    horizon = s + timedelta(weeks=MAX_WEEKS)
    if rule.get("until"):
        until = datetime.fromisoformat(f"{rule['until'][:10]}T23:59:59").replace(tzinfo=LOCAL)
        horizon = min(horizon, until)
    days = sorted({int(d) for d in (rule.get("days") or [])}) if freq == "custom" else None
    if freq == "custom" and not days:
        days = [s.weekday()]
    out, i = [], 0
    base_date = s.date()
    while len(out) < MAX_OCCURRENCES:
        if freq == "daily":
            dates = [base_date + timedelta(days=i * interval)]
        elif freq == "weekly":
            dates = [base_date + timedelta(weeks=i * interval)]
        else:
            monday = base_date - timedelta(days=base_date.weekday()) + timedelta(weeks=i * interval)
            dates = [monday + timedelta(days=d) for d in days]
        stop = False
        for d in dates:
            if d < base_date:
                continue
            local = datetime(d.year, d.month, d.day, s.hour, s.minute, s.second, tzinfo=LOCAL)
            if local > horizon:
                stop = True
                break
            u = local.astimezone(timezone.utc)
            out.append((u.isoformat(), (u + dur).isoformat()))
            if len(out) >= MAX_OCCURRENCES:
                break
        if stop:
            break
        i += 1
    return out


def overlaps(a_start: str, a_end: str, b_start: str, b_end: str) -> bool:
    return a_start < b_end and a_end > b_start


def evaluate(ev: dict, others: list[dict], names: dict) -> dict:
    """Return {"blocks": [...], "warnings": [...]} for one event occurrence against overlapping active events.
    blocks: resident double-booking, staff double-booking on individual types, capacity exceeded.
    warnings: staff double-booking when the new event is a group type."""
    blocks, warnings = [], []
    for o in others:
        if o["id"] == ev.get("id") or o.get("status") != "active":
            continue
        if not overlaps(ev["start_time"], ev["end_time"], o["start_time"], o["end_time"]):
            continue
        for rid in set(ev.get("assigned_resident_ids") or []) & set(o.get("assigned_resident_ids") or []):
            loc = (o.get("location") or "").strip()
            where = "" if not loc else " at the same location" if loc == (ev.get("location") or "").strip() else f" at {loc}"
            blocks.append({"kind": "resident_double_booking", "subject_id": rid, "subject_name": names.get(rid, rid),
                           "other_event_id": o["id"], "other_title": o["title"], "start_time": ev["start_time"],
                           "message": f"{names.get(rid, 'Resident')} is already booked for {o['title']}{where} at this time"})
        for sid in set(ev.get("assigned_staff_ids") or []) & set(o.get("assigned_staff_ids") or []):
            item = {"kind": "staff_double_booking", "subject_id": sid, "subject_name": names.get(sid, sid),
                    "other_event_id": o["id"], "other_title": o["title"], "start_time": ev["start_time"],
                    "message": f"Manager {names.get(sid, '')} is already hosting {o['title']} at this time".replace("  ", " ")}
            (warnings if is_group(ev["event_type"]) else blocks).append(item)
    cap = ev.get("max_capacity")
    count = len(ev.get("assigned_resident_ids") or []) + int(ev.get("public_count") or 0)
    if cap and count > cap:
        blocks.append({"kind": "capacity", "subject_id": None, "subject_name": None, "other_event_id": None,
                       "other_title": None, "start_time": ev["start_time"],
                       "message": f"{ev['title']} is full ({cap} max, {count} enrolled)"})
    return {"blocks": blocks, "warnings": warnings}


def type_label(t: str) -> str:
    return EVENT_TYPES[t][0]
