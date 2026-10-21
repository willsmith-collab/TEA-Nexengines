from fastapi import APIRouter

from . import (agency_distributions, archived_funds, bank_ledger, clearinghouse, recap, reports, director_credits, fund_requests, invoices, labor_invoice, loans, payroll, reconcile, row_admin, staff_expenses, paychecks, paychecks_owed, penalties, program_fees, rent_roll, savings, session_payouts, transactions,
               vendors)
from .common import ensure_indexes
from .migrate import migrate_legacy_collections

__all__ = ["build_finance_engine", "startup"]


def build_finance_engine(db, get_current_user) -> list[APIRouter]:
    return [m.build(db, get_current_user) for m in (archived_funds, transactions, paychecks, paychecks_owed, savings, penalties, vendors, invoices, labor_invoice, loans, reconcile,
                                                       session_payouts, rent_roll, program_fees, staff_expenses,
                                                       director_credits, fund_requests, payroll, agency_distributions,
                                                       clearinghouse, reports, recap, bank_ledger, row_admin)]


async def startup(db) -> None:
    await migrate_legacy_collections(db)
    await ensure_indexes(db)
    await purge_legacy_deleted(db)


async def purge_legacy_deleted(db) -> None:
    """One time: rows the old platform had already deleted (never in any balance) are removed for good."""
    key = "purge_legacy_deleted_v1"
    if await db.sys_migrations.find_one({"key": key}):
        return
    res = await db.fin_transactions.delete_many({"exclusion_reason": "deleted_on_legacy", "excluded_from_balance": True})
    await db.sys_migrations.insert_one({"key": key, "deleted": res.deleted_count})
