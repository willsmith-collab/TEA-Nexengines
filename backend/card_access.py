"""Per-person card access matrix: {card_id: 'view' | 'edit'} on users (staff and partner_user). Missing card = no access.
One config for what each action permission needs, one route→card table enforced on the server for every staff/partner request."""
import re
import time
import uuid
from datetime import datetime, timezone

from fastapi import HTTPException

LEVELS = ("view", "edit")
WRITE = ("POST", "PUT", "PATCH", "DELETE")
SA_ONLY = {"cap_re_sa", "cap_10", "cap_11", "cap_sms", "cap_sms_log", "cap_fin_17", "cap_fin_18", "cap_fin_19",
           "sys_admin_roi", "sys_admin_pillar_health", "sys_admin_lesson_voice", "sys_admin_archived_funds", "sys_admin_db"}  # never grantable to partners or vendors
VENDOR_BLOCKED = ("/api/re/", "/api/re-")  # vendors on the desk see resident data only through a granted card
PILLARS = ["cap_pillar_board", "cap_p1", "cap_p2", "cap_p3", "cap_p4"]
BANK, DEBT = "sys_admin_finance_bank", "sys_admin_finance_debt"
GRANT_ONLY = {BANK: "Bank", DEBT: "Debt"}  # never given automatically — a super admin turns them on per role or person (See and Edit)
FIN_ALL = ["cap_fin_res_actions", *[f"cap_fin_{i:02d}" for i in range(1, 19)], "cap_fin_review", "cap_18", "cap_19", "cap_04", "cap_25"]

# Action permission → cards it needs Edit on (an action works only when the permission AND Edit on one of these cards are both true).
STAFF_PERM_CARDS = {
    "move_money": ["cap_fin_res_actions", "cap_fin_01"],
    "ledger_corrections": ["cap_fin_01", "cap_fin_02", "cap_fin_review"],
    "void_ncn": ["cap_fin_04"],
    "defer_dues": ["cap_fin_res_actions", "cap_fin_01"],
    "manage_loans": ["cap_fin_res_actions", "cap_fin_01"],
    "pay_source_pins": ["cap_fin_review"],
    "case_manager": ["cap_00", "cap_re_notes", "cap_re_checkin", "cap_re_memos", "cap_re_conduct", "cap_re_intake", *PILLARS, "cap_sch_01", "cap_sch_04", "cap_sch_05"],
    "house_manager": ["cap_re_properties", "cap_re_room_assignments", "cap_re_incidents"],
    "cao": ["cap_re_properties", "cap_re_room_assignments", "cap_re_incidents"],
    "pmc": ["cap_doc_center", "cap_re_docs", "cap_people"],
    "archive_records": ["cap_00"],
    "move_people": ["cap_00"],
    "clear_mistakes": ["cap_ops_problems"],
    "problems_obsolete": ["cap_ops_problems"],
    "sms_manage": ["cap_sms"],
    "hard_delete_duplicates": ["cap_re_sa"],
}
# Permissions that only need See on a card (never grant Edit). view_resident_pin stays a separate special permission.
STAFF_PERM_VIEW = {"view_resident_phi": ["cap_00", "cap_re_intake", "cap_re_notes", "cap_re_docs", "cap_re_memos", "cap_re_checkin"],
                   "sms_view_log": ["cap_sms", "cap_sms_log"], "export_resident_contacts": ["cap_re_sa"], "view_ssn_dob": ["cap_00"]}
PARTNER_PERM_CARDS = {
    "submit_referrals": ["cap_par_03", "cap_re_intake"],
    "book_resident_sessions": ["cap_sch_01"],
    "manage_sponsorships": ["cap_par_04"],
}

