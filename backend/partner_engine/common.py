"""Partner Engine shared constants + the permission resolver (type defaults, then per-partner SA overrides)."""
from fastapi import HTTPException

ENGINE = "Partner Engine"
C = {n: f"par_{n}" for n in ("partners", "assignments", "referrals", "sponsorships", "permissions",
                              "invite_tokens", "login_attempts")}
TYPES = ("volunteer_mentor", "agency_caseworker", "org_ambassador", "pmc_lead")
RESIDENT_TYPES = ("volunteer_mentor", "agency_caseworker")

# Extensible: add a key here (with a label) and it becomes grantable/deniable everywhere — no schema change.
PERMISSIONS = {
    "view_resident_profile": "Resident profile (name, phase, assignment info)",
    "view_resident_pillar": "Pillar and phase progress",
    "view_resident_phi": "PHI: intake answers, medical, legal",
    "view_resident_finance": "Resident financial records",
    "view_agency_distributions": "Agency distributions for their agency",
    "view_program_stats": "High-level aggregate program stats",
    "submit_referrals": "Submit referrals",
    "manage_sponsorships": "View their own sponsorships",
    "access_all_residents": "Resident access beyond their assignments",
    "book_resident_sessions": "Book their assigned residents into partner-visible scheduler sessions",
    "view_schedule": "Schedule and upcoming sessions shared with them",
    "view_tasks": "Their task list",
    "view_documents": "Documents to read and sign",
    "view_ssn_dob": "Date of birth, SSN & ID photo: tap Show to see them in full (every view is logged)",
}
PORTAL_BASICS = {"view_schedule", "view_tasks", "view_documents"}
TYPE_DEFAULTS = {
    "volunteer_mentor": {"view_resident_profile", "view_resident_pillar", *PORTAL_BASICS},
    "agency_caseworker": {"view_resident_profile", "view_resident_pillar", "view_resident_phi",
                          "view_agency_distributions", "book_resident_sessions", "submit_referrals", *PORTAL_BASICS},
    "org_ambassador": {"view_program_stats", "submit_referrals", "manage_sponsorships", *PORTAL_BASICS},
    "pmc_lead": {"view_program_stats", *PORTAL_BASICS},
}


async def effective_permissions(db, partner: dict) -> dict:
    """{key: {granted, source, default}} — an SA override (par_permissions row) beats the role, which beats the type default."""
    from roles import partner_role_defaults  # noqa: PLC0415
    role = await partner_role_defaults(db, partner)
    defaults = role if role is not None else TYPE_DEFAULTS.get(partner["type"], set())
    overrides = {o["key"]: o async for o in db[C["permissions"]].find({"partner_id": partner["id"]}, {"_id": 0})}
    out = {}
    for key, label in PERMISSIONS.items():
        o = overrides.get(key)
        out[key] = {"label": label, "default": key in defaults,
                    "granted": o["granted"] if o else key in defaults,
                    "source": "override" if o else ("role" if role is not None else "type_default"),
                    "set_by": o.get("set_by") if o else None, "set_at": o.get("set_at") if o else None}
    return out


async def has_perm(db, partner: dict, key: str) -> bool:
    return (await effective_permissions(db, partner))[key]["granted"]


async def require_perm(db, partner: dict, key: str) -> None:
    if not await has_perm(db, partner, key):
        raise HTTPException(status_code=403, detail=f"Missing permission: {key}")


def perm_dep(db, get_partner, key: str):
    """get_partner that also requires a portal permission (403 otherwise)."""
    from fastapi import Depends  # noqa: PLC0415

    async def dep(p=Depends(get_partner)):
        await require_perm(db, p, key)
        return p
    return dep


def partner_name(p: dict) -> str:
    return f"{p.get('first_name', '')} {p.get('last_name', '')}".strip()


async def partner_names(db, rows: list) -> list:
    ids = list({x.get("partner_id") or x.get("submitted_by") for x in rows} - {None})
    names = {p["id"]: (partner_name(p), p["type"]) async for p in db[C["partners"]].find(
        {"id": {"$in": ids}}, {"_id": 0, "id": 1, "first_name": 1, "last_name": 1, "type": 1})}
    out = []
    for x in rows:
        n, t = names.get(x.get("partner_id") or x.get("submitted_by"), ("—", None))
        out.append({**x, "partner_name": n, "partner_type": t})
    return out
