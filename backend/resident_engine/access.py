"""Staff permission layer for the Resident Engine (staff_permissions list on users; Super Admin has every key)."""
from typing import Optional

from fastapi import HTTPException

from .common import C, actor, now

STAFF_PERMS = {
    "view_resident_phi": "View PHI (health & legal intake, PHI documents)",
    "view_ssn_dob": "Date of birth, SSN & ID photo: tap Show to see them in full (every view is logged)",
    "case_manager": "Case manager — works their assigned residents",
    "house_manager": "House manager — sees their assigned properties",
    "cao": "CAO — sees all properties, rooms and incidents; gets incident SMS",
    "pmc": "PMC lead — edit, finalize and assign any Document Engine document",
    "archive_records": "Archive & unarchive records — residents and their information",
    "view_resident_pin": "See resident PACT Life Pass PINs — to remind a resident who forgot theirs",
    "ledger_corrections": "Ledger corrections — post corrections on verified paychecks",
    "clear_mistakes": "Clear as mistake — void the records behind any alert",
    "void_ncn": "Void NCNs — remove an NCN and its $10 restitution",
    "move_people": "Move people — move a staff member, partner or resident to another type (the old record is archived, both stay linked)",
    "defer_dues": "Defer dues — see weekly rent & case management and defer a week off a resident's total",
    "manage_loans": "Line of Credit — add to a resident's line of credit and record repayments (in a sit-down session)",
    "problems_obsolete": "Clear problems as obsolete — hide a stale Problems Inbox item for one record, and restore it (never changes money, documents or scores)",
    "pay_source_pins": "Paycheck Review pins — pin a resident to Invoiced or Self-logs on the pay source board (grouping only, never money)",
    "move_money": "Move money — on a resident's Financial page: move between buckets, add to / pay down line of credit, hand out cash, pay bills on their behalf",
    "sms_view_log": "View SMS log — see every text sent, skipped or failed (phone numbers masked unless they can also manage SMS)",
    "hard_delete_duplicates": "Duplicate Records — compare records entered twice and permanently delete one copy and everything linked to it (cannot be undone)",
    "export_resident_contacts": "Export resident contacts — download the Resident Contact List (name, date of birth, phone, property, status) as CSV or PDF",
    "sms_manage": "Manage SMS recipients — switch texting on or off per person and see full phone numbers",
    "memo_ai_draft": "Draft memo replies with AI — get a letter-style reply draft to review, edit and approve before sending",
    "set_login_pin": "Set login & PIN — change the sign-in login and set a new PIN for staff, partner and resident accounts (separate from seeing PINs)",
    "manage_contract_vendors": "Manage contract vendors — invite Contract Vendor accounts, assign residents to them and review their hours and invoices",
    "financial_admin": "Financial Admin — sees the Financial Admin card: PACT Fees collected each Friday and their $15-per-resident pay",
    "start_checkin_session": "Start check-in sessions — open a new weekly check-in / sit-down session for a resident",
    "review_checkins": "Review check-ins — approve or send back a submitted check-in session",
    "hand_out_cash": "Hand out cash — pay a resident's Cash in Hand from Petty Cash or the bank on the Paychecks screen",
    "paycheck_corrections": "Paycheck corrections — mark historical corrections, log on a hand-locked week, or save a split that skips the payment order",
    "paycheck_take_down": "Take down & restore paychecks — void or reject a paycheck and restore a taken-down one",
    "tea_stipend": "TEA Stipend — create a TEA Stipend invoice and pay out its Cash in Hand",
    "reverse_vendor_check": "Reverse vendor checks — undo a recorded vendor check",
    "transport_roster": "Transportation roster — add and remove coordinator shifts",
    "transport_texts": "Transportation texts — send the van manifest or rider texts by hand",
    "sch_pmc_cards": "PMC — create and manage Communication Board cards, and open, edit, add entries to and finalize (PDF) EVERY note card, whoever made it",
    "assign_partners": "Assign partners — assign a resident to a partner (or end it) from the resident file's Profile card",
}