# Where each action permission lives in the Access Matrix (the one place access is granted): permission -> its card.
STAFF_ACTION_HOME = {**{k: v[0] for k, v in STAFF_PERM_CARDS.items()}, **{k: v[0] for k, v in STAFF_PERM_VIEW.items()},
                     "view_resident_phi": "cap_re_intake", "view_resident_pin": "cap_00", "memo_ai_draft": "cap_re_memos", "set_login_pin": "cap_10",
                     "manage_contract_vendors": "cap_10", "financial_admin": "cap_fin_20", "assign_partners": "cap_00", "house_manager": "cap_re_properties",
                     "cao": "cap_re_properties", "pmc": "cap_doc_center", "archive_records": "cap_00", "move_people": "cap_00",
                     "start_checkin_session": "cap_re_checkin", "review_checkins": "cap_re_checkin", "hand_out_cash": "cap_fin_02", "paycheck_corrections": "cap_fin_02",
                     "paycheck_take_down": "cap_fin_02", "tea_stipend": "cap_fin_05", "reverse_vendor_check": "cap_fin_05", "transport_roster": "cap_sch_06",
                     "transport_texts": "cap_sch_06", "sch_pmc_cards": "cap_sch_05"}
PARTNER_ACTION_HOME = {"view_resident_profile": "cap_00", "view_resident_pillar": "cap_00", "view_resident_phi": "cap_re_intake", "view_resident_finance": "cap_00",
                       "view_agency_distributions": "cap_par_05", "view_program_stats": "cap_par_05", "submit_referrals": "cap_par_03", "manage_sponsorships": "cap_par_04",
                       "access_all_residents": "cap_00", "book_resident_sessions": "cap_sch_01", "view_schedule": "cap_sch_01", "view_tasks": "cap_sch_01",
                       "view_documents": "cap_doc_center", "view_ssn_dob": "cap_00"}

# What a person sees inside a card (plain words for the matrix).
CARD_SECTIONS = {
    "cap_00": ["Resident roster", "Profile", "Phase", "Notes", "Memos", "Documents", "Check-ins", "Financial", "Calendar"],
    "cap_re_intake": ["Intake forms", "Personal, health and legal sections"], "cap_re_checkin": ["Weekly check-ins", "Sit-down sessions"],
    "cap_re_notes": ["Case notes"], "cap_re_memos": ["Memo board"], "cap_re_conduct": ["Conduct ledger", "Demerits"],
    "cap_re_docs": ["Resident files", "Signed PDFs"], "cap_re_properties": ["Properties", "Rooms and beds"],
    "cap_re_room_assignments": ["Room assignments", "Move in / move out"], "cap_re_incidents": ["Incident reports"],
    "cap_ops_problems": ["Problems Inbox", "Fix it with me"], "cap_re_sa": ["Status and phase", "Magic links", "Audits", "Staff access", "Roles", "Resident Contact List", "Duplicate Records", "Access matrix"],
    "cap_re_lifepass": ["PACT Life Pass", "PIN resets"], "cap_re_portal_as": ["Use the portal as a resident"],
    "cap_fin_01": ["Resident ledger", "Balances", "Corrections"], "cap_fin_02": ["Paycheck intake", "Paycheck lines"],
    "cap_fin_review": ["Paycheck review", "Pay source board"], "cap_fin_03": ["Savings", "Withdrawals"],
    "cap_fin_04": ["NCN notices", "$10 restitution"], "cap_fin_05": ["Landlord invoices", "Vendor checks"],
    "cap_fin_res_actions": ["Move money", "Line of credit", "Defer dues", "Cash in hand"], "cap_fin_15": ["Finance Report", "Rent vs savings"],
    "cap_doc_center": ["Templates", "Assignments", "Signatures", "Vault"], "cap_sch_01": ["Calendar", "Events", "Tasks", "Resident grid"],
    "cap_sch_02": ["Conflicts", "Overrides"], "cap_sch_04": ["Availability", "Quick-Book"], "cap_sch_05": ["Project cards", "Thread", "Action items"], "cap_sch_06": ["Daily runs", "Route map", "Manifest", "Coordinator roster"], "cap_sch_07": ["PDF or voice input", "Document type", "Staging review", "Dispatch"], "cap_sch_03": ["Scheduler audit log"], "cap_par_01": ["Partner directory"],
    "cap_par_02": ["Assignments"], "cap_par_03": ["Referrals", "Questionnaires"], "cap_par_04": ["Sponsorships"],
    "cap_par_05": ["Program stats"], "cap_par_06": ["Partner memos"], "cap_sms": ["SMS log", "Rules", "Recipients and opt-outs"], "cap_sms_log": ["Delivered texts", "Sent, failed and skipped"], "cap_fin_ncn_trend": ["Turned red / green today", "Trend arrows", "Progress line (week / month)"],
    "cap_pillar_board": ["Pillar board", "Verification"],
    "cap_site_staff": ["Supporters page staff", "Photos, titles and bios", "Order and show / hide"],
    BANK: ["Bank accounts", "Citizens ...5039 (primary)", "TEA-First Reliance ...1403", "Petty Cash", "Deposits"],
    DEBT: ["Nov 1 cutover", "Exhibit A / B debt schedule", "Bills", "Monthly outflow calendar", "Operating reimbursements"],
}

