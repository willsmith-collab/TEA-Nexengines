"""
The Exchange Alliance Operating System (NDS-1) — schema-driven core layout backend.

Locks in the trademarked 4-tier structural model. The three verticals map
1-to-1 to the real The Exchange Alliance product taxonomy:

    Flow Engine     ↔ Trades, Construction, HVAC, Logistics
    Booking Engine  ↔ Service, Hospitality, Clinics, Wellness
    Capital Engine  ↔ Retail, B2B, Wholesale, Prop Services

Two data modes:

    mode=live     (default) — KPI cards, step badges, and live feed compute
                              from `friction_audits` + `crm_timeline_events`
                              (real business data Will & Rob see today).
    mode=sandbox  — curated pitch data from the seeded schema doc, for demos.

Collections
-----------
  nex_os_schema      — single doc, labels/tags/coaching/capabilities template.
  friction_audits    — real briefs (source of truth for LIVE mode).
  crm_timeline_events — activity stream (source of truth for LIVE feed).

Routes
------
  Public (mode=live|sandbox):
    GET /api/nex-os/schema
    GET /api/nex-os/kpis?vertical=<id>&mode=<live|sandbox>
    GET /api/nex-os/live-feed?vertical=<id>&mode=<live|sandbox>
    GET /api/nex-os/step-records?vertical=&step=&mode=<live|sandbox>

  Admin (partner writes):
    GET  /api/admin/nex-os/schema
    PUT  /api/admin/nex-os/schema
    POST /api/admin/nex-os/schema/reset
"""
from __future__ import annotations

import uuid
from datetime import datetime, timezone, timedelta
from typing import Any, Dict, List, Optional, Tuple

from fastapi import APIRouter, Depends, Header, HTTPException, Query
from pydantic import BaseModel, Field


# Bump on any shape change to _default_schema() to force a reseed.
SCHEMA_VERSION = 9


# Body models — declared at module scope so FastAPI can correctly resolve
# them as request bodies (nested BaseModels inside a router factory get
# misclassified as query params).
class RecordPatch(BaseModel):
    business_name: Optional[str] = None
    full_name:     Optional[str] = None
    email:         Optional[str] = None
    status:        Optional[str] = None
    notes:         Optional[str] = None


class ConflictResolveIn(BaseModel):
    email:              str
    canonical_name:     Optional[str] = None
    canonical_business: Optional[str] = None


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


# Map internal vertical id → real `engine_recommendation` string in Mongo.
# `all_engines` is a virtual vertical that aggregates across every engine
# (no Mongo filter on `engine_recommendation`). Not present in this dict.
ENGINE_NAME = {
    "resident_engine": "Resident Engine",
    "finance_engine":  "Finance Engine",
    "partner_engine":  "Partner Engine",
}

ALL_ENGINES_ID = "all_engines"
PILLAR_VERTICAL_ID = "pillar_engine"
DOC_VERTICAL_ID = "document_engine"
SCH_VERTICAL_ID = "scheduler_engine"


def _engine_filter(vertical_id: str) -> Optional[Dict[str, Any]]:
    """Return the Mongo filter for a vertical, or None if unknown.

    all_engines → {} (no filter, aggregate across every engine)
    known id    → {engine_recommendation: "Flow Engine"}
    unknown     → None
    """
    if vertical_id == ALL_ENGINES_ID:
        return {}
    name = ENGINE_NAME.get(vertical_id)
    if name is None:
        return None
    return {"engine_recommendation": name}


# ============================================================
# DEFAULT SCHEMA — labels/tags/coaching (values come from Mongo in LIVE)
# ============================================================
def _default_schema() -> Dict[str, Any]:
    """Schema template — LIVE mode ignores the numeric values and uses these
    only as labels/tags/coaching content. SANDBOX mode returns the values
    as-is so the pitch view still looks great empty."""

    kpi_labels = [
        {"id": "revenue",   "label": "REVENUE BOOKED", "icon": "dollar",    "format": "currency"},
        {"id": "volume",    "label": "NEW BRIEFS",     "icon": "briefcase", "format": "int"},
        {"id": "capacity",  "label": "ACCEPTED",       "icon": "users",     "format": "int"},
        {"id": "unit_econ", "label": "AVG SCORE",      "icon": "receipt",   "format": "int"},
    ]

    step_defs = [
        {"id": "01", "title": "Inbound Brief",       "coaching": "Every intake form lands here. Route to owner within 60 seconds. + New Brief button creates records directly from the OS.",           "score": 10},
        {"id": "02", "title": "Owner Review",        "coaching": "Will or Rob reviews the brief, checks the friction score, and either accepts or requests more info before pricing.",                  "score": 10},
        {"id": "03", "title": "Score & Route",       "coaching": "Friction score ≥ 80 = fast-track. Assign to the right engine specialist and open the estimate flow.",                                  "score": 10},
        {"id": "04", "title": "Estimate Sent",       "coaching": "Digital estimate emailed with Stripe checkout. Prospect sees a branded quote inside the client micro-landing.",                        "score": 10},
        {"id": "05", "title": "Payment Capture",     "coaching": "Consultation fee captured via Stripe. Webhook auto-flips brief to PAID and triggers onboarding.",                                       "score": 10},
        {"id": "06", "title": "Kickoff Scheduled",   "coaching": "Auto-book the discovery call. Prospect gets a calendar invite; ops gets a task in the pipeline.",                                       "score": 10},
        {"id": "07", "title": "Friction Audit",      "coaching": "48-hour discovery. Team runs the actual audit inside the CRM and delivers a working prototype spec.",                                    "score": 10},
        {"id": "08", "title": "48-Hour Prototype",   "coaching": "Prototype built, previewed on a client-branded micro-landing at /preview/{slug}. Client approves before build starts.",                  "score": 10},
        {"id": "09", "title": "14-Day Deploy",       "coaching": "Engine goes live. Team trained. Micro-landing goes public. Everything logged in the timeline for audit.",                                "score": 10},
        {"id": "10", "title": "Retention & Rebook",  "coaching": "Automated CSAT + upsell sequences. Recurring engine revenue captured for months post-deploy.",                                            "score": 10},
    ]

    # ── All Engines (virtual — aggregates across all four engines) ──
    all_engines = {
        "id": "all_engines",
        "label": "ALL ENGINES",
        "tagline": "Full Alliance View · Resident + Pillar + Finance + Partner",
        "accent": "gold",
        "kpis": [
            {**kpi_labels[0], "value": 0},
            {**kpi_labels[1], "value": 0},
            {**kpi_labels[2], "value": 0},
            {**kpi_labels[3], "value": 0},
        ],
        "steps": [
            {**s, "status_badge": "—"} for s in step_defs
        ],
        "live_feed_events": [
            {"time": "—", "event": "All engine activity", "details": "Every brief, payment, and event across all four engines will stream here.", "status": "info"},
        ],
    }

    # ── Resident Engine ─────────────────────────────────────
    resident_engine = {
        "id": "resident_engine",
        "label": "RESIDENT ENGINE",
        "tagline": "Triage · Sanctuary · Case Management",
        "accent": "gold",
        "kpis": [
            {**kpi_labels[0], "value": 0},
            {**kpi_labels[1], "value": 0},
            {**kpi_labels[2], "value": 0},
            {**kpi_labels[3], "value": 0},
        ],
        "steps": [
            {**s, "status_badge": bd} for s, bd in zip(step_defs, [
                "—", "—", "—", "—", "—", "—", "—", "—", "—", "—",
            ])
        ],
        "live_feed_events": [
            {"time": "—", "event": "No activity yet", "details": "Resident intakes, bed assignments, and case notes will stream here.", "status": "info"},
        ],
    }
    pillar_engine = _pillar_vertical(kpi_labels, step_defs)
    # ── Finance Engine ──────────────────────────────────────
    finance_engine = {
        "id": "finance_engine",
        "label": "FINANCE ENGINE",
        "tagline": "Grants · Donors · Payroll · Compliance",
        "accent": "gold",
        "kpis": [
            {**kpi_labels[0], "value": 0},
            {**kpi_labels[1], "value": 0},
            {**kpi_labels[2], "value": 0},
            {**kpi_labels[3], "value": 0},
        ],
        "steps": [
            {**s, "status_badge": bd} for s, bd in zip(step_defs, [
                "—", "—", "—", "—", "—", "—", "—", "—", "—", "—",
            ])
        ],
        "live_feed_events": [
            {"time": "—", "event": "No activity yet", "details": "Donor receipts, grant draws, payroll runs, and audit events will stream here.", "status": "info"},
        ],
    }
    # ── Partner Engine ──────────────────────────────────────
    partner_engine = {
        "id": "partner_engine",
        "label": "PARTNER ENGINE",
        "tagline": "Employers · Municipalities · Non-Profits · Certifiers",
        "accent": "gold",
        "kpis": [
            {**kpi_labels[0], "value": 0},
            {**kpi_labels[1], "value": 0},
            {**kpi_labels[2], "value": 0},
            {**kpi_labels[3], "value": 0},
        ],
        "steps": [
            {**s, "status_badge": bd} for s, bd in zip(step_defs, [
                "—", "—", "—", "—", "—", "—", "—", "—", "—", "—",
            ])
        ],
        "live_feed_events": [
            {"time": "—", "event": "No activity yet", "details": "Employer placements, MOU filings, and referral exchanges will stream here.", "status": "info"},
        ],
    }

    document_engine = {
        "id": DOC_VERTICAL_ID,
        "label": "DOCUMENT ENGINE",
        "tagline": "Templates · AI Drafting · Assignments · E-Signatures · Vault",
        "accent": "gold",
        "kpis": [
            {"id": "templates", "label": "ACTIVE TEMPLATES", "icon": "briefcase", "format": "int", "value": 0},
            {"id": "drafts", "label": "DRAFTS IN REVIEW", "icon": "receipt", "format": "int", "value": 0},
            {"id": "pending", "label": "PENDING ASSIGNMENTS", "icon": "users", "format": "int", "value": 0},
            {"id": "signatures", "label": "AWAITING SIGNATURE", "icon": "dollar", "format": "int", "value": 0},
        ],
        "steps": [{**s, "status_badge": "—"} for s in step_defs],
        "live_feed_events": [
            {"time": "—", "event": "No activity yet", "details": "Generated drafts, finalized PDFs and signatures will stream here.", "status": "info"},
        ],
    }

    scheduler_engine = {
        "id": SCH_VERTICAL_ID,
        "label": "SCHEDULER ENGINE",
        "tagline": "Central Scheduler · Calendar · Conflicts · Capacity · Audit",
        "accent": "cyan",
        "kpis": [
            {"id": "today", "label": "EVENTS TODAY", "icon": "briefcase", "format": "int", "value": 0},
            {"id": "upcoming", "label": "NEXT 7 DAYS", "icon": "users", "format": "int", "value": 0},
            {"id": "conflicts", "label": "WITH CONFLICTS", "icon": "receipt", "format": "int", "value": 0},
            {"id": "audit", "label": "AUDIT ROWS", "icon": "dollar", "format": "int", "value": 0},
        ],
        "steps": [{**s, "status_badge": "—"} for s in step_defs],
        "live_feed_events": [
            {"time": "—", "event": "No activity yet", "details": "Created, edited and cancelled events will stream here.", "status": "info"},
        ],
    }

    return {
        "version": 1,
        "schema_version": SCHEMA_VERSION,
        "brand": {
            "name": "The Exchange Alliance",
            "status": "LIVE",
            "environment": "production",
            "wordmark": "TEA//",
        },
        "verticals": [all_engines, resident_engine, pillar_engine, finance_engine, partner_engine, document_engine, scheduler_engine],
        "capabilities_template": _capabilities_template(),
        "updated_at": _now_iso(),
        "updated_by": "system",
    }


