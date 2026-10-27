"""Central Scheduler Engine — sch_events + immutable sch_audit_log (/api/sch/*)."""
from .common import C
from .events import build as build_sch_router
from .portals import build as build_sch_portals


async def startup(db) -> None:
    await db[C["events"]].create_index("id", unique=True)
    await db[C["events"]].create_index([("status", 1), ("start_time", 1), ("end_time", 1)])
    await db[C["events"]].create_index("series_id", sparse=True)
    await db[C["audit"]].create_index([("event_id", 1), ("at", -1)])
    from .payouts import startup as _payouts_startup  # noqa: PLC0415
    await _payouts_startup(db)
    await db.sch_tasks.create_index("id", unique=True)
    await db.sch_tasks.create_index([("date", 1), ("status", 1)])
    await db.sch_public_bookings.create_index("id", unique=True)
    await db.sch_public_bookings.create_index("cancel_token", unique=True)
    await db.sch_public_bookings.create_index([("event_id", 1), ("email", 1)])
