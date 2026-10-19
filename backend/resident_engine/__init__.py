from fastapi import APIRouter

from . import (card_summary, baseline, welcome, impact_flow, checkin_board, triage, resident_dashboard, hw_ai, archive, case_notes, check_ins, conduct, memos, documents, intake, intake_v2, phase_history, lifepass, lifepass_calendar, lifepass_house, lessons, lesson_voice, lifepass_money, lifepass_pin, lifepass_portal, lifepass_staff, pillar_board, pillars, portal, properties, residents,
               reviews, sa_controls, sanctuary, vocation_track, weekly_checkins)
from .access import history_entry
from .common import ensure_indexes
from .pillar_seed import seed_pillars, seed_templates

__all__ = ["build_resident_engine", "startup"]


def build_resident_engine(db, get_current_user, send_sms=None) -> list[APIRouter]:
    return [sanctuary.build(db, get_current_user, send_sms), memos.build(db, get_current_user, send_sms),
            lifepass_staff.build(db, get_current_user, send_sms)] + [m.build(db, get_current_user) for m in
            (card_summary, baseline, welcome, impact_flow, checkin_board, triage, resident_dashboard, hw_ai, residents, intake, case_notes, check_ins, conduct, phase_history, documents, properties, pillars, pillar_board, reviews, lifepass, lifepass_portal, lifepass_calendar, lifepass_money, lifepass_house, lessons, lesson_voice, portal,
             intake_v2, weekly_checkins, sa_controls, archive, vocation_track)]


async def startup(db) -> None:
    await seed_pillars(db)
    await seed_templates(db)
    await ensure_indexes(db)
    await lifepass_pin.backfill(db)
    await migrate_round2(db)


async def migrate_round2(db) -> None:
    """Idempotent: exited → archived (logged), default intake_status, legacy document backfill."""
    res = db.re_residents
    await archive.migrate_exited(db)
    from finance_engine.archived_funds import migrate_archived  # noqa: PLC0415
    await migrate_archived(db)
    await res.update_many({"intake_status": {"$exists": False}}, {"$set": {"intake_status": "not_started"}})
    await documents.backfill(db)
    await sanctuary.migrate(db)
