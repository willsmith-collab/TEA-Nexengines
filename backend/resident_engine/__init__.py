from fastapi import APIRouter

from . import case_notes, check_ins, documents, intake, phase_history, pillars, portal, properties, residents
from .common import ensure_indexes
from .pillar_seed import seed_pillars, seed_templates

__all__ = ["build_resident_engine", "startup"]


def build_resident_engine(db, get_current_user) -> list[APIRouter]:
    return [m.build(db, get_current_user) for m in
            (residents, intake, case_notes, check_ins, phase_history, documents, properties, pillars, portal)]


async def startup(db) -> None:
    await seed_pillars(db)
    await seed_templates(db)
    await ensure_indexes(db)