# Desk console items (System Console) — mirrors frontend lib/placement.jsx CONSOLE_LINKS.
CONSOLE_ITEMS = [("sys_admin_roi", "Credit ROI Dashboard"), ("sys_admin_pillar_health", "Pillar Health"), ("sys_admin_lesson_voice", "Lesson Voice"),
                 ("sys_admin_archive_center", "Archive Center"), ("sys_admin_archived_funds", "Archived Funds"), ("sys_admin_db", "Database Manager"),
                 ("sys_admin_billing", "Credits & Billing"), ("sys_admin_briefs", "Briefs Inbox"), ("sys_admin_users", "Users & Roles"),
                 ("sys_admin_previews", "Client Micro-Landings"), ("sys_admin_demos", "Demo Directory"), ("sys_admin_tutorials", "Tutorials Manager"),
                 ("sys_admin_nds", "Schema Editor"), ("sys_admin_layout", "Layout Rules"), ("sys_admin_labels", "Labels Editor"), ("sys_admin_settings", "PIN & Security")]


def _r(pattern, cards, read_extra=(), read_open=False, force_view=False, write=None):
    """Reads need See on any listed card; writes need Edit on the owning card(s) — the first card unless `write` names them."""
    return {"re": re.compile(pattern), "cards": list(write or cards[:1]), "read": None if read_open else list(cards) + list(read_extra), "force_view": force_view}