def _pillar_vertical(kpi_labels: List[Dict[str, Any]], step_defs: List[Dict[str, Any]]) -> Dict[str, Any]:
    return {
        "id": PILLAR_VERTICAL_ID,
        "label": "PILLAR ENGINE",
        "tagline": "Inner · Vocation · Spirit · Daily — DACE homework & verification",
        "accent": "gold",
        "kpis": [{**k, "value": 0} for k in kpi_labels],
        "steps": [{**s, "status_badge": "—"} for s in step_defs],
        "live_feed_events": [
            {"time": "—", "event": "No activity yet", "details": "Pillar assignments, submissions and verifications will stream here.", "status": "info"},
        ],
    }


def _capabilities_template() -> List[Dict[str, Any]]:
    """Every tile carries:
      • icon        — lucide-react name for the top-left glyph
      • status      — pill text (dynamic values are re-computed on GET)
      • tone        — pill color scheme (live/wip/queued/dim)
      • description — 1-2 line explanation shown in the tile body
      • modal_kind  — which action popup fires on click (real work, not a
                      label editor). See ActionModalRegistry on the frontend.
      • href        — deep-link to the full admin module (used as fallback
                      and inside the DeepLinkAction modal).
    """
    rows = [
        # (cap_id_keep, label, status, tone, icon, description, modal_kind, href, build_tier, est_credits)
        ("cap_00", "Campus Resident",       "LIVE",             "live",   "users",           "Browse the hoh2life resident roster — tap any resident for the full dossier.",  "campus_residents", "/admin",                   1,  0),
        ("cap_re_intake", "Intake Form",      "LIVE",             "live",   "clipboard-check", "Structured intake: personal, housing, employment, PHI health & legal, program agreement", "re_intake_form", "/admin", 1, 0),
        ("cap_re_checkin", "Weekly Check-In", "LIVE",             "live",   "calendar-check",  "One weekly check-in per resident — case managers submit, Super Admin reviews", "re_checkins", "/admin",            1, 0),
        ("cap_re_notes",  "Case Notes",       "LIVE",             "live",   "notebook-pen",    "Write and archive case notes per resident; notes are never erased", "re_case_notes", "/admin", 1, 0),
        ("cap_re_portal_as", "Resident Portal", "LIVE",           "live",   "smartphone",      "Pick a resident and use their portal exactly as they see it — every change is recorded as yours", "re_portal_as", "/admin", 1, 0),
        ("cap_re_lifepass", "PACT Life Pass",      "LIVE",             "live",   "footprints",     "Off-property check-outs from the PACT Life Pass app — who is out right now, where, and since when", "re_lifepass", "/admin", 1, 0),
        ("cap_re_memos",  "Memo Board",       "LIVE",             "live",   "messages-square", "Post memos to a resident's portal with an optional text; residents reply in the portal", "re_memos", "/admin", 1, 0),
        ("cap_re_conduct", "Conduct",         "LIVE",             "live",   "gavel",           "NCN notices, conduct score (100-point scale) and incident history per resident", "re_conduct", "/admin", 1, 0),
        ("cap_re_docs",   "Resident Files",   "LIVE",             "live",   "folder-lock",     "Upload and archive resident files in object storage; PHI documents gated", "re_documents", "/admin",                             1, 0),
        ("cap_re_properties", "Properties",   "LIVE",             "live",   "home",            "Sanctuary properties, bed counts, occupancy and house managers", "re_properties", "/admin",                      1, 0),
        ("cap_re_room_assignments", "Room Assignments", "LIVE",   "live",   "bed-double",      "One active room per resident; move-ins, move-outs and history", "re_room_assignments", "/admin",                 1, 0),
        ("cap_re_incidents", "Incident Reports", "LIVE",          "live",   "siren",           "File incidents with automatic SMS to Super Admins and CAOs", "re_incidents", "/admin",                          1, 0),
        ("cap_ops_problems", "Problems Inbox", "LIVE",          "live",   "siren",           "Every open flag across the platform — flagged paychecks, overdue homework, unsigned agreements and more — each with fix steps", "ops_problems", "/admin", 1, 0),
        ("cap_re_sa",     "SA Controls",      "LIVE",             "live",   "shield-check",    "Status, phase override, magic links, agreement + intake audits, staff access", "re_sa_controls", "/admin",          1, 0),
        ("cap_01", "Engine Briefs",          "3 LIVE",           "live",   "clipboard-list",  "Every friction audit brief. Submit a new one right from here.",                 "brief_intake","/admin/briefs",                1,  80),
        ("cap_15", "CRM Contacts & Notes",   "LIVE",             "live",   "notebook-pen",    "Every customer record + private + client-visible notes.",                       "new_contact", "/admin/contacts",              1, 100),
        ("cap_09", "Natural-Language UI Mods","WIP",             "wip",    "sparkles",        "Chat with the console to reshape it: 'add a column here', 'rename this tile'.", "open_module", "/admin/nds",                   1, 120),
        ("cap_02", "Dynamic Intake",         "FORM → CRM IN OS", "live",   "form-input",      "Any structured intake — brief, callback, quote request — into the CRM.",        "brief_intake","/#friction-audit",             2, 150),
        ("cap_11", "Custom Schema (NDS-1)",  "EDITABLE",         "live",   "layers",          "Rename fields, add options, toggle visibility — the whole layout is JSON.",      "open_module", "/admin/nds",                   2, 180),
        ("cap_10", "Role-Based Access",      "PARTNER / STAFF",  "live",   "shield-check",    "Invite Rob, Will, or staff seats. Assign roles + tile-level visibility.",        "open_module", "/admin/users",                 2, 200),
        ("cap_14", "Document Vault",         "LIVE",             "live",   "folder",          "Upload contracts, photos, invoices. Attached to any customer or brief.",        "open_module", "/admin/documents",             2, 220),
        ("cap_03", "CRM · Customers",        "LIVE",             "live",   "users-round",     "Add a customer or lead, tag them, and drop notes straight into their timeline.","new_contact", "/admin/contacts",              3, 280),
        ("cap_13", "SMS Dispatch",           "LIVE IN SESSION",  "live",   "send",            "Send a text to any customer — pulled from twilio/SMSGate, logged to timeline.", "send_sms",    "/admin/sms",                   3, 320),
        ("cap_07", "Real-Time Analytics",    "STREAMING",        "live",   "line-chart",      "Live revenue, pipeline velocity, capacity — every number always current.",       "open_module", "/admin/finance/reports",       3, 360),
        ("cap_18", "Owner Distributions",    "LIVE",             "live",   "wallet",          "Draw money to partners with an audit trail. Percentage or fixed split.",         "fin_distributions", "/admin/finance/distributions", 3, 400),
        ("cap_08", "Workflow Logic",         "SCHEMA-DRIVEN",    "live",   "workflow",        "Define when-then rules that fire between tiles (webhook, SMS, status flip).",    "open_module", "/admin/layout",                4, 480),
        ("cap_12", "Inventory Catalog",      "QUEUED",           "queued", "package",         "SKU + serial tracking with reorder thresholds. Comes online in Q2.",             "open_module", None,                           4, 520),
        ("cap_06", "Client Micro-Landings",  "LIVE",             "live",   "link",            "Spin up a branded prospect preview page and share the link.",                    "open_module", "/admin/previews",              4, 580),
        ("cap_20", "Retention Loops",        "WIP",              "wip",    "repeat",          "Auto-fired sequences — 6-month recall, upsell nudges, NPS surveys.",             "open_module", None,                           4, 640),
        ("cap_04", "Stripe Payments",        "LIVE IN SESSION",  "live",   "credit-card",     "Capture a payment against any customer or brief — routed through your Stripe account.", "fin_stripe_payments", "/admin/finance",           5, 850),
        ("cap_25", "Credit Billing",         "LIVE",             "live",   "coins",           "Log credit usage or record a credit purchase without leaving the board.",        "fin_credit_billing", "/admin/billing",               1, 40),
        ("cap_fin_res_actions", "Resident Actions", "LIVE",           "live",   "folder-open",     "Everything you do for or about a resident: fund requests, paychecks, ledger, savings and penalties.", "fin_resident_actions", "/admin", 1, 0),
        ("cap_fin_01", "Resident Ledger",     "LIVE",             "live",   "book-open",       "Append-only resident financial ledger with derived balances",                  "fin_ledger",  "/admin",                       1, 0),
        ("cap_fin_02", "Paycheck Intake",     "LIVE",             "live",   "wallet",          "Resident paycheck self-reporting and split verification",                       "fin_paychecks", "/admin",                     1, 0),
        ("cap_fin_03", "Savings and Withdrawals", "LIVE",         "live",   "piggy-bank",      "Resident savings balances and withdrawal approval workflow",                    "fin_savings", "/admin",                       1, 0),
        ("cap_fin_review", "Paycheck Review", "LIVE",             "live",   "copy-check",      "Who is paid through our invoices, who logs their own paychecks and who is missing this week — plus paychecks owed from invoices and flagged duplicates", "fin_paycheck_review", "/admin", 1, 0),
        ("cap_fin_04", "Penalties",           "LIVE",             "live",   "gavel",           "NCN, breach, restitution and forfeiture ledger",                            "fin_penalties", "/admin",                     1, 0),
        ("cap_fin_ncn_trend", "NCN Compliance Analysis", "LIVE",     "live",   "line-chart",      "Daily tracker of NCN-board pills turning red or green, trend arrows and a progress line (week / month).", "fin_ncn_trend", "/admin", 1, 0),
        ("cap_fin_05", "Landlord Invoicing",  "LIVE",             "live",   "file-text",       "Labor and landlord invoice management with automated pay-date calculation",    "fin_invoicing", "/admin",                     1, 0),
        ("cap_fin_06", "Case Session Payouts", "LIVE",            "live",   "hand-coins",      "Staff payouts for facilitating case management and life-skills sessions",      "fin_session_payouts", "/admin",               1, 0),
        ("cap_fin_07", "Rent Roll",           "LIVE",             "live",   "house",           "Per-resident rent obligations by period with payments, waivers and overdue tracking", "fin_rent_roll", "/admin",             1, 0),
        ("cap_fin_08", "Program Fees",        "LIVE",             "live",   "receipt",         "Per-resident program fee obligations by period and fee type",                   "fin_program_fees", "/admin",                  1, 0),
        ("cap_fin_09", "Staff Expenses",      "LIVE",             "live",   "receipt-text",    "Staff reimbursable expenses with receipts, approval and reimbursement",        "fin_staff_expenses", "/admin",                1, 0),
        ("cap_fin_10", "Director Credits",    "LIVE",             "live",   "badge-dollar-sign", "Discretionary director credits applied to resident buckets",                  "fin_director_credits", "/admin",              1, 0),
        ("cap_fin_11", "Fund Requests",       "LIVE",             "live",   "hand-heart",      "Resident discretionary fund requests with approval and disbursement",          "fin_fund_requests", "/admin",                 1, 0),
        ("cap_fin_12", "Payroll",             "LIVE",             "live",   "banknote",        "Payroll runs per pay period with locked line items and ledger posting",        "fin_payroll", "/admin",                       1, 0),
        ("cap_fin_13", "Clearinghouse",       "LIVE",             "live",   "scale",           "Period reconciliation of received funds against expected obligations",         "fin_clearinghouse", "/admin",                 1, 0),
        ("cap_fin_14", "Agency Distributions", "LIVE",            "live",   "building-2",      "Inbound and outbound distributions with government, nonprofit and grant agencies", "fin_agency_distributions", "/admin",       1, 0),
        ("cap_fin_15", "Finance Report",      "LIVE",             "live",   "file-bar-chart",  "Month-by-month money in, out and held, every entry by category, needs-attention fixes, and PDF or spreadsheet reports", "fin_reports", "/admin", 1, 0),
        ("cap_fin_16", "Finance Recap",       "LIVE",             "live",   "layout-dashboard", "Financial snapshot by all time, month or week: balances, trend, open items and recent activity", "fin_recap", "/admin",               1, 0),
        ("cap_fin_17", "Manual Bank Ledger",  "LIVE",             "live",   "landmark",        "Standalone manual bank register for statement reconciliation (not posted to the ledger)", "fin_bank_ledger", "/admin",       1, 0),
        ("cap_fin_18", "Invoice Funding & Landlord Payables", "LIVE", "live", "receipt", "Open employer invoices waiting on funding, rent owed to the landlord once they fund, checks already written, reimbursements and the net check to write", "fin_landlord_payables", "/admin", 1, 0),
        ("cap_fin_19", "TEA Organization Ledger", "LIVE", "live", "building-2", "TEA's own money by pay week: invoiced to employers, received from employers, distributed to residents and held by TEA", "fin_org_ledger", "/admin", 1, 0),
        ("cap_fin_20", "Financial Admin", "LIVE", "live", "hand-coins", "PACT Fees collected each Friday: who paid, who didn't, and the Financial Admin's $15-per-resident pay", "fin_admin", "/admin", 1, 0),
        ("cap_par_01", "Partner Directory",   "LIVE",             "live",   "contact",         "Mentors, caseworkers and ambassadors with invites and per-partner permissions", "par_directory", "/admin",          1, 0),
        ("cap_par_02", "Assignments",         "LIVE",             "live",   "link-2",          "Assign partners to residents or program-wide; scopes what they can see",         "par_assignments", "/admin",        1, 0),
        ("cap_par_03", "Referrals",           "LIVE",             "live",   "user-plus",       "Ambassador referrals for prospective residents with one-click convert",          "par_referrals", "/admin",          1, 0),
        ("cap_par_04", "Sponsorships",        "LIVE",             "live",   "handshake",       "Monthly, one-time and in-kind sponsorship commitments",                           "par_sponsorships", "/admin",       1, 0),
        ("cap_par_06", "Partner Memos",       "LIVE",             "live",   "messages-square", "Subject-line memos between staff and partners — files, resident links, urgent flag and text alerts", "par_memos", "/admin", 1, 0),
        ("cap_par_05", "Program Stats",       "LIVE",             "live",   "chart-pie",       "Aggregate-only program dashboard shared with ambassadors",                        "par_program_stats", "/admin",      1, 0),
        ("cap_doc_center", "Documents",       "LIVE",             "live",   "library",         "Upload your documents once; residents, staff and partners sign their required pack in one sitting", "docs_center", "/admin", 1, 0),
        ("cap_people", "People", "LIVE", "live", "contact", "Profile cards for staff, partners and contract vendors: contact details, signed documents, notes, linked residents and archive", "people_profiles", "/admin", 1, 0),
        ("cap_sch_01", "Calendar",            "LIVE",             "live",   "calendar-days",   "Month, week and day views with color-coded event types and filters",             "sch_calendar", "/admin",           1, 0),
        ("cap_sch_02", "Conflicts & Overrides", "LIVE",           "live",   "shield-alert",    "Every overridden double-booking, staff warning and capacity exception",          "sch_conflicts", "/admin",          1, 0),
        ("cap_sch_04", "Availability",        "LIVE",             "live",   "calendar-check",  "Who's free by day, week or month — green open slots for staff and residents; tap blocks to book", "sch_availability", "/admin", 1, 0),
        ("cap_sch_05", "Communications",      "LIVE",             "live",   "messages-square", "PMC project cards · members-only team thread · action items with due dates land on the calendar", "sch_comm", "/admin", 1, 0),
        ("cap_sch_06", "Transportation",      "LIVE",             "live",   "bus",             "Daily van runs from work shifts: morning drop-offs, afternoon pick-ups, map, optimized route, manifest and coordinator roster", "sch_transport", "/admin", 1, 0),
        ("cap_sch_07", "Smart Dispatch",      "LIVE",             "live",   "sparkles",        "Drop a PDF transcript or dictate: AI sorts it, cleans it up, proposes calendar events and staff-only note cards for review, then dispatches them", "sch_dispatch", "/admin", 1, 0),
        ("cap_sch_03", "Scheduler Audit Log", "LIVE",             "live",   "scroll-text",     "Immutable create / edit / cancel / override trail with before-after snapshots",  "sch_audit", "/admin",              1, 0),
        ("cap_19", "Forecast Engine",        "QUEUED",           "queued", "trending-up",     "Forward-looking revenue + capacity model based on your live pipeline.",          "fin_forecast", "/admin/finance/forecast",      5, 1100),
        ("cap_sms", "SMS",                   "LIVE",             "live",   "send",            "Who gets texts, every text sent or skipped, delivery status and automatic text rules.", "sms_panel", "/admin", 1, 0),
        ("cap_site_staff", "Website Staff",  "LIVE",             "live",   "users",           "Staff shown on the public Supporters page (photos, titles, bios, order) plus checks and cash gifts that count toward the Impact page goal.", "site_staff", "/admin", 1, 0),
        ("cap_sms_log", "SMS Log",           "LIVE",             "live",   "message-square",  "Every text that reached the phone (delivered), with filters for sent, failed and skipped.", "sms_log", "/admin", 1, 0),
        # T6 — Custom Builds. Bespoke slots the client can scope to any
        # workflow that doesn't map to the 20-cap universal grid. Priced
        # flat at $1,500 each with a matching credit budget.
        ("cap_21", "Custom Build A",           "OPEN SLOT",       "queued", "puzzle",          "A bespoke build defined during scoping — priced flat at T6.",                    "open_module", None,                           6, 1500),
        ("cap_22", "Custom Build B",           "OPEN SLOT",       "queued", "puzzle",          "A bespoke build defined during scoping — priced flat at T6.",                    "open_module", None,                           6, 1500),
        ("cap_23", "Custom Build C",           "OPEN SLOT",       "queued", "puzzle",          "A bespoke build defined during scoping — priced flat at T6.",                    "open_module", None,                           6, 1500),
        ("cap_24", "Custom Build D",           "OPEN SLOT",       "queued", "puzzle",          "A bespoke build defined during scoping — priced flat at T6.",                    "open_module", None,                           6, 1500),
    ]
    caps = [
        {
            "id":          cap_id,
            "label":       lbl,
            "status":      st,
            "tone":        tone,
            "icon":        icon,
            "description": desc,
            "modal_kind":  mk,
            "href":        hf,
            "build_tier":  tier,
            "est_credits": credits,
        }
        for (cap_id, lbl, st, tone, icon, desc, mk, hf, tier, credits) in rows
    ]
    vertical_of = {
        **dict.fromkeys(["cap_00", "cap_re_intake", "cap_re_checkin", "cap_re_notes", "cap_re_memos", "cap_re_lifepass", "cap_re_portal_as", "cap_re_conduct", "cap_ops_problems", "cap_re_sa", "cap_re_properties", "cap_re_room_assignments", "cap_re_incidents", "cap_people"], "resident_engine"),
        **dict.fromkeys(["cap_fin_res_actions", "cap_fin_ncn_trend", "cap_fin_01", "cap_fin_02", "cap_fin_review", "cap_fin_03", "cap_fin_04", "cap_fin_05", "cap_fin_06", "cap_fin_07", "cap_fin_08", "cap_fin_09", "cap_fin_10",
                         "cap_fin_11", "cap_fin_12", "cap_fin_13", "cap_fin_14", "cap_fin_15", "cap_fin_16", "cap_fin_17", "cap_fin_18", "cap_fin_19", "cap_fin_20", "cap_04", "cap_18", "cap_19", "cap_25"], "finance_engine"),
        **dict.fromkeys(["cap_par_01", "cap_par_02", "cap_par_03", "cap_par_04", "cap_par_05", "cap_par_06"], "partner_engine"),
        **dict.fromkeys(["cap_sch_01", "cap_sch_02", "cap_sch_03", "cap_sch_04", "cap_sch_05", "cap_sch_06", "cap_sch_07"], SCH_VERTICAL_ID),
        **dict.fromkeys(["cap_doc_center", "cap_re_docs"], DOC_VERTICAL_ID),
    }
    for c in caps:
        c["vertical_id"] = vertical_of.get(c["id"], ALL_ENGINES_ID)
    pillar_rows = [
        ("cap_pillar_board", "Pillar Board", "layout-grid", "Every resident across all four pillars — who needs review, assigning, chasing, and where the gaps are.", "pillar_board"),
        ("cap_p1", "Inner Strength",   "heart",          "Case management pillar — assignments, active homework and resident rows.", "pillar_1_inner"),
        ("cap_p2", "Vocation",         "graduation-cap", "Practical life skills pillar — assignments, active homework and resident rows.", "pillar_2_vocation"),
        ("cap_p3", "Spirit",           "book-open",      "Spiritual counseling pillar — assignments, active homework and resident rows.", "pillar_3_spirit"),
        ("cap_p4", "Daily Touchpoint", "home",           "Residential check-in pillar — assignments, active homework and resident rows.", "pillar_4_daily"),
    ]
    caps += [
        {"id": cid, "label": lbl, "status": "LIVE", "tone": "live", "icon": icon, "description": desc,
         "modal_kind": mk, "href": "/admin", "build_tier": 1, "est_credits": 0, "vertical_id": PILLAR_VERTICAL_ID}
        for (cid, lbl, icon, desc, mk) in pillar_rows
    ]
    return caps


