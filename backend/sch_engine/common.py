"""Central Scheduler shared constants: event types/categories, roles, time helpers and the immutable audit writer."""
from datetime import datetime, timezone

from fastapi import HTTPException

from finance_engine.common import actor, new_id, now  # noqa: F401

C = {"events": "sch_events", "audit": "sch_audit_log"}
TZ = "America/New_York"

CATEGORIES = {
    "mandatory_individual": "Mandatory Individual",
    "mandatory_group": "Mandatory Group",
    "work": "Work and Operational",
    "pillar": "Pillar and Enrichment",
    "public_partner": "Public and Partner",
}
EVENT_TYPES = {
    "case_management": ("Case Management", "mandatory_individual"),
    "drug_screening": ("Drug Screening", "mandatory_individual"),
    "court_date": ("Court Date", "mandatory_individual"),
    "medical_appointment": ("Medical Appointment", "mandatory_individual"),
    "life_skills": ("Mandatory Life Skills", "mandatory_group"),
    "house_meeting": ("House Meeting", "mandatory_group"),
    "program_milestone": ("Program Milestone", "mandatory_group"),
    "facility_duty": ("Facility Duty", "work"),
    "onsite_work_shift": ("On-site Work Shift", "work"),
    "partner_work_assignment": ("Partner Work Assignment", "work"),
    "spiritual_counseling": ("Spiritual Counseling", "pillar"),
    "fitness": ("Fitness", "pillar"),
    "community_service": ("Community Service", "pillar"),
    "optional_class": ("Optional Class", "pillar"),
    "recreation": ("Recreation", "pillar"),
    "volunteer_orientation": ("Volunteer Orientation", "public_partner"),
    "intake_interview": ("Intake Interview", "public_partner"),
    "public_workshop": ("Public Workshop", "public_partner"),
    "meeting": ("Meeting", "mandatory_group"),
}
# One-on-one types: a staff double-booking on these is a hard block (overridable); all others are group → warning.
INDIVIDUAL_TYPES = {k for k, (_, cat) in EVENT_TYPES.items() if cat == "mandatory_individual"} | {"intake_interview"}
VISIBILITY = ("internal", "partner", "public")
STATUSES = ("active", "cancelled", "completed")
ADMIN_ROLES = ("super_admin", "admin")
MAX_WEEKS = 26
MAX_OCCURRENCES = 200


def is_group(event_type: str) -> bool:
    return event_type not in INDIVIDUAL_TYPES


def is_admin(user: dict) -> bool:
    return user.get("role") in ADMIN_ROLES


def to_utc(value: str) -> str:
    """Normalise any ISO-8601 timestamp to a UTC '+00:00' string (lexicographically comparable)."""
    try:
        dt = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except (ValueError, AttributeError) as e:
        raise HTTPException(status_code=400, detail=f"Invalid time '{value}'") from e
    if dt.tzinfo is None:
        raise HTTPException(status_code=400, detail="Times must include a timezone offset")
    return dt.astimezone(timezone.utc).isoformat()


def snapshot(ev: dict) -> dict:
    return {k: v for k, v in (ev or {}).items() if k not in ("_id", "history")} if ev else None


async def audit(db, user, action: str, before: dict = None, after: dict = None, note: str = "") -> None:
    """Insert-only audit row; there are no update/delete routes for sch_audit_log."""
    ref = after or before or {}
    await db[C["audit"]].insert_one({"id": new_id(), "at": now(), "actor": user if (user or {}).get("kind") else {**actor(user), "kind": "staff"}, "action": action,
                                     "event_id": ref.get("id"), "series_id": ref.get("series_id"),
                                     "event_title": ref.get("title"), "note": note,
                                     "before": snapshot(before), "after": snapshot(after)})
