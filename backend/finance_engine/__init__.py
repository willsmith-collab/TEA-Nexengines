from fastapi import APIRouter

from . import (c2c_trend, funding, pc_place, assessments, service_value, waterfall, flow, dues, week_fixes, week_locks, ministry_card, expected_paychecks, paycheck_resplit, dues_check, statements, portal_check, agency_distributions, archived_funds, bank_ledger, clearinghouse, recap, reports, director_credits, fund_requests, invoices, labor_invoice, loans, moves, payroll, reconcile, row_admin, staff_expenses, paychecks, paychecks_owed, penalties, program_fees, rent_roll, savings, session_payouts, transactions,
               vendors, vendor_checks, source_check, line_remove, invoice_match, landlord_pay, attention_cleanup, life_llc, invoice_truth, week_loc, ncn_backfill, selflog_undo, ledger_weeks, landlord_payables, pc_truth, org_ledger, legacy_sweep, legacy_mirror, invoice_week, fin_admin, two_weeks)
from .common import ensure_indexes
from .migrate import migrate_legacy_collections

__all__ = ["build_finance_engine", "startup"]


def build_finance_engine(db, get_current_user) -> list[APIRouter]:
    return [m.build(db, get_current_user) for m in (c2c_trend, archived_funds, transactions, paychecks, paychecks_owed, savings, penalties, vendors, invoices, labor_invoice, loans, moves, reconcile,
                                                       session_payouts, rent_roll, program_fees, staff_expenses,
                                                       director_credits, fund_requests, payroll, agency_distributions,
                                                       clearinghouse, reports, recap, bank_ledger, row_admin, flow, dues, week_fixes, week_locks, ministry_card, expected_paychecks, paycheck_resplit, dues_check, statements, portal_check, assessments, waterfall, service_value, vendor_checks, source_check, line_remove, invoice_match, landlord_pay, pc_place, funding, selflog_undo, ledger_weeks, landlord_payables, pc_truth, org_ledger, legacy_sweep, legacy_mirror, invoice_week, fin_admin, two_weeks)]


async def startup(db) -> None:
    await migrate_legacy_collections(db)
    await c2c_trend.startup(db)
    await ensure_indexes(db)
    await db.fin_funding_events.create_index([("txn_id", 1), ("changed_at", -1)])
    await db.fin_funding_events.create_index("resident_id")
    await purge_legacy_deleted(db)
    await link_arrears_to_paychecks(db)
    await repair_savings(db)
    await repair_rent_escrow(db)
    await invoice_board_weeks(db)
    from .invoice_match import relink_by_number  # noqa: PLC0415
    await relink_by_number(db)
    await dues.import_overrides(db)
    await dues.fix_bad_intake(db)
    await statements.reclassify_tracking(db)
    await statements.resume_reading(db)
    await invoice_match.link_exact(db)
    from .paychecks_owed import autolog_pending  # noqa: PLC0415
    await autolog_pending(db)
    from .invoice_pc_sync import sync as invoice_pc_sync  # noqa: PLC0415
    await invoice_pc_sync(db)
    from .week_locks import release_all  # noqa: PLC0415
    await release_all(db)
    await life_llc.sync(db)
    await invoice_truth.run(db)
    await ncn_backfill.startup(db)
    await week_loc.startup(db)
    await selflog_undo.startup(db)
    await ledger_weeks.startup(db)
    await legacy_mirror.startup(db)
    await fin_admin.startup(db)
    attention_cleanup.start(db)
    from . import gap_accept  # noqa: PLC0415
    gap_accept.start(db)
    pc_truth.start(db)
    if not await db.sys_migrations.find_one({"key": "vendor_status_v1"}):
        n = await vendor_checks.migrate(db)
        await db.sys_migrations.insert_one({"key": "vendor_status_v1", "marked_received": n})


async def repair_savings(db) -> None:
    """One time, per resident after their old-portal snapshot: reverse repeated legacy auto-savings deposits, and post the savings
    of legacy paychecks imported after the snapshot that never reached the savings bucket. Every change lands in the money trail."""
    from collections import defaultdict  # noqa: PLC0415
    from .common import post_row, reverse_row  # noqa: PLC0415
    key = "savings_repair_v1"
    if await db.sys_migrations.find_one({"key": key}):
        return
    sysu = {"id": None, "name": "System · savings repair"}
    cuts = {s["resident_id"]: s["portal_fetched_at"] async for s in db.fin_legacy_summaries.find({"portal_fetched_at": {"$nin": [None, ""]}}, {"_id": 0})}
    groups, removed, posted = defaultdict(list), 0, 0
    async for t in db.fin_transactions.find({"bucket": "savings", "reference_type": "legacy:paycheck_savings_fanout", "voided": {"$ne": True},
                                             "excluded_from_balance": {"$ne": True}}, {"_id": 0}).sort("created_at", 1):
        groups[(t["resident_id"], t["reference_id"], t["amount"])].append(t)
    for (rid, _, _), rows in groups.items():
        for t in rows[1:]:
            if rid in cuts and t["created_at"] > cuts[rid]:
                await reverse_row(db, sysu, t, "Repeated auto-savings deposit (same paycheck, same amount)", f"Removed repeat · {t['description']}")
                removed += 1
    async for p in db.fin_paychecks.find({"legacy": {"$ne": None}, "status": "verified", "split.savings": {"$gt": 0}, "archived": {"$ne": True}}, {"_id": 0}):
        cut = cuts.get(p["resident_id"])
        if not cut or p["created_at"] <= cut:
            continue
        refs = [p["id"], f"paycheck:{(p.get('legacy') or {}).get('source_id', '')}"]
        if await db.fin_transactions.count_documents({"bucket": "savings", "reference_id": {"$in": refs}, "voided": {"$ne": True}}):
            continue
        await post_row(db, sysu, resident_id=p["resident_id"], type="savings_deposit", bucket="savings", amount=p["split"]["savings"], direction="credit",
                       description=f"Paycheck savings · {p['pay_period_start']} → {p['pay_period_end']} · was missing from the ledger",
                       reference_id=p["id"], reference_type="paycheck_savings_repair", reason="Paycheck split savings never posted", paycheck_id=p["id"])
        posted += 1
    await db.sys_migrations.insert_one({"key": key, "removed": removed, "posted": posted})


