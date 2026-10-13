from fastapi import APIRouter

from . import case_notes, check_ins, documents, intake, phase_history, properties, residents
from .common import ensure_indexes

__all__ = ["build_resident_engine", "ensure_indexes"]


def build_resident_engine(db, get_current_user) -> list[APIRouter]:
    return [m.build(db, get_current_user) for m in
            (residents, intake, case_notes, check_ins, phase_history, documents, properties)]