# Resident-file cards a partner on the desk may see (by partner permission); notes, memos and archive stay staff-only.
PARTNER_CARD_PERM = {"profile": "view_resident_profile", "phase": "view_resident_profile", "calendar": "view_resident_profile", "checkins": "view_resident_profile",
                     "documents": "view_resident_profile", "vocation": "view_resident_pillar", "roadmap": "view_resident_pillar", "lifeskills": "view_resident_pillar",
                     "reviews": "view_resident_pillar", "impact": "view_resident_pillar", "financial": "view_resident_finance"}


async def partner_resident(db, user: dict, rid: str, perm: str | None = None) -> dict:
    """A partner on the desk reading one of their residents; 404 hides residents outside their scope."""
    if perm and perm not in (user.get("partner_permissions") or []):
        raise HTTPException(status_code=403, detail="Your partner access doesn't include this")
    res = await db[C["residents"]].find_one({"id": rid, **resident_scope(user)}, {"_id": 0})
    if not res:
        raise HTTPException(status_code=404, detail="Resident not found")
    return res


def desk_partner(user: dict) -> bool:
    """A partner or vendor on the desk. Resident Leaders work their granted cards like staff."""
    return user.get("role") == "partner_user" and user.get("partner_type") != "resident_leader"


def is_sa(user: dict) -> bool:
    return user.get("role") == "super_admin"


def has(user: dict, key: str) -> bool:
    return is_sa(user) or key in (user.get("staff_permissions") or [])


def phi_lead(user: dict) -> bool:
    """Super admins and the 3 named PMC leads see all private resident info (PHI, full intake, full SSN)."""
    from sch_engine.comm import is_pmc  # noqa: PLC0415
    return is_pmc(user)


def can_phi(user: dict) -> bool:
    return has(user, "view_resident_phi") or phi_lead(user)


def can_ssn_dob(user: dict) -> bool:
    """Full date of birth, full SSN and the resident's ID photo: only people with this checkbox (Super Admins always)."""
    return has(user, "view_ssn_dob")


def require_ssn_dob(user: dict, what: str) -> None:
    if not can_ssn_dob(user):
        raise HTTPException(status_code=403, detail=f"You need the 'Date of birth, SSN & ID photo' permission to {what}")


def require_phi_lead(user: dict, what: str) -> None:
    if not phi_lead(user):
        raise HTTPException(status_code=403, detail=f"Only a Super Admin or PMC lead can {what}")


def require_sa(user: dict, what: str = "do that") -> None:
    if not is_sa(user) and not user.get("card_grant"):
        raise HTTPException(status_code=403, detail=f"Only a Super Admin can {what}")


def require_cm(user: dict) -> None:
    if not has(user, "case_manager"):
        raise HTTPException(status_code=403, detail="Case manager or Super Admin access required")


def resident_scope(user: dict) -> dict:
    """Mongo filter on re_residents: all staff see all residents (owner decision, 2026-06); partners on the desk only their assigned ones."""
    ids = user.get("allowed_resident_ids")
    return {} if ids is None else {"$and": [{"id": {"$in": ids}}]}  # $and so it never overwrites an {"id": rid} filter


async def resident_for(db, user: dict, rid: str) -> dict:
    """Load a resident the caller may work on (SA, or the assigned case manager). 404 hides the rest."""
    require_cm(user)
    res = await db[C["residents"]].find_one({"id": rid, **resident_scope(user)}, {"_id": 0})
    if not res:
        raise HTTPException(status_code=404, detail="Resident not found")
    return res


async def scoped_ids(db, user: dict) -> Optional[list]:
    ids = user.get("allowed_resident_ids")
    return None if ids is None else list(ids)


def history_entry(user: Optional[dict], kind: str, frm, to, reason: str = "") -> dict:
    return {"at": now(), "actor": actor(user) if user else {"id": None, "name": "system", "email": None},
            "type": kind, "from_status": frm, "to_status": to, "reason": reason}


async def log_resident(db, rid: str, entry: dict, extra: Optional[dict] = None) -> None:
    await db[C["residents"]].update_one({"id": rid}, {"$set": extra or {}, "$push": {"history": entry}})