RES = ["cap_00"]
ROUTES = [  # first match wins: keep specific rules above the general ones (e.g. /api/fin/statements above ^/api/fin/)
    _r(r"^/api/re/contacts(/|$)", ["cap_re_sa"], force_view=True),
    _r(r"^/api/re/residents/[^/]+/(ssn|dob)/reveal$", RES, force_view=True),  # a read: also gated by the view_ssn_dob checkbox
    _r(r"^/api/re/sa/", ["cap_re_sa"]),
    _r(r"^/api/dupes(/|$)", ["cap_re_sa"]),
    _r(r"^/api/re/case-notes(/|$)|^/api/lp/residents/[^/]+/notes(/|$)", ["cap_re_notes", *RES]),
    _r(r"^/api/re/memos(/|$)", ["cap_re_memos", *RES]),
    _r(r"^/api/re/(check-ins|checkins|checkin-board|checkin-questions)(/|$)|^/api/lp/residents/[^/]+/(ambassador-checkins?|spiritual-checkins?)(/|$)", ["cap_re_checkin", *RES], PILLARS, write=["cap_re_checkin", *PILLARS]),
    _r(r"^/api/re/conduct(/|$)|^/api/lp/residents/[^/]+/demerits(/|$)|^/api/lp/demerits(/|$)", ["cap_re_conduct", *RES]),
    _r(r"^/api/re/(intake|intake-form)(/|$)|^/api/re/residents/[^/]+/intake-form(/|$)", ["cap_re_intake", *RES]),
    _r(r"^/api/re/documents(/|$)|^/api/documents(/|$)", ["cap_re_docs", "cap_doc_center", *RES], write=["cap_re_docs", "cap_doc_center"]),
    _r(r"^/api/re/sanctuary/room-assignments(/|$)", ["cap_re_room_assignments", "cap_re_properties"], RES, write=["cap_re_room_assignments", "cap_re_properties"]),
    _r(r"^/api/re/sanctuary/incidents(/|$)", ["cap_re_incidents"], ["cap_re_properties"]),
    _r(r"^/api/re/(sanctuary/properties|properties)(/|$)", ["cap_re_properties"], ["cap_re_room_assignments", "cap_re_incidents", *RES]),
    _r(r"^/api/re/residents/[^/]+/portal-session(/|$)|^/api/re/portal-session(/|$)", ["cap_re_portal_as", "cap_re_sa", *RES], write=["cap_re_portal_as", "cap_re_sa", *RES]),
    _r(r"^/api/re/residents/[^/]+/portal-token(/|$)", ["cap_re_portal_as", "cap_re_sa", *RES], write=["cap_re_portal_as", "cap_re_sa"]),
    _r(r"^/api/re/residents/[^/]+/lifepass-pin(/|$)|^/api/lp/admin(/|$)", ["cap_re_lifepass", *RES]),
    _r(r"^/api/re/(pillar[a-z-]*|ai-review|impact-flow|review-jobs|baseline)(/|$)|^/api/re/residents/[^/]+/(pillar[a-z-]*|reviews|vocation[a-z-]*|lesson-results|life-skills|baseline|service-value)(/|$)",
       [*PILLARS, *RES], write=PILLARS),
    _r(r"^/api/re/residents/[^/]+/(archive|unarchive)(/|$)", RES),
    _r(r"^/api/re/phase-history(/|$)", RES),
    _r(r"^/api/re/resident-dashboard(/|$)", RES, read_open=True),
    _r(r"^/api/re/sanctuary/", ["cap_re_properties", "cap_re_room_assignments", "cap_re_incidents"], RES, write=["cap_re_properties", "cap_re_room_assignments", "cap_re_incidents"]),
    _r(r"^/api/re/residents/?$", RES, read_open=True, write=["cap_re_intake", *RES]),  # adding a resident: Edit on Intake or on Campus Resident
    _r(r"^/api/re/residents(/|$)", RES, read_open=True),
    _r(r"^/api/lp/residents/[^/]+/", RES),
    _r(r"^/api/fin/penalties(/|$)", ["cap_fin_04"], ["cap_fin_01", "cap_fin_res_actions", *RES]),
    _r(r"^/api/fin/(paychecks|paycheck-lines|paychecks-owed|expected-paychecks|pay-source)(/|$)", ["cap_fin_02", "cap_fin_review"], ["cap_fin_01", "cap_fin_res_actions", *RES], write=["cap_fin_02", "cap_fin_review"]),
    _r(r"^/api/fin/savings(/|$)", ["cap_fin_03"], ["cap_fin_01", "cap_fin_res_actions", *RES]),
    _r(r"^/api/fin/(invoices|landlord|labor-invoices|vendor-checks|vendors)(/|$)", ["cap_fin_05"], ["cap_fin_15"]),
    _r(r"^/api/fin/session-payouts(/|$)|^/api/finance/case-session-payouts(/|$)", ["cap_fin_06"]),
    _r(r"^/api/fin/rent-roll(/|$)", ["cap_fin_07"]),
    _r(r"^/api/fin/program-fees(/|$)", ["cap_fin_08"]),
    _r(r"^/api/fin/staff-expenses(/|$)", ["cap_fin_09"]),
    _r(r"^/api/fin/director-credits(/|$)", ["cap_fin_10"]),
    _r(r"^/api/fin/fund-requests(/|$)", ["cap_fin_11"], ["cap_fin_res_actions"]),
    _r(r"^/api/fin/payroll(/|$)", ["cap_fin_12"]),
    _r(r"^/api/fin/clearinghouse(/|$)", ["cap_fin_13"]),
    _r(r"^/api/fin/agency-distributions(/|$)", ["cap_fin_14"]),
    _r(r"^/api/fin/(reports|portal-reports)(/|$)|^/api/finance/reports(/|$)", ["cap_fin_15"], ["cap_fin_16"]),
    _r(r"^/api/fin/recap(/|$)", ["cap_fin_16"]),
    _r(r"^/api/fin/cash/(register|petty)(/|$)", [BANK]),
    _r(r"^/api/fin/spend-report(/|$)", [BANK]),
    _r(r"^/api/finance/bank-accounts(/|$)", [BANK], [DEBT]),
    _r(r"^/api/fin/bank-ledger(/|$)", ["cap_fin_17"]),
    _r(r"^/api/fin/(cutover|recurring)(/|$)|^/api/finance/bills(/|$)", [DEBT]),
    _r(r"^/api/fin/landlord-payables(/|$)", ["cap_fin_18"]),
    _r(r"^/api/fin/c2c-trend(/|$)", ["cap_fin_ncn_trend"], ["cap_fin_04"]),
    _r(r"^/api/fin/org-ledger(/|$)", ["cap_fin_19"]),
    _r(r"^/api/fin/fin-admin(/|$)", ["cap_fin_20"], [*FIN_ALL], write=["cap_fin_20", "cap_fin_01", "cap_fin_res_actions"]),  # role gate (financial_admin / SA / PMC) lives in the route
    _r(r"^/api/finance/distributions(/|$)|^/api/fin/closeout(/|$)", ["cap_18"]),
    _r(r"^/api/finance/forecast(/|$)", ["cap_19"]),
    _r(r"^/api/fin/statements(/|$)", ["cap_fin_01", "cap_fin_res_actions"], [*RES, "cap_fin_15"], write=["cap_fin_01", "cap_fin_res_actions"]),
    _r(r"^/api/fin/|^/api/lp/residents/[^/]+/financial(/|$)", ["cap_fin_01", "cap_fin_res_actions"], [*FIN_ALL, *RES], write=["cap_fin_01", "cap_fin_res_actions"]),
    _r(r"^/api/par/partners(/|$)", ["cap_par_01"], ["cap_par_02"]),
    _r(r"^/api/par/assignments(/|$)", ["cap_par_02"], ["cap_par_01", *RES]),
    _r(r"^/api/par/(referrals|questionnaires)(/|$)", ["cap_par_03", "cap_re_intake"], write=["cap_par_03", "cap_re_intake"]),
    _r(r"^/api/par/sponsorships(/|$)", ["cap_par_04"]),
    _r(r"^/api/par/memos(/|$)", ["cap_par_06"]),
    _r(r"^/api/par/stats(/|$)", ["cap_par_05"]),
    _r(r"^/api/doc/(templates|assignments|documents|vault|stats|recipients|signatures|config)(/|$)|^/api/docs/(grid|library|requests|resident|resident-profile|profiles|signed|partner|partner-profile|keys)(/|$)",
       ["cap_doc_center"], ["cap_re_docs", *RES]),
    _r(r"^/api/sch/audit(/|$)", ["cap_sch_03"]),
    _r(r"^/api/sch/(events|tasks|availability|resident-grid|stats|meta)(/|$)|^/api/lp/calendar(/|$)|^/api/lp/residents/[^/]+/(calendar-events|work-schedule)(/|$)",
       ["cap_sch_01", "cap_sch_02"], [*RES, "cap_sch_03"], write=["cap_sch_01", "cap_sch_02"]),
    _r(r"^/api/sch/availability-grid(/|$)", ["cap_sch_01", "cap_sch_04"]),
    _r(r"^/api/sch/transport(/|$)", ["cap_sch_06"]),
    _r(r"^/api/sch/dispatch/sessions/[^/]+/pdf$", ["cap_sch_07"], read_open=True),  # card members open the source PDF (checked in the endpoint)
    _r(r"^/api/sch/dispatch(/|$)", ["cap_sch_07"]),
    _r(r"^/api/sch/(?!portal|public|residents-picker|comm/|dispatch)", ["cap_sch_01", "cap_sch_02", "cap_sch_04"], [*RES, "cap_sch_03"], write=["cap_sch_01", "cap_sch_02", "cap_sch_04"]),
    _r(r"^/api/people(/|$)", ["cap_people"]),
    _r(r"^/api/site-admin/(staff|gifts)(/|$)", ["cap_site_staff"]),
    _r(r"^/api/sms/(log|log\.csv)(/|$)", ["cap_sms", "cap_sms_log"]),
    _r(r"^/api/sms/(people|rules|webhooks|simulate-reply)(/|$)", ["cap_sms"]),
    _r(r"^/api/problems(/|$)", ["cap_ops_problems"]),
    _r(r"^/api/crm/", ["cap_15", "cap_03"], write=["cap_15", "cap_03"]),
]