def _caps_for(vertical: Dict[str, Any], template: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """The 20-capability grid is a single universal roadmap — always derived
    from `capabilities_template`. Per-vertical `capabilities` arrays were once
    stored (as a mirror) but became a source of drift when the template was
    edited but the mirrors weren't refreshed. Ignoring stored mirrors makes
    label edits appear instantly across every vertical."""
    caps = template or vertical.get("capabilities") or []
    vid = vertical.get("id")
    return caps if vid == ALL_ENGINES_ID else [c for c in caps if c.get("vertical_id") == vid]


# ============================================================
# PYDANTIC
# ============================================================
class SchemaIn(BaseModel):
    schema_: Dict[str, Any] = Field(alias="schema")

    class Config:
        populate_by_name = True


# ============================================================
# LIVE-MODE AGGREGATORS
# ============================================================
async def _pillar_kpis(db) -> List[Dict[str, Any]]:
    """Pillar Engine KPIs read live from re_pillar_assignments + re_participant_state."""
    from resident_engine.archive import archived_ids, not_archived  # noqa: PLC0415
    pa = db["re_pillar_assignments"]
    live = {**not_archived(await archived_ids(db)), "archived": {"$ne": True}}
    month = datetime.now(timezone.utc).strftime("%Y-%m")
    states = await db["re_participant_state"].find(live, {"completion_pct": 1}).to_list(5000)
    avg = round(sum(s.get("completion_pct") or 0 for s in states) / len(states), 1) if states else 0
    rows = [
        ("open_tasks", "OPEN PILLAR TASKS", "briefcase", "int", await pa.count_documents({"status": "pending", **live})),
        ("awaiting", "AWAITING STAFF", "users", "int", await pa.count_documents({"status": "resident_submitted", **live})),
        ("assessed", "ASSESSED THIS MONTH", "receipt", "int",
         await pa.count_documents({**live, "status": "staff_assessed", "staff_response_at": {"$regex": f"^{month}"}})),
        ("completion", "AVG COMPLETION %", "dollar", "int", avg),
    ]
    return [{"id": i, "label": label, "icon": icon, "format": fmt, "value": val, "delta": None, "tone": "up",
             "is_live": True} for i, label, icon, fmt, val in rows]


async def _fin_kpis(db, p: str = "month", at: Optional[str] = None) -> List[Dict[str, Any]]:
    """Finance Engine KPIs for Week / Month / All time: Money in / out / internal come from the Finance Report's own helper and period()."""
    from finance_engine.flow import ALL_START, FLOW, active_residents_with_activity, et_bounds, named_range  # noqa: PLC0415
    rg = named_range(p, at)
    f, t = rg["from"], rg["to"]
    s = await FLOW["totals"](f, t)
    rows_q = {} if f == ALL_START else et_bounds(f, t)
    tx = db["fin_transactions"]
    hint = "Matches Finance Report. Internal moves are not counted."
    act = {"window": "fin_reports", "payload": {**rg["report"], "title": f"Finance Report · {rg['label']}"}}
    rows = [
        ("money_in", "MONEY IN", "dollar", "currency", s["in"], hint, act),
        ("money_out", "MONEY OUT", "receipt", "currency", s["out"], hint, act),
        ("internal", "INTERNAL", "briefcase", "currency", s["internal"], "Informational only, never added to Money in or out. Matches Finance Report.", act),
        ("tx_count", "LEDGER ROWS", "briefcase", "int", await tx.count_documents(rows_q), None, None),
        ("residents", "RESIDENTS W/ ACTIVITY", "users", "int", await active_residents_with_activity(db, f, t),
         "Active residents only. Archived residents are not counted. Money in and out still include their history.", act),
    ]
    return [{"id": i, "label": label, "icon": icon, "format": fmt, "value": val or 0, "delta": None, "tone": "up", "is_live": True,
             "hint": h, "action": a, "range": rg, **({"sub": "moved between buckets"} if i == "internal" else {"sub": "Active residents only"} if i == "residents" else {})}
            for i, label, icon, fmt, val, h, a in rows]


async def _live_kpis(db, engine_filter: Dict[str, Any], template_kpis: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """Compute the 4 KPI values from `friction_audits`.

    `engine_filter` is either {"engine_recommendation": "Flow Engine"} for a
    specific engine, or {} to aggregate across every engine (ALL ENGINES).

    KPI slots (positional, matches schema template):
      revenue  = sum(consultation_fee) where status="paid" & !archived
      volume   = count(status="new"      & !archived)
      capacity = count(status="accepted" & !archived)
      unit_econ= avg(friction_score) for all non-archived briefs
    """
    base = {**engine_filter, "archived": {"$ne": True}}

    revenue_pipeline = [
        {"$match": {**base, "status": "paid"}},
        {"$group": {"_id": None, "total": {"$sum": {"$ifNull": ["$consultation_fee", 0]}}}},
    ]
    revenue_docs = await db.friction_audits.aggregate(revenue_pipeline).to_list(1)
    revenue = float(revenue_docs[0]["total"]) if revenue_docs else 0.0

    new_count = await db.friction_audits.count_documents({**base, "status": "new"})
    accepted_count = await db.friction_audits.count_documents({**base, "status": "accepted"})

    score_pipeline = [
        {"$match": base},
        {"$group": {"_id": None, "avg": {"$avg": "$friction_score"}, "n": {"$sum": 1}}},
    ]
    score_docs = await db.friction_audits.aggregate(score_pipeline).to_list(1)
    avg_score = int(round(score_docs[0]["avg"])) if score_docs and score_docs[0].get("avg") else 0

    values_by_id = {
        "revenue":   revenue,
        "volume":    new_count,
        "capacity":  accepted_count,
        "unit_econ": avg_score,
    }
    out: List[Dict[str, Any]] = []
    for k in template_kpis:
        out.append({
            "id":      k["id"],
            "label":   k.get("label", ""),
            "icon":    k.get("icon", "dot"),
            "format":  k.get("format", "int"),
            "value":   values_by_id.get(k["id"], 0),
            "delta":   None,
            "tone":    "up",
            "is_live": True,
        })
    return out


async def _live_step_counts(db, engine_filter: Dict[str, Any]) -> Dict[str, int]:
    """Real per-step counts for the 10-step lifecycle. `engine_filter` empty
    dict = aggregate across all engines."""
    base = {**engine_filter, "archived": {"$ne": True}}
    now = datetime.now(timezone.utc)
    since_14 = (now - timedelta(days=14)).isoformat()
    since_30 = (now - timedelta(days=30)).isoformat()

    return {
        "01": await db.friction_audits.count_documents({**base, "status": "new"}),
        "02": await db.friction_audits.count_documents({**base, "status": "new"}),
        "03": await db.friction_audits.count_documents({**base, "status": "new", "friction_score": {"$gte": 80}}),
        "04": await db.friction_audits.count_documents({**base, "status": "accepted", "stripe_session_id": {"$ne": None}}),
        "05": await db.friction_audits.count_documents({**base, "status": "accepted", "payment_status": {"$ne": "paid"}}),
        "06": await db.friction_audits.count_documents({**base, "status": "paid", "submitted_at": {"$gte": since_14}}),
        "07": await db.friction_audits.count_documents({**base, "status": "paid", "submitted_at": {"$gte": since_30}}),
        "08": await db.friction_audits.count_documents({**base, "status": "paid", "submitted_at": {"$lt": since_14}}),
        "09": await db.friction_audits.count_documents({**base, "status": "paid", "submitted_at": {"$lt": since_30}}),
        "10": 0,
    }


def _format_step_badge(step_id: str, count: int) -> str:
    if count == 0:
        return "0"
    label = {
        "01": "New", "02": "In Review", "03": "High-Score",
        "04": "Estimates Out", "05": "Awaiting Payment",
        "06": "Kicking Off", "07": "In Discovery",
        "08": "In Build", "09": "Live", "10": "Retained",
    }.get(step_id, "Records")
    return f"{count} {label}"


async def _live_feed(db, engine_filter: Dict[str, Any], limit: int = 20, fin_range: Optional[Dict[str, Any]] = None) -> List[Dict[str, Any]]:
    """Live System Feed — most-recent briefs matching `engine_filter` plus
    any CRM timeline events on their linked contacts. Empty filter = all
    engines (used by the ALL ENGINES vertical)."""
    events: List[Dict[str, Any]] = []

    # Recent briefs → structured events
    cursor = db.friction_audits.find(
        {**engine_filter, "archived": {"$ne": True}},
        {"_id": 0, "id": 1, "business_name": 1, "full_name": 1, "status": 1,
         "friction_score": 1, "industry": 1, "submitted_at": 1, "consultation_fee": 1,
         "payment_status": 1, "email": 1, "engine_recommendation": 1},
    ).sort("submitted_at", -1).limit(limit)
    brief_emails: List[str] = []
    async for row in cursor:
        status_map = {
            "new":      ("Brief Submitted", "info"),
            "accepted": ("Brief Accepted",  "success"),
            "paid":     ("Payment Captured","success"),
            "rejected": ("Brief Rejected",  "warning"),
        }
        title, tone = status_map.get(row.get("status") or "new", ("Brief Activity", "info"))
        biz = row.get("business_name") or "Untitled"
        who = row.get("full_name") or ""
        score = row.get("friction_score")
        industry = row.get("industry", "")
        # For ALL ENGINES view, prepend engine name so operators know context.
        engine_tag = row.get("engine_recommendation", "") if not engine_filter else ""
        detail_parts = [f"{biz} — {who}"] if who else [biz]
        if engine_tag:
            detail_parts.append(engine_tag)
        if industry:
            detail_parts.append(industry)
        details = " · ".join(detail_parts)
        if score is not None:
            details += f" · score {score}/100"
        if row.get("status") == "paid" and row.get("consultation_fee"):
            details += f" · ${int(row['consultation_fee']):,}"
        events.append({
            "id":      f"brief_{row.get('id')}",
            "ts":      row.get("submitted_at"),
            "time":    _relative_time(row.get("submitted_at")),
            "event":   title,
            "details": details,
            "status":  tone,
        })
        if row.get("email"):
            brief_emails.append(row["email"])

    # CRM timeline events scoped to linked contacts (or all for ALL ENGINES).
    tl_kind_labels = {
        "brief_submitted":   ("New Brief in CRM",     "info"),
        "note_added":        ("Note Added",           "info"),
        "contact_updated":   ("Contact Updated",      "info"),
        "link_opened":       ("Micro-Landing Viewed", "success"),
        "contact_created":   ("Contact Created",      "info"),
    }
    try:
        tl_query: Dict[str, Any] = {}
        if brief_emails:
            contact_ids: List[str] = []
            async for c in db.crm_contacts.find(
                {"email": {"$in": brief_emails}}, {"_id": 0, "id": 1},
            ):
                contact_ids.append(c.get("id"))
            if contact_ids:
                tl_query = {"contact_id": {"$in": contact_ids}}
            else:
                tl_query = None  # sentinel: skip
        # For ALL ENGINES with no filter, still pull the platform-wide stream.
        if not engine_filter and not brief_emails:
            tl_query = {}

        if tl_query is not None:
            tl_cursor = db.crm_timeline_events.find(
                tl_query,
                {"_id": 0, "id": 1, "kind": 1, "at": 1, "meta": 1, "contact_id": 1},
            ).sort("at", -1).limit(limit)
            async for row in tl_cursor:
                kind = row.get("kind") or "event"
                title, tone = tl_kind_labels.get(kind, (kind.replace("_", " ").title(), "info"))
                meta = row.get("meta") or {}
                details = (
                    meta.get("summary")
                    or meta.get("note")
                    or meta.get("title")
                    or meta.get("label")
                    or ""
                )
                if not details:
                    continue
                events.append({
                    "id":      f"tl_{row.get('id')}",
                    "ts":      row.get("at"),
                    "time":    _relative_time(row.get("at")),
                    "event":   title,
                    "details": details,
                    "status":  tone,
                })
    except Exception:
        pass

    async for row in db.fin_transactions.find({**engine_filter, **({"created_at": fin_range} if fin_range else {}), "type": {"$nin": ["assessment", "assessment_roll", "dues_week_move", "dues_week_waive", "dues_week_reopen"]}}, {"_id": 0}).sort("created_at", -1).limit(limit):
        sign = "+" if row.get("direction") == "credit" else "−"
        events.append({
            "id":      f"fin_{row.get('id')}",
            "ts":      row.get("created_at"),
            "time":    _relative_time(row.get("created_at")),
            "event":   f"Ledger · {str(row.get('type', '')).title()}",
            "details": f"{sign}${row.get('amount', 0):,.2f} · {str(row.get('bucket', '')).replace('_', ' ')}"
                       + (f" · {row['description']}" if row.get("description") else ""),
            "status":  "success" if row.get("direction") == "credit" else "info",
            "kind": "ledger", "txn_id": row.get("id"), "resident_id": row.get("resident_id"), "type": row.get("type"), "amount": row.get("amount", 0),
            "direction": row.get("direction"), "bucket": row.get("bucket"), "description": row.get("description") or "",
        })

    events.sort(key=lambda e: e.get("ts") or "", reverse=True)
    return events[:limit]


async def _ops_kpis(db) -> Dict[str, Any]:
    """Platform-wide operational KPIs (never scoped to a vertical). Powers
    the Ops KPI row that sits between the engine KPIs and the 10-step flow.
    """
    # Cash on hand = sum of manually registered bank account balances.
    cash_pipeline = [
        {"$match": {"archived": {"$ne": True}}},
        {"$group": {"_id": None, "total": {"$sum": {"$ifNull": ["$balance", 0]}}}},
    ]
    cash = 0.0
    try:
        docs = await db.bank_accounts.aggregate(cash_pipeline).to_list(1)
        cash = float(docs[0]["total"]) if docs else 0.0
    except Exception:
        pass

    # Total contacts across CRM.
    total_contacts = 0
    try:
        total_contacts = await db.crm_contacts.count_documents({})
    except Exception:
        pass

    # Active client micro-landings (status != archived).
    active_previews = 0
    try:
        active_previews = await db.previews.count_documents({"status": {"$ne": "archived"}})
    except Exception:
        pass

    # Documents uploaded in the last 7 days.
    since_7 = (datetime.now(timezone.utc) - timedelta(days=7)).isoformat()
    recent_documents = 0
    try:
        recent_documents = await db.documents.count_documents({"created_at": {"$gte": since_7}})
    except Exception:
        pass

    # Credit balance (purchased − used) from the billing ledger. Uses the same
    # markup formula as the /admin/billing summary so the two views always
    # reconcile. Best-effort — a missing collection yields 0.
    credits_balance = 0.0
    try:
        pipeline = [{"$group": {
            "_id": "$type",
            "actual_credits": {"$sum": "$actual_credits"},
        }}]
        topup_raw = 0.0
        usage_raw = 0.0
        async for row in db.billing_ledger.aggregate(pipeline):
            if row["_id"] == "topup":
                topup_raw = float(row.get("actual_credits", 0))
            elif row["_id"] == "usage":
                usage_raw = float(row.get("actual_credits", 0))
        # Match the summary endpoint: usage counted at 1.25× (marked-up display).
        credits_balance = topup_raw - (usage_raw * 1.25)
    except Exception:
        pass

    return {
        "cash_on_hand":     {"label": "CASH ON HAND",       "icon": "dollar",    "format": "currency", "value": cash,             "href": "/admin/finance"},
        "credits_balance":  {"label": "CREDITS BALANCE",    "icon": "gauge",     "format": "int",      "value": credits_balance,  "href": "/admin/billing"},
        "total_contacts":   {"label": "TOTAL CONTACTS",     "icon": "users",     "format": "int",      "value": total_contacts,   "href": "/admin/contacts"},
        "active_previews":  {"label": "ACTIVE MICRO-LANDINGS", "icon": "link",   "format": "int",      "value": active_previews,  "href": "/admin/previews"},
        "recent_documents": {"label": "DOCS · 7 DAYS",      "icon": "file",      "format": "int",      "value": recent_documents, "href": "/admin/documents"},
    }


def _relative_time(iso: Optional[str]) -> str:
    if not iso:
        return "—"
    try:
        then = datetime.fromisoformat(iso.replace("Z", "+00:00"))
        now = datetime.now(timezone.utc)
        diff = int((now - then).total_seconds())
        if diff < 60:  return "JUST NOW"
        if diff < 3600: return f"{diff // 60}M AGO"
        if diff < 86400: return f"{diff // 3600}H AGO"
        return f"{diff // 86400}D AGO"
    except Exception:
        return "—"


# ============================================================
# ROUTER FACTORY
# ============================================================
def build_nex_os_router(*, db, get_current_user, require_partner):
    public = APIRouter(prefix="/nex-os", tags=["nex-os"])

    async def _sa_period(period: str, authorization: Optional[str]) -> None:
        """Week / Month / All time finance numbers are for super admins; everyone else keeps the trailing 30 days."""
        if period == "30d":
            return
        user = await get_current_user(authorization, None)
        if user.get("role") != "super_admin":
            raise HTTPException(status_code=403, detail="Only a super admin can change the pulse period")
    admin = APIRouter(prefix="/admin/nex-os", tags=["nex-os"])

    async def _get_schema() -> Dict[str, Any]:
        doc = await db.nex_os_schema.find_one({"version": 1}, {"_id": 0})
        if not doc or doc.get("schema_version") != SCHEMA_VERSION:
            doc = _default_schema()
            await db.nex_os_schema.replace_one({"version": 1}, doc, upsert=True)
        if "re_docs_to_doc_engine" not in doc.get("migrations", []):
            for c in doc.get("capabilities_template", []):
                if c.get("id") == "cap_re_docs":
                    c.update(vertical_id=DOC_VERTICAL_ID, label="Resident Files",
                             description="Upload and archive resident files in object storage; PHI documents gated")
            doc["migrations"] = [*doc.get("migrations", []), "re_docs_to_doc_engine"]
            await db.nex_os_schema.update_one({"version": 1}, {"$set": {"capabilities_template": doc.get("capabilities_template", []),
                                                                       "migrations": doc["migrations"]}})
        for mig, cap_id in (("add_cap_re_conduct", "cap_re_conduct"), ("add_cap_re_notes", "cap_re_notes"),
                            ("add_cap_re_memos", "cap_re_memos"), ("add_cap_fin_review", "cap_fin_review"),
                            ("add_cap_pillar_board", "cap_pillar_board"), ("add_cap_re_lifepass", "cap_re_lifepass"),
                            ("add_cap_ops_problems", "cap_ops_problems"), ("add_cap_fin_18", "cap_fin_18"), ("add_cap_fin_19", "cap_fin_19"), ("add_cap_fin_20", "cap_fin_20"), ("add_cap_sch_04", "cap_sch_04"), ("add_cap_sch_05", "cap_sch_05"), ("add_cap_sch_06", "cap_sch_06"), ("add_cap_sch_07", "cap_sch_07"), ("add_cap_people", "cap_people"), ("add_cap_sms_log", "cap_sms_log"), ("add_cap_fin_ncn_trend", "cap_fin_ncn_trend"), ("add_cap_site_staff", "cap_site_staff")):
            if mig in doc.get("migrations", []):
                continue
            tpl = doc.get("capabilities_template", [])
            if not any(c.get("id") == cap_id for c in tpl):
                new = next(c for c in _default_schema()["capabilities_template"] if c["id"] == cap_id)
                anchor = "cap_fin_04" if cap_id.startswith("cap_fin") else "cap_p1" if cap_id == "cap_pillar_board" else "cap_sch_03" if cap_id in ("cap_sch_04", "cap_sch_05") else "cap_21" if cap_id in ("cap_sms_log", "cap_site_staff") else "cap_re_sa"
                at = next((i for i, c in enumerate(tpl) if c.get("id") == anchor), len(tpl))
                tpl.insert(at, new)
            doc["capabilities_template"] = tpl
            doc["migrations"] = [*doc.get("migrations", []), mig]
            await db.nex_os_schema.update_one({"version": 1}, {"$set": {"capabilities_template": doc.get("capabilities_template", []),
                                                                       "migrations": doc["migrations"]}})
        if "docs_simplify" not in doc.get("migrations", []):
            tpl = doc.get("capabilities_template", [])
            old = ("cap_doc_01", "cap_doc_02", "cap_doc_03", "cap_doc_04", "cap_doc_05")
            at = next((i for i, c in enumerate(tpl) if c.get("id") in old), len(tpl))
            tpl = [c for c in tpl if c.get("id") not in old]
            if not any(c.get("id") == "cap_doc_center" for c in tpl):
                tpl.insert(min(at, len(tpl)), next(c for c in _default_schema()["capabilities_template"] if c["id"] == "cap_doc_center"))
            doc["capabilities_template"] = tpl
            doc["migrations"] = [*doc.get("migrations", []), "docs_simplify"]
            await db.nex_os_schema.update_one({"version": 1}, {"$set": {"capabilities_template": tpl, "migrations": doc["migrations"]}})
        if "fin_report_flow" not in doc.get("migrations", []):
            fresh = next(c for c in _default_schema()["capabilities_template"] if c["id"] == "cap_fin_15")
            tpl = [fresh if c.get("id") == "cap_fin_15" else c for c in doc.get("capabilities_template", [])]
            doc["capabilities_template"] = tpl
            doc["migrations"] = [*doc.get("migrations", []), "fin_report_flow"]
        if "sch_04_copy" not in doc.get("migrations", []):
            fresh = next(c for c in _default_schema()["capabilities_template"] if c["id"] == "cap_sch_04")
            tpl = [fresh if c.get("id") == "cap_sch_04" else c for c in doc.get("capabilities_template", [])]
            doc["capabilities_template"] = tpl
            doc["migrations"] = [*doc.get("migrations", []), "sch_04_copy"]
            await db.nex_os_schema.update_one({"version": 1}, {"$set": {"capabilities_template": tpl, "migrations": doc["migrations"]}})
        return doc

    async def _load_vertical(vertical_id: str) -> Tuple[Dict[str, Any], Dict[str, Any]]:
        doc = await _get_schema()
        for v in doc.get("verticals", []):
            if v.get("id") == vertical_id:
                return v, doc
        raise HTTPException(status_code=404, detail=f"Vertical '{vertical_id}' not found")

    # ─── Schema ───────────────────────────────────────────────
    @public.get("/schema")
    async def public_schema():
        doc = await _get_schema()
        template = doc.get("capabilities_template", [])
        expanded = [{**v, "capabilities": _caps_for(v, template)} for v in doc.get("verticals", [])]
        return {"schema": {**doc, "verticals": expanded}}

    @admin.get("/schema")
    async def admin_schema(_=Depends(get_current_user)):
        doc = await _get_schema()
        template = doc.get("capabilities_template", [])
        expanded = [{**v, "capabilities": _caps_for(v, template)} for v in doc.get("verticals", [])]
        return {"schema": {**doc, "verticals": expanded}}

    @admin.put("/schema")
    async def admin_replace_schema(payload: SchemaIn, current=Depends(require_partner)):
        incoming = payload.schema_
        if not isinstance(incoming, dict) or "verticals" not in incoming:
            raise HTTPException(status_code=400, detail="Invalid schema payload")
        incoming["version"] = 1
        incoming["schema_version"] = SCHEMA_VERSION
        incoming["updated_at"] = _now_iso()
        incoming["updated_by"] = current["email"]
        # The 20-capability grid is a single universal template; per-vertical
        # `capabilities` arrays served on GET are derived, not stored. Strip
        # any mirror that the frontend echoed back so we don't cache stale
        # copies that would shadow future template edits.
        for v in incoming.get("verticals", []) or []:
            v.pop("capabilities", None)
        await db.nex_os_schema.update_one({"version": 1}, {"$set": incoming}, upsert=True)
        saved = await db.nex_os_schema.find_one({"version": 1}, {"_id": 0})
        return {"success": True, "schema": saved}

    @admin.post("/schema/reset")
    async def admin_reset_schema(current=Depends(require_partner)):
        fresh = _default_schema()
        fresh["updated_by"] = current["email"]
        await db.nex_os_schema.replace_one({"version": 1}, fresh, upsert=True)
        return {"success": True, "schema": fresh}

    # ─── LIVE / SANDBOX data endpoints ────────────────────────
    @public.get("/ops-kpis")
    async def public_ops_kpis():
        """Platform-wide ops metrics — never scoped to a vertical."""
        return {"kpis": await _ops_kpis(db)}

    @public.get("/capability-metrics")
    async def public_capability_metrics():
        """Real per-tile counts + a rolled-up `is_live` flag so the OS can
        render ACTIVE / STANDBY badges with actual numbers instead of static
        schema labels. Every count is a best-effort DB query — a missing
        collection or aggregation error yields 0 without failing the whole
        response."""
        async def safe_count(coll, q=None):
            try:
                return await coll.count_documents(q or {})
            except Exception:
                return 0

        # ---- Parallel counts ------------------------------------------------
        briefs_new     = await safe_count(db.friction_audits, {"status": "new", "archived": {"$ne": True}})
        briefs_all     = await safe_count(db.friction_audits, {"archived": {"$ne": True}})
        contacts       = await safe_count(db.crm_contacts)
        previews       = await safe_count(db.previews, {"status": {"$ne": "archived"}})
        documents      = await safe_count(db.documents)
        users_count    = await safe_count(db.users)
        fin_rows       = await safe_count(db.fin_transactions)
        fin_pc_pending = await safe_count(db.fin_paychecks, {"status": "pending_verification"})
        fin_sv_pending = await safe_count(db.fin_savings_requests, {"status": "pending"})
        fin_pen_open   = await safe_count(db.fin_penalties, {"status": "issued"})
        fin_inv_open   = await safe_count(db.fin_invoices, {"status": {"$in": ["submitted", "approved"]}})
        _active_ids    = await db.re_residents.distinct("id", {"status": "active"})
        lp_out         = await safe_count(db.re_campus_checkouts, {"returned_at": None, "left_at": {"$gte": (datetime.now(timezone.utc) - timedelta(hours=24)).isoformat()}})
        pillar_review  = await safe_count(db.re_pillar_assignments, {"status": "resident_submitted", "archived": {"$ne": True}, "resident_id": {"$in": _active_ids}})
        from finance_engine.obligations import summarize_obligations
        from finance_engine.pay_source import board as _pay_source_board
        from finance_engine.session_payouts import payout_summary
        fin_po   = await payout_summary(db)
        fin_rent = await summarize_obligations(db, "rent_roll", "rent_roll", "payment")
        fin_fee  = await summarize_obligations(db, "program_fees", "program_fee", "fee")
        from finance_engine.workflow import count_sum
        fin_wf = [(cid, lbl, await count_sum(db, coll, {"status": st}, fld)) for cid, lbl, coll, st, fld in (
            ("cap_fin_09", "PENDING", "staff_expenses", "submitted", "amount"),
            ("cap_fin_10", "ACTIVE", "director_credits", "active", "amount"),
            ("cap_fin_11", "PENDING", "fund_requests", "pending", "amount_requested"),
            ("cap_fin_12", "TO PAY", "payroll", "approved", "total_net"),
            ("cap_fin_14", "PENDING", "agency_distributions", "pending", "amount"),
            ("cap_fin_17", "UNRECONCILED", "bank_ledger", "unreconciled", "amount"))]
        _fund_pending = next(v["count"] for cid, _l, v in fin_wf if cid == "cap_fin_11")
        _ps = (await _pay_source_board(db))["counts"]
        fin_ch_open    = await safe_count(db.fin_clearinghouse, {"status": "open"})
        fin_ch_flag    = await safe_count(db.fin_clearinghouse, {"status": "flagged"})
        from partner_engine.sponsorships import sponsorship_totals
        par_pending = await safe_count(db.par_partners, {"status": "pending"})
        re_intake_open = await safe_count(db.re_residents, {"status": "active", "intake_status": {"$ne": "complete"}})
        re_ck_sub = await safe_count(db.re_checkins, {"status": "submitted"})
        try:
            from problems import open_count  # noqa: PLC0415
            problems_open = await open_count(db)
        except Exception:  # noqa: BLE001
            problems_open = 0
        re_docs = await safe_count(db.re_documents, {"status": "active"})
        re_props = await safe_count(db.re_properties, {"status": {"$ne": "inactive"}})
        re_rooms = await safe_count(db.re_room_assignments, {"status": "active"})
        re_inc = await safe_count(db.re_incidents, {"status": {"$in": ["open", "escalated"]}})
        par_asg     = await safe_count(db.par_assignments, {"status": "active"})
        par_ref     = await safe_count(db.par_referrals, {"status": {"$in": ["submitted", "reviewing"]}})
        par_sp      = await sponsorship_totals(db)
        from doc_engine.vault import doc_stats
        dst = await doc_stats(db)
        from sch_engine.events import sch_stats
        sst = await sch_stats(db)
        sms_msgs       = await safe_count(db.sms_message_logs)
        distributions  = await safe_count(db.distributions)
        paid_briefs    = await safe_count(db.friction_audits, {"status": "paid"})

        def pill(n, singular, plural=None):
            plural = plural or f"{singular}s"
            return f"{n} {singular if n == 1 else plural}".upper()

        # Each entry: { metric: str, is_live: bool }
        # is_live is TRUE when a real count > 0 OR when the module is a
        # first-class integration (Stripe, Analytics, etc). Everything else
        # falls back to STANDBY.
        return {"metrics": {
            "cap_01": {"metric": pill(briefs_new, "new brief"),     "is_live": briefs_new > 0},
            "cap_02": {"metric": "FORM → CRM · READY",              "is_live": True},
            "cap_03": {"metric": pill(contacts, "contact"),          "is_live": contacts > 0},
            "cap_04": {"metric": pill(paid_briefs, "payment"),       "is_live": True},
            "cap_fin_05": {"metric": f"{fin_inv_open} OPEN",          "is_live": True},
            "cap_pillar_board": {"metric": f"{pillar_review} TO REVIEW", "is_live": True},
            "cap_re_lifepass": {"metric": f"{lp_out} OFF PROPERTY", "is_live": True},
            "cap_fin_06": {"metric": f"{fin_po['approved_count']} TO PAY · ${fin_po['approved_total']:,.0f} · {fin_po['checkins']['counted']} CHECK-INS · ${fin_po['checkins']['program_cost']:,.0f} COST · ${fin_po['checkins']['in_kind']:,.0f} IN-KIND", "is_live": True},
            "cap_fin_07": {"metric": f"{fin_rent['overdue_count']} OVERDUE · ${fin_rent['overdue_balance']:,.0f}", "is_live": True},
            "cap_par_01": {"metric": f"{par_pending} PENDING INVITES", "is_live": True},
            "cap_par_02": {"metric": f"{par_asg} ACTIVE", "is_live": True},
            "cap_par_03": {"metric": f"{par_ref} TO REVIEW", "is_live": True},
            "cap_par_04": {"metric": f"{par_sp['count']} ACTIVE · ${par_sp['monthly']:,.0f}/MO", "is_live": True},
            "cap_par_05": {"metric": "AGGREGATE ONLY", "is_live": True},
            "cap_doc_center": {"metric": f"{await db.doc_requests.count_documents({'status': 'pending'})} WAITING TO SIGN", "is_live": True},
            "cap_doc_02": {"metric": f"{dst['open_drafts']} IN DRAFT / REVIEW", "is_live": True},
            "cap_doc_03": {"metric": f"{dst['pending_assignments']} PENDING", "is_live": True},
            "cap_doc_04": {"metric": f"{dst['pending_signatures']} AWAITING SIGNATURE", "is_live": True},
            "cap_doc_05": {"metric": "READ-ONLY VAULT", "is_live": True},
            "cap_sch_01": {"metric": f"{sst['upcoming_7d']} IN NEXT 7 DAYS", "is_live": True},
            "cap_sch_02": {"metric": f"{sst['with_conflicts']} WITH EXCEPTIONS", "is_live": True},
            "cap_sch_03": {"metric": f"{sst['audit_rows']} AUDIT ROWS", "is_live": True},
            "cap_sch_04": {"metric": "TAP BLOCKS TO BOOK", "is_live": True},
            "cap_sch_05": {"metric": f"{await db.sch_comm_cards.count_documents({'archived': {'$ne': True}})} ACTIVE PROJECTS", "is_live": True},
            "cap_fin_15": {"metric": "MONTHLY FLOW · PDF", "is_live": True},
            "cap_fin_16": {"metric": "LIVE SNAPSHOT", "is_live": True},
            "cap_fin_13": {"metric": f"{fin_ch_open} OPEN · {fin_ch_flag} FLAGGED", "is_live": True},
            "cap_fin_08": {"metric": f"{fin_fee['open_count']} OPEN · ${fin_fee['open_balance']:,.0f}", "is_live": True},
            **{cid: {"metric": f"{v['count']} {lbl} · ${v['amount']:,.0f}", "is_live": True} for cid, lbl, v in fin_wf},
            "cap_06": {"metric": pill(previews, "live landing"),     "is_live": previews > 0},
            "cap_07": {"metric": "STREAMING · LIVE",                 "is_live": True},
            "cap_08": {"metric": "SCHEMA-DRIVEN",                    "is_live": True},
            "cap_09": {"metric": "WIP · Q2",                         "is_live": False},
            "cap_10": {"metric": pill(users_count, "seat"),          "is_live": users_count > 0},
            "cap_11": {"metric": "EDITABLE · LIVE",                  "is_live": True},
            "cap_12": {"metric": "QUEUED · Q2",                      "is_live": False},
            "cap_13": {"metric": pill(sms_msgs, "message"),          "is_live": True},
            "cap_14": {"metric": pill(documents, "document"),        "is_live": documents > 0},
            "cap_15": {"metric": pill(contacts, "record"),           "is_live": contacts > 0},
            "cap_re_intake": {"metric": f"{re_intake_open} INTAKES OPEN", "is_live": True},
            "cap_re_checkin": {"metric": f"{re_ck_sub} TO REVIEW", "is_live": True},
            "cap_re_docs": {"metric": f"{re_docs} ACTIVE DOCS", "is_live": True},
            "cap_re_sa": {"metric": "SUPER ADMIN", "is_live": True},
            "cap_ops_problems": {"metric": f"{problems_open} OPEN", "is_live": True},
            "cap_re_properties": {"metric": f"{re_props} ACTIVE PROPERTIES", "is_live": True},
            "cap_re_room_assignments": {"metric": f"{re_rooms} HOUSED", "is_live": True},
            "cap_re_incidents": {"metric": f"{re_inc} OPEN / ESCALATED", "is_live": True},
            "cap_fin_01": {"metric": pill(fin_rows, "ledger row"),   "is_live": True},
            "cap_fin_02": {"metric": f"{fin_pc_pending} TO VERIFY",   "is_live": True},
            "cap_fin_review": {"metric": f"{_ps['invoiced']} INVOICED · {_ps['self_logs']} SELF-LOGS · {_ps['missing']} MISSING", "is_live": True},
            "cap_fin_res_actions": {"metric": _res_actions_summary(fin_pc_pending, fin_sv_pending + _fund_pending, fin_pen_open, _ps["missing"]), "is_live": True},
            "cap_fin_03": {"metric": f"{fin_sv_pending} PENDING",     "is_live": True},
            "cap_fin_04": {"metric": f"{fin_pen_open} OPEN",          "is_live": True},
            "cap_18": {"metric": pill(distributions, "distribution"),"is_live": distributions > 0},
            "cap_19": {"metric": "QUEUED · Q3",                      "is_live": False},
            "cap_20": {"metric": "WIP · Q3",                         "is_live": False},
        }}

    @public.get("/kpis")
    async def public_kpis(
        vertical: str = Query(...),
        mode: str = Query("live", pattern="^(live|sandbox)$"),
        period: str = Query("30d", pattern="^(week|month|all|30d)$"),
        at: Optional[str] = Query(None, max_length=10),
        authorization: Optional[str] = Header(None),
    ):
        v, _ = await _load_vertical(vertical)
        if mode == "sandbox":
            kpis = [{
                "id": k["id"], "label": k.get("label", ""), "icon": k.get("icon", "dot"),
                "format": k.get("format", "int"),
                "value": k.get("value") if k.get("value") is not None else k.get("demo"),
                "delta": None, "tone": "up", "is_live": True,
            } for k in v.get("kpis", [])]
            return {"vertical": vertical, "mode": "sandbox", "kpis": kpis}

        if vertical == PILLAR_VERTICAL_ID:
            return {"vertical": vertical, "mode": "live", "kpis": await _pillar_kpis(db)}
        if vertical == "finance_engine":
            await _sa_period(period, authorization)
            return {"vertical": vertical, "mode": "live", "kpis": await _fin_kpis(db, period, at), "period": period}
        if vertical == SCH_VERTICAL_ID:
            from sch_engine.events import sch_stats
            st = await sch_stats(db)
            vals = [st["today"], st["upcoming_7d"], st["with_conflicts"], st["audit_rows"]]
            return {"vertical": vertical, "mode": "live", "kpis": [
                {**k, "value": val, "delta": None, "tone": "up", "is_live": True} for k, val in zip(v.get("kpis", []), vals)]}
        if vertical == DOC_VERTICAL_ID:
            from doc_engine.vault import doc_stats
            st = await doc_stats(db)
            vals = [st["active_templates"], st["open_drafts"], st["pending_assignments"], st["pending_signatures"]]
            return {"vertical": vertical, "mode": "live", "kpis": [
                {**k, "value": val, "delta": None, "tone": "up", "is_live": True} for k, val in zip(v.get("kpis", []), vals)]}
        ef = _engine_filter(vertical)
        if ef is None:
            return {"vertical": vertical, "mode": "live", "kpis": []}
        kpis = await _live_kpis(db, ef, v.get("kpis", []))
        return {"vertical": vertical, "mode": "live", "kpis": kpis}

    @public.get("/live-feed")
    async def public_live_feed(
        vertical: str = Query(...),
        mode: str = Query("live", pattern="^(live|sandbox)$"),
        period: str = Query("all", pattern="^(week|month|all|30d)$"),
        at: Optional[str] = Query(None, max_length=10),
        authorization: Optional[str] = Header(None),
    ):
        v, _ = await _load_vertical(vertical)
        if mode == "sandbox":
            return {"vertical": vertical, "mode": "sandbox", "events": v.get("live_feed_events", [])}

        ef = _engine_filter(vertical)
        if ef is None:
            return {"vertical": vertical, "mode": "live", "events": []}
        events = await _live_feed(db, ef)
        if vertical == "finance_engine":
            await _sa_period(period if period != "all" else "week", authorization)
        if vertical == "finance_engine" and period in ("week", "month"):  # Pulse toggle: only entries inside the picked range
            from finance_engine.flow import et_bounds, named_range  # noqa: PLC0415
            rg = named_range(period, at)
            b = et_bounds(rg["from"], rg["to"])["created_at"]
            if not rg["current"]:  # a past period: pull that period's own latest entries
                events = await _live_feed(db, ef, fin_range=b)
            events = [e for e in events if b["$gte"] <= (e.get("ts") or "") < b["$lt"]]
            if not events:
                return {"vertical": vertical, "mode": "live", "events": [], "period": period}
        if not events:
            events = [{
                "id": f"empty_{vertical}",
                "time": "—",
                "event": "No activity yet",
                "details": f"{v.get('label', vertical)} activity will stream here as it lands.",
                "status": "info",
            }]
        return {"vertical": vertical, "mode": "live", "events": events}

    @public.get("/step-counts")
    async def public_step_counts(
        vertical: str = Query(...),
        mode: str = Query("live", pattern="^(live|sandbox)$"),
    ):
        v, _ = await _load_vertical(vertical)
        if mode == "sandbox":
            return {
                "vertical": vertical, "mode": "sandbox",
                "badges": {s["id"]: s.get("status_badge") or "—" for s in v.get("steps", [])},
            }
        ef = _engine_filter(vertical)
        if ef is None:
            return {"vertical": vertical, "mode": "live", "badges": {s["id"]: "—" for s in v.get("steps", [])}}
        counts = await _live_step_counts(db, ef)
        return {
            "vertical": vertical, "mode": "live",
            "badges": {sid: _format_step_badge(sid, c) for sid, c in counts.items()},
        }

    @public.get("/step-records")
    async def public_step_records(
        vertical: str = Query(...),
        step: str = Query(...),
        mode: str = Query("live", pattern="^(live|sandbox)$"),
        archived: bool = Query(False, description="Return archived records instead of active ones"),
    ):
        v, _ = await _load_vertical(vertical)
        step_def = next((s for s in v.get("steps", []) if s.get("id") == step), None)
        if not step_def:
            raise HTTPException(status_code=404, detail=f"Step '{step}' not found")

        records: List[Dict[str, Any]] = []
        ef = _engine_filter(vertical)

        if mode == "live" and ef is not None:
            base = {**ef}
            if archived:
                base["archived"] = True
            else:
                base["archived"] = {"$ne": True}
            queries = {
                "01": {**base, "status": "new"},
                "02": {**base, "status": "new"},
                "03": {**base, "status": "new", "friction_score": {"$gte": 80}},
                "04": {**base, "status": "accepted", "stripe_session_id": {"$ne": None}},
                "05": {**base, "status": "accepted", "payment_status": {"$ne": "paid"}},
                "06": {**base, "status": "paid"},
                "07": {**base, "status": "paid"},
                "08": {**base, "status": "paid"},
                "09": {**base, "status": "paid"},
                "10": {**base, "status": "paid"},
            }
            q = queries.get(step, {**base})
            try:
                cursor = db.friction_audits.find(q, {
                    "_id": 0, "id": 1, "business_name": 1, "full_name": 1,
                    "email": 1, "industry": 1, "friction_score": 1, "status": 1,
                    "submitted_at": 1, "engine_recommendation": 1, "notes": 1,
                }).sort("submitted_at", -1).limit(50)
                async for row in cursor:
                    engine_note = ""
                    # In ALL ENGINES view, show which engine each record belongs to.
                    if not ef and row.get("engine_recommendation"):
                        engine_note = f" · {row['engine_recommendation']}"
                    records.append({
                        "id":         row.get("id"),
                        "label":      row.get("business_name") or row.get("full_name") or "Untitled",
                        "sub":        f"{row.get('full_name','')} · {row.get('industry','')} · score {row.get('friction_score','?')}/100{engine_note}",
                        "at":         row.get("submitted_at"),
                        "brief_id":   row.get("id"),
                        "email":      row.get("email"),
                        "full_name":  row.get("full_name"),
                        "business_name": row.get("business_name"),
                        "notes":      row.get("notes", ""),
                        "status":     row.get("status"),
                    })
            except Exception:
                pass

        # NOTE: no more "Sample 1/2/3" placeholders. If there are no real
        # records at this step, we return an empty list and the frontend
        # shows a proper empty state with a `+ New Brief` CTA.

        return {
            "vertical":     vertical,
            "mode":         mode,
            "step":         step,
            "step_title":   step_def.get("title"),
            "status_badge": step_def.get("status_badge"),
            "coaching":     step_def.get("coaching"),
            "score":        step_def.get("score", 10),
            "cta":          step_def.get("cta", "Open"),
            "archived":     archived,
            "records":      records,
        }

    # ─── Record CRUD (admin only) ─────────────────────────────────────
    # Every step-records row wraps a `friction_audits` document. These
    # endpoints let the OS edit the wrapping record directly and propagate
    # any name change to every collection that denormalizes it: crm_contacts
    # (by email), crm_timeline_events (by brief_id or contact email), and
    # bills (by contact email). The friction_audits doc is the source of
    # truth; other collections carry a cached name that we keep in sync.

    async def _propagate_contact_rename(email: Optional[str], patch: Dict[str, Any], actor_email: str):
        """When a brief's contact name/email/business changes, sync every
        surface that references it so /admin/contacts, /admin/briefs, timeline
        events, and invoices all agree. Silently skips collections that don't
        exist (idempotent). Any error on a downstream write is logged, not
        raised, so a partial sync never blocks the primary save."""
        if not email:
            return {"synced": []}
        touched: List[str] = []
        contact_patch: Dict[str, Any] = {}
        if patch.get("full_name"):      contact_patch["full_name"] = patch["full_name"]
        if patch.get("business_name"):  contact_patch["business_name"] = patch["business_name"]
        if patch.get("email"):          contact_patch["email"] = patch["email"]

        try:
            if contact_patch:
                r = await db.crm_contacts.update_many({"email": email}, {"$set": contact_patch})
                if r.modified_count: touched.append(f"crm_contacts:{r.modified_count}")
        except Exception: pass

        try:
            if contact_patch.get("full_name") or contact_patch.get("business_name"):
                r = await db.crm_timeline_events.update_many(
                    {"contact_email": email},
                    {"$set": {k: v for k, v in {
                        "contact_name":      contact_patch.get("full_name"),
                        "contact_business":  contact_patch.get("business_name"),
                    }.items() if v is not None}},
                )
                if r.modified_count: touched.append(f"crm_timeline_events:{r.modified_count}")
        except Exception: pass

        try:
            if contact_patch.get("full_name") or contact_patch.get("business_name"):
                r = await db.bills.update_many(
                    {"contact_email": email},
                    {"$set": {k: v for k, v in {
                        "contact_name":     contact_patch.get("full_name"),
                        "contact_business": contact_patch.get("business_name"),
                    }.items() if v is not None}},
                )
                if r.modified_count: touched.append(f"bills:{r.modified_count}")
        except Exception: pass

        # Timeline-log the rename so it's auditable.
        try:
            await db.crm_timeline_events.insert_one({
                "id":            str(uuid.uuid4()),
                "contact_email": email,
                "kind":          "record_updated",
                "message":       f"Record renamed by {actor_email}",
                "meta":          {"patch": contact_patch, "propagated_to": touched},
                "created_at":    _now_iso(),
            })
        except Exception: pass

        return {"synced": touched}

    @admin.put("/records/{brief_id}")
    async def update_record(brief_id: str, payload: RecordPatch, current=Depends(require_partner)):
        rec = await db.friction_audits.find_one({"id": brief_id})
        if not rec:
            raise HTTPException(status_code=404, detail="Record not found")
        patch = {k: v for k, v in payload.dict(exclude_unset=True).items() if v is not None}
        if not patch:
            raise HTTPException(status_code=400, detail="Nothing to update")
        patch["updated_at"] = _now_iso()
        patch["updated_by"] = current["email"]
        await db.friction_audits.update_one({"id": brief_id}, {"$set": patch})
        synced = await _propagate_contact_rename(
            payload.email or rec.get("email"),
            patch,
            current["email"],
        )
        saved = await db.friction_audits.find_one({"id": brief_id}, {"_id": 0})
        return {"record": saved, "propagation": synced}

    @admin.delete("/records/{brief_id}")
    async def archive_record(brief_id: str, current=Depends(require_partner)):
        r = await db.friction_audits.update_one(
            {"id": brief_id},
            {"$set": {"archived": True, "archived_at": _now_iso(), "archived_by": current["email"]}},
        )
        if r.matched_count == 0:
            raise HTTPException(status_code=404, detail="Record not found")
        return {"success": True, "archived": True}

    @admin.post("/records/{brief_id}/unarchive")
    async def unarchive_record(brief_id: str, current=Depends(require_partner)):
        r = await db.friction_audits.update_one(
            {"id": brief_id},
            {"$set": {"archived": False, "unarchived_at": _now_iso(), "unarchived_by": current["email"]}},
        )
        if r.matched_count == 0:
            raise HTTPException(status_code=404, detail="Record not found")
        return {"success": True, "archived": False}

    # ─── Conflict detector ────────────────────────────────────────────
    # Scans every collection that stores a contact name and returns the
    # canonical vs conflicting values grouped by email. The frontend surfaces
    # these as a banner and lets the operator pick a canonical value; the
    # confirm endpoint below then broadcasts it everywhere.
    @admin.get("/conflicts")
    async def list_conflicts(current=Depends(require_partner)):
        try:
            groups: Dict[str, Dict[str, Any]] = {}
            async for c in db.crm_contacts.find({}, {"_id": 0, "email": 1, "full_name": 1, "business_name": 1}):
                em = (c.get("email") or "").lower().strip()
                if not em: continue
                groups.setdefault(em, {"email": em, "names": set(), "businesses": set(), "sources": set()})
                if c.get("full_name"):     groups[em]["names"].add(c["full_name"])
                if c.get("business_name"): groups[em]["businesses"].add(c["business_name"])
                groups[em]["sources"].add("crm_contacts")
            async for c in db.friction_audits.find({}, {"_id": 0, "email": 1, "full_name": 1, "business_name": 1}):
                em = (c.get("email") or "").lower().strip()
                if not em: continue
                groups.setdefault(em, {"email": em, "names": set(), "businesses": set(), "sources": set()})
                if c.get("full_name"):     groups[em]["names"].add(c["full_name"])
                if c.get("business_name"): groups[em]["businesses"].add(c["business_name"])
                groups[em]["sources"].add("friction_audits")
            async for c in db.bills.find({}, {"_id": 0, "contact_email": 1, "contact_name": 1, "contact_business": 1}):
                em = (c.get("contact_email") or "").lower().strip()
                if not em: continue
                groups.setdefault(em, {"email": em, "names": set(), "businesses": set(), "sources": set()})
                if c.get("contact_name"):     groups[em]["names"].add(c["contact_name"])
                if c.get("contact_business"): groups[em]["businesses"].add(c["contact_business"])
                groups[em]["sources"].add("bills")

            conflicts = []
            for em, g in groups.items():
                if len(g["names"]) > 1 or len(g["businesses"]) > 1:
                    conflicts.append({
                        "email":     em,
                        "names":     sorted(g["names"]),
                        "businesses":sorted(g["businesses"]),
                        "sources":   sorted(g["sources"]),
                    })
            return {"conflicts": conflicts, "count": len(conflicts)}
        except Exception as e:
            return {"conflicts": [], "count": 0, "error": str(e)}

    class ConflictResolveIn(BaseModel):
        email:              str
        canonical_name:     Optional[str] = None
        canonical_business: Optional[str] = None

    @admin.post("/conflicts/resolve")
    async def resolve_conflict(payload: ConflictResolveIn, current=Depends(require_partner)):
        em = payload.email.lower().strip()
        patch: Dict[str, Any] = {}
        if payload.canonical_name:     patch["full_name"] = payload.canonical_name
        if payload.canonical_business: patch["business_name"] = payload.canonical_business
        if not patch:
            raise HTTPException(status_code=400, detail="Provide canonical_name or canonical_business")
        try:
            await db.friction_audits.update_many({"email": em}, {"$set": patch})
            await db.crm_contacts.update_many({"email": em}, {"$set": patch})
            await db.crm_timeline_events.update_many(
                {"contact_email": em},
                {"$set": {k: v for k, v in {
                    "contact_name": patch.get("full_name"),
                    "contact_business": patch.get("business_name"),
                }.items() if v is not None}},
            )
            await db.bills.update_many(
                {"contact_email": em},
                {"$set": {k: v for k, v in {
                    "contact_name": patch.get("full_name"),
                    "contact_business": patch.get("business_name"),
                }.items() if v is not None}},
            )
        except Exception as e:
            raise HTTPException(status_code=500, detail=f"Propagation failed: {e}")
        return {"success": True, "email": em, "canonical": patch}

    return public, admin


# ============================================================
# STARTUP — seed / migrate
# ============================================================
RESIDENT_ACTION_CAPS = ["cap_fin_11", "cap_fin_02", "cap_fin_review", "cap_fin_01", "cap_fin_03", "cap_fin_04", "cap_fin_ncn_trend"]
RESIDENT_ACTIONS_ID = "cap_fin_res_actions"


def _res_actions_summary(to_verify: int, pending: int, open_: int, missing: int) -> str:
    parts = [f"{n} {label}" for n, label in ((to_verify, "to verify"), (pending, "pending"), (open_, "open"), (missing, "missing")) if n > 0]
    return " · ".join(parts) or "All clear"


def migrate_order(order: list) -> list:
    """Saved card order: the Resident Actions folder takes the place of the first of its six cards; the others drop out."""
    if not order or RESIDENT_ACTIONS_ID in order:
        return order
    if not any(c in RESIDENT_ACTION_CAPS for c in order):
        i = order.index("cap_fin_05") if "cap_fin_05" in order else -1  # the six sat right before Landlord Invoicing
        return order if i < 0 else [*order[:i], RESIDENT_ACTIONS_ID, *order[i:]]
    out, placed = [], RESIDENT_ACTIONS_ID in order
    for c in order:
        if c in RESIDENT_ACTION_CAPS:
            if not placed:
                out.append(RESIDENT_ACTIONS_ID)
                placed = True
            continue
        out.append(c)
    return out


async def _migrate_resident_actions(db) -> None:
    async for d in db.nex_user_layouts.find({"order": {"$in": [*RESIDENT_ACTION_CAPS, "cap_fin_05"], "$nin": [RESIDENT_ACTIONS_ID]}}, {"_id": 0, "user_id": 1, "order": 1}):
        await db.nex_user_layouts.update_one({"user_id": d["user_id"]}, {"$set": {"order": migrate_order(d["order"]), "resident_actions_migrated_at": _now_iso()}})


async def ensure_nex_os_schema(db) -> None:
    await _migrate_resident_actions(db)
    existing = await db.nex_os_schema.find_one({"version": 1}, {"_id": 0})
    if not existing or existing.get("schema_version") != SCHEMA_VERSION:
        await db.nex_os_schema.replace_one({"version": 1}, _default_schema(), upsert=True)
        return

    # Non-destructive migration: merge new fields onto the persisted template
    # so we can add build_tier / est_credits and reorder without wiping the
    # user's label edits, notes, or audit trail. Runs every boot; noop when
    # the template is already up to date.
    fresh_tpl = _capabilities_template()
    fresh_ids_in_order = [c["id"] for c in fresh_tpl]
    fresh_by_id = {c["id"]: c for c in fresh_tpl}
    persisted_tpl = existing.get("capabilities_template") or []
    persisted_by_id = {c.get("id"): c for c in persisted_tpl if c.get("id")}

    need_write = False
    merged: List[Dict[str, Any]] = []
    for cap_id in fresh_ids_in_order:
        fresh = fresh_by_id[cap_id]
        current = persisted_by_id.get(cap_id) or {}
        # Merge policy: keep every field the operator has ever edited (label,
        # status, tone, description, modal_kind, href, notes, audit); pull
        # build_tier / est_credits from the fresh template as source of truth.
        merged_entry = {**fresh, **current}
        if cap_id == "cap_02" and current.get("modal_kind") == "resident_intake":
            merged_entry.update({k: fresh[k] for k in ("label", "status", "description", "modal_kind", "href")})
            need_write = True
        if cap_id == "cap_16" and current.get("modal_kind") == "open_module":
            merged_entry.update({k: fresh[k] for k in ("status", "icon", "description", "modal_kind", "href")})
            need_write = True
        merged_entry.pop("vertical", None)
        merged_entry["vertical_id"] = fresh["vertical_id"]
        if fresh["vertical_id"] == "finance_engine" and current.get("modal_kind") != fresh["modal_kind"]:
            merged_entry["modal_kind"] = fresh["modal_kind"]
            need_write = True
        if current.get("vertical_id") != fresh["vertical_id"]:
            need_write = True
        merged_entry["build_tier"]  = fresh["build_tier"]
        merged_entry["est_credits"] = fresh["est_credits"]
        merged.append(merged_entry)
        if (current.get("build_tier") != fresh["build_tier"]
                or current.get("est_credits") != fresh["est_credits"]):
            need_write = True

    persisted_order = [c.get("id") for c in persisted_tpl]
    if persisted_order != fresh_ids_in_order:
        need_write = True

    if need_write:
        await db.nex_os_schema.update_one(
            {"version": 1},
            {"$set": {"capabilities_template": merged, "updated_at": _now_iso()}},
        )
    # Pillar Engine is a standalone vertical tab (after Resident Engine).
    stored_verticals = existing.get("verticals") or []
    if not any(v.get("id") == PILLAR_VERTICAL_ID for v in stored_verticals):
        fresh_v = next(v for v in _default_schema()["verticals"] if v["id"] == PILLAR_VERTICAL_ID)
        idx = next((i + 1 for i, v in enumerate(stored_verticals) if v.get("id") == "resident_engine"), len(stored_verticals))
        await db.nex_os_schema.update_one({"version": 1}, {"$set": {
            "verticals": stored_verticals[:idx] + [fresh_v] + stored_verticals[idx:], "updated_at": _now_iso()}})
