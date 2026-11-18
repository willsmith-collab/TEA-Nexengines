from fastapi import APIRouter

from . import (card_summary, baseline, welcome, impact_flow, checkin_board, triage, resident_dashboard, hw_ai, archive, case_notes, check_ins, conduct, memos, documents, intake, intake_v2, phase_history, lifepass, lifepass_calendar, lifepass_house, lifepass_id, lessons, lesson_voice, lifepass_money, lifepass_pin, lifepass_portal, lifepass_staff, pillar_board, pillars, portal, properties, residents,
               reviews, sa_controls, sanctuary, stabilization, ged, showcase, vocation_track, weekly_checkins, mistakes, welcome_video, profile_details)
from .access import history_entry
from .common import ensure_indexes
from .pillar_seed import seed_pillars, seed_templates

__all__ = ["build_resident_engine", "startup"]


def build_resident_engine(db, get_current_user, send_sms=None) -> list[APIRouter]:
    return [sanctuary.build(db, get_current_user, send_sms), memos.build(db, get_current_user, send_sms),
            lifepass_staff.build(db, get_current_user, send_sms), showcase.build_public(db)] + [m.build(db, get_current_user) for m in
            (card_summary, baseline, welcome, impact_flow, checkin_board, triage, resident_dashboard, hw_ai, residents, intake, case_notes, check_ins, conduct, phase_history, documents, properties, pillars, pillar_board, reviews, lifepass, lifepass_portal, lifepass_calendar, lifepass_money, lifepass_house, lifepass_id, lessons, lesson_voice, portal,
             intake_v2, weekly_checkins, sa_controls, archive, vocation_track, mistakes, welcome_video, stabilization, ged, showcase, profile_details)]


async def startup(db) -> None:
    await seed_pillars(db)
    await seed_templates(db)
    await ensure_indexes(db)
    await lifepass_pin.backfill(db)
    await migrate_round2(db)
    await reset_legacy_pillars(db)
    await mistakes.clear_pre_movein_rent(db)


async def reset_legacy_pillars(db) -> None:
    """One time: the new pillar structure starts everyone at Week 1. All old pillar work is archived and tagged legacy."""
    from .common import now  # noqa: PLC0415
    from .pillar_logic import recompute_state  # noqa: PLC0415
    key = "legacy_pillars_reset_v1"
    if await db.sys_migrations.find_one({"key": key}):
        return
    ts = now()
    tag = {"archived": True, "legacy": True, "archive_reason": "legacy_pillars", "archive_note": "Legacy pillar structure — archived when the new pillars started",
           "archived_at": ts, "archived_by": {"name": "System · legacy pillar reset"}}
    a = await db.re_pillar_assignments.update_many({"archived": {"$ne": True}}, {"$set": tag})
    h = await db.re_homework_tasks.update_many({"archived": {"$ne": True}, "pillar_id": {"$exists": True}}, {"$set": tag})
    async for r in db.re_residents.find({"status": "active"}, {"_id": 0}):
        await recompute_state(db, r)
    await db.sys_migrations.insert_one({"key": key, "at": ts, "assignments": a.modified_count, "homework": h.modified_count})


async def migrate_round2(db) -> None:
    """Idempotent: exited → archived (logged), default intake_status, legacy document backfill."""
    res = db.re_residents
    await archive.migrate_exited(db)
    from finance_engine.archived_funds import migrate_archived  # noqa: PLC0415
    await migrate_archived(db)
    await res.update_many({"intake_status": {"$exists": False}}, {"$set": {"intake_status": "not_started"}})
    await documents.backfill(db)
    await sanctuary.migrate(db)