async def repair_rent_escrow(db) -> None:
    """One time: a verified paycheck whose split Rent share never reached the escrow (rent) bucket gets the missing amount
    posted — resident ledger only, no bank or petty cash movement. Capped at the paycheck's unplaced money."""
    from .common import post_row  # noqa: PLC0415
    from .pc_place import SKIP  # noqa: PLC0415
    key = "rent_escrow_repair_v1"
    if await db.sys_migrations.find_one({"key": key}):
        return
    sysu = {"id": None, "name": "System · rent share repair"}
    posted, total = 0, 0.0
    async for p in db.fin_paychecks.find({"status": "verified", "archived": {"$ne": True}, "split.rent": {"$gt": 0}}, {"_id": 0, "history": 0}):
        rows = await db.fin_transactions.find({"reference_id": p["id"], "excluded_from_balance": {"$ne": True}}, {"_id": 0, "bucket": 1, "amount": 1, "direction": 1}).to_list(200)
        signed = lambda t: t["amount"] if t["direction"] == "credit" else -t["amount"]  # noqa: E731
        escrow = sum(signed(t) for t in rows if t["bucket"] == "escrow")
        placed = sum(signed(t) for t in rows if t["bucket"] not in SKIP) + ((p.get("split") or {}).get("tithe") or 0)
        gap = round(min(p["split"]["rent"] - escrow, (p.get("gross_amount") or 0) - placed), 2)
        if gap < 0.01:
            continue
        await post_row(db, sysu, resident_id=p["resident_id"], type="correction", bucket="escrow", amount=gap, direction="credit",
                       description=f"Paycheck rent share · {p.get('pay_period_start')} → {p.get('pay_period_end')} · was missing from the ledger",
                       reference_id=p["id"], reference_type="paycheck_correction", reason="Paycheck split rent never posted · historical correction, no cash movement", paycheck_id=p["id"])
        posted, total = posted + 1, total + gap
    await db.sys_migrations.update_one({"key": key}, {"$setOnInsert": {"key": key, "posted": posted, "total": round(total, 2)}}, upsert=True)


async def invoice_board_weeks(db) -> None:
    """Unsettled employer invoices land on the week of their pay Friday (period end + 3 business days). A pay date left on
    the period end by a reversed payment is put back on that Friday. Paid / partly paid invoices are never touched."""
    from .common import pay_friday  # noqa: PLC0415
    async for i in db.fin_invoices.find({"flow": "receivable", "board_week": None, "voided": {"$ne": True}, "status": {"$nin": ["paid", "voided"]},
                                         "paid_amount": {"$in": [0, 0.0, None]}, "period_end": {"$nin": [None, ""]}}, {"_id": 0, "id": 1, "period_end": 1, "pay_date": 1, "self_reported": 1}):
        wk = pay_friday(i["period_end"], bool(i.get("self_reported")))
        fix = {"pay_date": wk} if not i.get("pay_date") or i["pay_date"] == i["period_end"][:10] else {}
        await db.fin_invoices.update_one({"id": i["id"]}, {"$set": {"board_week": wk, **fix}})


async def link_arrears_to_paychecks(db) -> None:
    """Old-platform 'Paycheck arrears · pay period YYYY-MM-DD' loan rows get tied to the paycheck whose period ends that day."""
    import re  # noqa: PLC0415
    async for t in db.fin_transactions.find({"bucket": "loan", "paycheck_id": {"$exists": False}, "description": {"$regex": "^Paycheck arrears · pay period "}}, {"_id": 0}):
        day = re.search(r"pay period (\d{4}-\d{2}-\d{2})", t["description"])
        pc = day and await db.fin_paychecks.find_one({"resident_id": t["resident_id"], "pay_period_end": day.group(1), "status": {"$ne": "voided"}}, {"_id": 0, "id": 1})
        await db.fin_transactions.update_one({"id": t["id"]}, {"$set": {"paycheck_id": pc["id"] if pc else None}})


async def purge_legacy_deleted(db) -> None:
    """One time: rows the old platform had already deleted (never in any balance) are removed for good."""
    key = "purge_legacy_deleted_v1"
    if await db.sys_migrations.find_one({"key": key}):
        return
    res = await db.fin_transactions.delete_many({"exclusion_reason": "deleted_on_legacy", "excluded_from_balance": True})
    await db.sys_migrations.insert_one({"key": key, "deleted": res.deleted_count})
