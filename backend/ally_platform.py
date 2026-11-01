"""Ally OS · Platform mode: a static map of how TEA's engines connect plus a live, PII-masked snapshot so Ally can trace a problem
from the screen it appears on to the engine where its root cause lives, and flag other engines touched by the same cause."""
import json
from datetime import datetime, timedelta, timezone

PLATFORM_MAP = """PLATFORM MAP (engine → owns → main collections → connects to):
RESIDENT ENGINE — the person and their file. re_residents (status active/on_leave/suspended/archived/exited/graduated, current_phase, vocation.placements/jobs/readiness, housing, case_manager), re_intake, re_case_notes, re_memos/resident_memos, re_check_ins (room_ready, weekly), re_weekly_checkins, re_conduct_ledger + conduct_demerit_ledger (points → Conduct score), re_incidents, re_phase_history, re_room_assignments, re_properties, re_portal_tokens + PACT Life Pass PIN (resident app), re_documents.
  → FINANCE: resident status gates weekly charges and appears in every ledger view; vocation 'working' drives Paycheck Review 'Missing this week'; conduct NCN posts a $10 penalty to Line of Credit (fin_penalties + fin_transactions).
  → PILLAR: phase + weekly check-ins feed pillar assignments and Subsidized Service Delivery ($75/verified pillar, $37.50 program / $37.50 resident, never cash).
  → DOCUMENT: required agreement packs per resident (doc_requests/document_signatures) → Problems Inbox 'Required documents not signed'.
  → SCHEDULER: sch_events assigned_resident_ids (case management, drug tests, sessions) → case_sessions / case_session_payouts.
  → PARTNER: par_assignments decide which partners can see a resident.
FINANCE ENGINE — double-entry money. fin_transactions (bucket checking=Cash in Hand, savings, loan=Line of Credit, escrow=Rent, program_fee=PACT Fee; direction debit/credit; never edited — corrected by counter-rows/voids), derived balances per resident, fin_paychecks (pending_verification → verified posts waterfall CM $125 → Rent $175 → LOC → Cash in Hand; flagged/duplicate/voided), fin_dues_deferrals / fin_dues_week_fixes / fin_pc_placement (week board, Friday 12:01 AM ET charges (Monday before the Nov 13, 2026 week), unpaid rolls to LOC), fin_invoices + fin_invoice_lines + fin_vendors (Landlord/labor invoicing, pay-date calc, per-resident line_pay → 'Paychecks owed'), fin_savings_requests, fin_penalties, fin_fund_requests, fin_rent_roll, fin_session_payouts, fin_landlord_escrow, fin_legacy_* (old portal snapshots, reconciled), fin_audit_log, fin_pay_source_pins. Paycheck Review pay-source groups: Invoiced (open/current invoice line for the resident), Self-logs (no invoice, has paycheck history), Unassigned (no invoice AND never a paycheck) — staff can pin; Missing this week uses vocation 'working' and usual pay day.
  → RESIDENT: every row has resident_id; archived residents must not get charges. → PARTNER: vendors/employers & agency distributions. → PILLAR: subsidized service spend (fin_program_spend). → SCHEDULER: case session payouts.
  → Finance Report / Monthly statement PDF / Landlord invoice report are the sources of truth; KPIs (Tier 1) must match them.
PILLAR ENGINE — 4 weekly pillars. re_pillars, re_pillar_assignments (pending/submitted/verified), re_homework_tasks, re_touchpoint_sessions, pillar_lessons, life_skills_progress, resident_milestones.
  → FINANCE: verified pillars create program spend. → RESIDENT: phase advances and Roadmap. → SCHEDULER: touchpoint sessions.
PARTNER ENGINE — par_partners (agency/church/employer, status), par_assignments (active resident links), par_permissions, par_questionnaires, partner_user desk accounts (visible cards, allowed_resident_ids), par_memos.
  → RESIDENT/FINANCE/DOCUMENT: partners only see assigned residents and allowed cards; invoices for employers.
DOCUMENT ENGINE — doc_library, doc_templates, doc_requests (person_type resident/partner/staff, pending/signed), document_signatures, resident_pdf_vault, doc_profiles, doc_config.
  → RESIDENT (agreement packs, conduct write-ups signed), PARTNER (partner agreements), FINANCE (statements PDFs).
SCHEDULER ENGINE — sch_events (event_type, assigned_resident_ids, assigned_staff_ids, partner_id), resident_calendar_events, resident_employment_schedules, resident_schedule_confirmations, sch_audit_log.
  → RESIDENT (calendar, work schedule in Sit-Down Session), FINANCE (case session payouts), PARTNER (partner-run events).
PLATFORM / DESK — nex_os_schema (cards per engine, Tier 1–4), nex_user_layouts + nex_card_layouts (arrange order), nex_card_configs, users + sys_roles (custom RBAC, staff_permissions, visible_cards), Problems Inbox (problems.py collect: system_glitch, agreement_unsigned, no_pin, conduct_low, paycheck_flagged/duplicate, invoice_overpaid, waterfall skipped; sys_problem_obsolete), sms_* (SMSGate texting, opt-outs), sys_console_audit, sys_glitch_reports, platform_settings.
Typical cross-engine root causes: a resident status/phase not updated in Resident Engine (shows up as wrong charges, KPIs, partner visibility); a paycheck or invoice line not linked (shows as owed/missing/duplicate in Finance); a document pack not assigned or signed (shows as a problem and blocks PACT Life Pass); RBAC card lists or allowed_resident_ids (shows as missing cards for one role/partner); a saved per-user layout (shows as a card in the wrong place); old-portal legacy rows (shows as stale problems or mismatched totals)."""