def now() -> str:
    return datetime.now(timezone.utc).isoformat()


_CACHE = {"at": 0.0, "cards": []}


async def all_cards(db) -> list:
    """[{id, label, vertical_id, description}] from nex_os_schema (deleted cards dropped) + the desk console items."""
    if time.time() - _CACHE["at"] < 60 and _CACHE["cards"]:
        return _CACHE["cards"]
    raw = getattr(db, "_raw", db)
    sch = await raw.nex_os_schema.find_one({"version": 1}, {"_id": 0, "capabilities_template": 1}, sort=[("updated_at", -1)]) or {}
    deleted = set(await raw.nex_card_configs.distinct("cap_id", {"deleted_at": {"$nin": [None, ""]}}))
    cards = [{"id": c["id"], "label": c.get("label") or c["id"], "vertical_id": c.get("vertical_id") or "all_engines", "description": c.get("description") or ""}
             for c in sch.get("capabilities_template") or [] if c["id"] not in deleted]
    cards += [{"id": i, "label": label, "vertical_id": "system_console", "description": "Desk console page"} for i, label in CONSOLE_ITEMS if i not in deleted]
    cards += [{"id": i, "label": label, "vertical_id": "finance_engine", "description": "Super admin grants this · See and Edit"} for i, label in GRANT_ONLY.items()]
    _CACHE.update(at=time.time(), cards=cards)
    return cards


