from fastapi import APIRouter

from . import paychecks, penalties, savings, transactions
from .common import ensure_indexes
from .migrate import migrate_legacy_collections

__all__ = ["build_finance_engine", "startup"]


def build_finance_engine(db, get_current_user) -> list[APIRouter]:
    return [m.build(db, get_current_user) for m in (transactions, paychecks, savings, penalties)]


async def startup(db) -> None:
    await migrate_legacy_collections(db)
    await ensure_indexes(db)