COUNTS = [
    ("Residents active", "re_residents", {"status": "active"}), ("Residents archived/exited", "re_residents", {"status": {"$in": ["archived", "exited", "graduated"]}}),
    ("Ledger rows", "fin_transactions", {}), ("Paychecks to verify", "fin_paychecks", {"status": "pending_verification"}),
    ("Paychecks flagged", "fin_paychecks", {"status": {"$in": ["flagged", "duplicate"]}}), ("Invoices open", "fin_invoices", {"status": {"$in": ["draft", "submitted", "approved"]}}),
    ("Savings requests pending", "fin_savings_requests", {"status": "pending"}), ("Penalties open", "fin_penalties", {"status": {"$in": ["pending", "open"]}}),
    ("Pillar items submitted (need review)", "re_pillar_assignments", {"status": "submitted"}), ("Documents pending signature", "doc_requests", {"status": "pending"}),
    ("Partners active", "par_partners", {"status": "active"}), ("Active partner assignments", "par_assignments", {"status": "active"}),
    ("Open system glitches", "sys_glitch_reports", {"status": {"$ne": "resolved"}}),
]


def _mask(r: dict) -> str:
    return f"{(r.get('preferred_name') or r.get('first_name') or '?')[:1]}. {(r.get('last_name') or '?')[:1]}. (id {r['id'][:8]})"


async def snapshot(db) -> str:
    lines = []
    for label, coll, flt in COUNTS:
        try:
            lines.append(f"{label}: {await db[coll].count_documents(flt)}")
        except Exception:  # noqa: BLE001
            continue
    try:
        from problems import visible  # noqa: PLC0415
        probs = await visible(db)
        by = {}
        for p in probs:
            by[p["code"]] = by.get(p["code"], 0) + 1
        lines.append("Problems Inbox open: " + ", ".join(f"{k} {v}" for k, v in sorted(by.items(), key=lambda x: -x[1])))
    except Exception:  # noqa: BLE001
        pass
    since = (datetime.now(timezone.utc) - timedelta(days=7)).isoformat()
    try:
        g = await db.sys_glitch_reports.find({"created_at": {"$gte": since}}, {"_id": 0, "title": 1, "path": 1, "message": 1}).sort("created_at", -1).to_list(5)
        if g:
            lines.append("Recent glitches: " + " | ".join(str(x.get("title") or x.get("message") or "")[:100] for x in g))
    except Exception:  # noqa: BLE001
        pass
    return "LIVE SNAPSHOT:\n" + "\n".join(lines)


async def resident_digest(db, rid: str) -> str:
    r = await db.re_residents.find_one({"id": rid}, {"_id": 0, "id": 1, "first_name": 1, "last_name": 1, "preferred_name": 1, "status": 1, "current_phase": 1,
                                                   "intake_date": 1, "vocation": 1, "housing": 1})
    if not r:
        return ""
    from finance_engine.common import derive_balances  # noqa: PLC0415
    bal = await derive_balances(rid, db)
    pcs = await db.fin_paychecks.find({"resident_id": rid}, {"_id": 0, "status": 1, "gross_amount": 1, "pay_date": 1, "created_at": 1}).sort("created_at", -1).to_list(5)
    inv = await db.fin_invoices.count_documents({"resident_ids": rid, "status": {"$in": ["draft", "submitted", "approved"]}})
    pen = await db.fin_penalties.find({"resident_id": rid}, {"_id": 0, "status": 1, "amount": 1, "penalty_type": 1}).sort("issued_at", -1).to_list(5)
    pillars = await db.re_pillar_assignments.aggregate([{"$match": {"resident_id": rid}}, {"$group": {"_id": "$status", "n": {"$sum": 1}}}]).to_list(10)
    docs = await db.doc_requests.count_documents({"person_id": rid, "status": "pending"})
    parts = await db.par_assignments.count_documents({"resident_id": rid, "status": "active"})
    events = await db.sch_events.count_documents({"assigned_resident_ids": rid})
    conduct = await db.re_conduct_ledger.count_documents({"resident_id": rid})
    v = r.get("vocation") or {}
    working = any(p.get("status") == "working" and not p.get("end_date") for p in v.get("placements") or [])
    data = {"resident": _mask(r), "status": r.get("status"), "phase": r.get("current_phase"), "intake_date": r.get("intake_date"), "working": working,
            "readiness": (v.get("readiness") or {}).get("status"), "balances": bal, "last_paychecks": pcs, "open_invoices": inv, "penalties": pen,
            "pillars_by_status": {x["_id"]: x["n"] for x in pillars}, "pending_documents": docs, "active_partner_links": parts,
            "scheduled_events": events, "conduct_entries": conduct}
    return "RESIDENT ON SCREEN (cross-engine, masked):\n" + json.dumps(data, default=str)[:3500]


async def platform_context(db, resident_id: str = "") -> str:
    parts = [PLATFORM_MAP, await snapshot(db)]
    if resident_id:
        parts.append(await resident_digest(db, resident_id))
    return "\n\n".join(p for p in parts if p)