def derive(visible, perms: set, card_ids: list, partner: bool = False) -> dict:
    """Legacy visible cards → matrix: Edit where they hold a matching action permission, otherwise read-only."""
    table = PARTNER_PERM_CARDS if partner else STAFF_PERM_CARDS
    edit = {c for p in perms for c in table.get(p, [])} | set(GRANT_ONLY)
    out = {c: ("edit" if c in edit else "view") for c in (card_ids if visible is None else visible) if visible is not None or c not in GRANT_ONLY}
    return {c: v for c, v in out.items() if not (partner and c in SA_ONLY)}


def clean(card_access: dict, valid: set, partner: bool) -> dict:
    out = {}
    for c, lvl in (card_access or {}).items():
        if lvl not in LEVELS:
            raise HTTPException(status_code=422, detail=f"Level for {c} must be view or edit")
        if c not in valid:
            raise HTTPException(status_code=422, detail=f"Unknown card: {c}")
        if partner and c in SA_ONLY:
            raise HTTPException(status_code=422, detail="Super-admin-only cards can't be given to partners, contract vendors or Resident Leaders")
        out[c] = lvl
    return out


def rule_for(method: str, path: str):
    for r in ROUTES:
        if r["re"].search(path):
            write = method in WRITE and not r["force_view"]
            return (r["cards"], "edit") if write else ((r["read"], "view") if r["read"] is not None else None)
    return None


def grant_for(user: dict, request) -> str | None:
    """The level ("edit"/"view") the Access Matrix gives this person on the card that owns this route, or None. A grant here
    overrides the old Super-Admin-only checks inside the route: the matrix is the single source of truth."""
    if request is None or user.get("role") == "super_admin":
        return None
    need = rule_for(request.method, request.url.path)
    if not need:
        return None
    cards, level = need
    access = user.get("card_access") or {}
    if any(access.get(c) == "edit" or (level == "view" and access.get(c) == "view") for c in cards):
        return level
    return None


async def enforce(db, user: dict, request) -> None:
    """403 unless the person has the needed level on a card that owns this route. Super admins always pass."""
    if user.get("role") == "super_admin" or request is None or request.method == "OPTIONS":
        return
    if request.url.path.startswith("/api/fin/ministry-card"):  # gated in the route itself: PMC leadership only
        return
    need = rule_for(request.method, request.url.path)
    if not need:
        if user.get("vendor_id") and request.url.path.startswith(VENDOR_BLOCKED):
            raise HTTPException(status_code=403, detail="You don't have access to this card")
        return
    cards, level = need
    access = user.get("card_access") or {}
    if any(access.get(c) == "edit" or (level == "view" and access.get(c) == "view") for c in cards):
        return
    read_only = level == "edit" and any(access.get(c) == "view" for c in cards)
    await getattr(db, "_raw", db).sys_console_audit.insert_one({
        "id": str(uuid.uuid4()), "at": now(), "actor": {"id": user.get("id"), "name": user.get("name"), "email": user.get("email")},
        "target_kind": "card", "target_id": cards[0], "target_label": ", ".join(cards[:3]), "action": "card_access_denied",
        "changes": {"method": request.method, "path": request.url.path, "needed": level, "read_only": read_only}})
    raise HTTPException(status_code=403, detail="Read only on this card" if read_only else "You don't have access to this card")
