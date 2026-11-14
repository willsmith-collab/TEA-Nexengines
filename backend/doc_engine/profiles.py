"""'My Profile' for documents: what each person fills in once, and the values that auto-fill every document."""
import re
from datetime import datetime, timezone
from zoneinfo import ZoneInfo

from fastapi import HTTPException

from resident_engine.common import decrypt

from .layout import PMC

PROF = "doc_profiles"
TZ = ZoneInfo("America/New_York")
PARTNER_TITLE = {"org_ambassador": "Ambassador", "volunteer_mentor": "Volunteer Mentor", "agency_caseworker": "Caseworker"}
BASE = [("legal_name", "Legal name", True), ("preferred_name", "Preferred name", False), ("phone", "Mobile phone", True), ("email", "Email", True)]
FIELDS = {"staff": [*BASE, ("job_title", "Job title", True)],
          "partner": [*BASE, ("organization", "Organization", True), ("title", "Your role (e.g. Ambassador)", True)],
          "contract_vendor": [*BASE, ("organization", "Company name", True), ("address", "Business address", True)]}

# Everything a document blank can be filled with (key → label shown in the setup screen).
KEYS = {
    "full_name": "Full legal name", "preferred_name": "Preferred name", "email": "Email", "phone": "Phone", "email_phone": "Email & phone",
    "dob": "Date of birth", "address": "Address", "emergency_contact": "Emergency contact (name & phone)", "person_role": "Role (Resident / Staff / Partner)",
    "role_detail": "Title / access level", "platform_id": "Platform ID", "dob_platform_id": "Date of birth / Platform ID",
    "platform_room": "Platform ID / Room & bed", "house": "House & address", "case_manager": "Case manager & contact",
    "dob_ssn4": "Date of birth / SSN last 4", "platform_site": "Platform ID / House", "organization": "Organization", "intake_phase": "Intake date / Program phase", "name_title": "Name & title (e.g. Jane Doe, Ambassador)", "today": "Today's date",
    "signature": "Their signature", "initials": "Their initials", "date_signed": "Date signed", **{k: f"PMC signature: {v[0]}" for k, v in PMC.items()},
    "fill": "Blank they fill in",
}


def _clean(v):
    if isinstance(v, str) and v.startswith("phi:"):
        return decrypt(v) or ""
    return "" if v is None or isinstance(v, bool) else str(v)


def _date(v: str) -> str:
    try:
        return datetime.fromisoformat(str(v)[:10]).strftime("%m/%d/%Y")
    except ValueError:
        return str(v or "")


def intake_getter(intake: dict):
    flat = {re.sub(r"_[0-9a-f]{6}$", "", k): v for k, v in ((intake or {}).get("answers") or {}).items()}
    for sec in ((intake or {}).get("sections") or {}).values():
        flat.update(sec or {})
    return lambda *ks: next((_clean(flat[k]) for k in ks if _clean(flat.get(k))), "")


PLACEHOLDER = {"", "none", "n/a", "na", "-", "--", "null", "unknown", "nil", "no", "0"}


def contact_fields(r: dict, intake: dict) -> dict:
    """DOB + phone: the resident profile first, the intake personal section when the profile is blank (raw values)."""
    get = intake_getter(intake)
    real = lambda v: "" if str(v or "").strip().lower() in PLACEHOLDER else str(v).strip()  # noqa: E731
    phone = real(decrypt(r["mobile_phone_enc"]) if r.get("mobile_phone_enc") else "")
    dob = real(_clean(r.get("dob") or r.get("date_of_birth")))
    return {"dob": dob or real(get("date_of_birth", "dob")), "phone": phone or real(get("phone"))}


async def resident_info(db, rid: str) -> dict:
    r = await db.re_residents.find_one({"id": rid}, {"_id": 0}) or {}
    intake = await db.re_intake.find_one({"resident_id": rid}, {"_id": 0}, sort=[("created_at", -1)]) or {}
    get = intake_getter(intake)
    cf = contact_fields(r, intake)
    h = r.get("housing") or {}
    prop = await db.re_properties.find_one({"id": h.get("property_id")}, {"_id": 0}) if h.get("property_id") else None
    room = next((x for x in (prop or {}).get("rooms", []) if x["id"] == h.get("room_id")), {})
    bed = next((x for x in room.get("beds", []) if x["id"] == h.get("bed_id")), {})
    ec = " · ".join(x for x in (get("emergency_contact_name"), get("emergency_contact_phone"), get("emergency_contact_relationship")) if x) or get("emergency_contact__name___phone")
    cm = r.get("case_manager") or {}
    return {"legal_name": f"{r.get('first_name', '')} {r.get('last_name', '')}".strip() or get("legal_name"),
            "preferred_name": r.get("preferred_name") or get("preferred_name"),
            "dob": _date(cf["dob"]) if cf["dob"] else "",
            "phone": cf["phone"],
            "email": r.get("email") or get("email"), "address": get("last_known_address", "address"),
            "emergency_contact": ec, "platform_id": f"TEA-{rid[:6].upper()}" if rid else "",
            "house": ", ".join(x for x in ((prop or {}).get("property_name") or (prop or {}).get("name"), (prop or {}).get("address")) if x),
            "room": " · ".join(x for x in (room.get("name"), bed.get("name") and f"Bed {bed['name']}") if x),
            "case_manager": " · ".join(x for x in (cm.get("name"), cm.get("email")) if x),
            "ssn4": (decrypt((r.get("government_ids") or {}).get("ssn") or "") or "")[-4:] if (r.get("government_ids") or {}).get("ssn") else "",
            "phase": r.get("current_phase") or "", "move_in": _date(r.get("intake_date")) if r.get("intake_date") else ""}


async def defaults(db, kind: str, pid: str) -> dict:
    if kind == "staff":
        u = await db.users.find_one({"id": pid}, {"_id": 0, "name": 1, "email": 1}) or {}
        return {"legal_name": u.get("name", ""), "email": u.get("email", "")}
    if kind == "contract_vendor":
        from resident_engine.common import decrypt  # noqa: PLC0415
        v = await db.cv_vendors.find_one({"id": pid}, {"_id": 0}) or {}
        return {"legal_name": v.get("name", ""), "phone": decrypt(v["mobile_phone_enc"]) if v.get("mobile_phone_enc") else "", "email": v.get("email", ""),
                "organization": v.get("company", ""), "title": "Contract Vendor"}
    p = await db.par_partners.find_one({"id": pid}, {"_id": 0}) or {}
    return {"legal_name": f"{p.get('first_name', '')} {p.get('last_name', '')}".strip(), "phone": p.get("phone", ""), "email": p.get("email", ""),
            "organization": p.get("organization", ""), "title": PARTNER_TITLE.get(p.get("type"), "Partner"), "partner_type": p.get("type")}


async def get_profile(db, kind: str, pid: str) -> dict:
    saved = await db[PROF].find_one({"person_type": kind, "person_id": pid}, {"_id": 0}) or {}
    if kind == "resident":
        info = await resident_info(db, pid)
        rows = [("legal_name", "Legal name"), ("preferred_name", "Preferred name"), ("dob", "Date of birth"), ("phone", "Mobile phone"), ("email", "Email"),
                ("emergency_contact", "Emergency contact"), ("house", "House"), ("room", "Room & bed"), ("case_manager", "Case manager"), ("platform_id", "Platform ID")]
        return {"kind": kind, "editable": False, "fields": [{"key": k, "label": lbl, "required": False} for k, lbl in rows],
                "values": info, "complete": bool(saved.get("completed_at")), "completed_at": saved.get("completed_at")}
    vals = {**await defaults(db, kind, pid), **(saved.get("values") or {})}
    defs = FIELDS[kind]
    return {"kind": kind, "editable": True, "fields": [{"key": k, "label": lbl, "required": req} for k, lbl, req in defs],
            "values": {k: vals.get(k, "") for k, _, _ in defs}, "complete": bool(saved.get("completed_at")) and all(str(vals.get(k) or "").strip() for k, _, req in defs if req),
            "completed_at": saved.get("completed_at")}


async def save_profile(db, kind: str, pid: str, values: dict, by: dict) -> dict:
    ts = datetime.now(timezone.utc).isoformat()
    if kind == "resident":
        await db[PROF].update_one({"person_type": kind, "person_id": pid}, {"$set": {"completed_at": ts, "confirmed_by": by}, "$setOnInsert": {"person_type": kind, "person_id": pid}}, upsert=True)
        return await get_profile(db, kind, pid)
    defs = FIELDS[kind]
    clean = {k: " ".join(str(values.get(k) or "").split())[:200] for k, _, _ in defs}
    miss = [lbl for k, lbl, req in defs if req and not clean[k]]
    if miss:
        raise HTTPException(status_code=422, detail=f"Please fill in: {', '.join(miss)}")
    if "@" not in clean["email"]:
        raise HTTPException(status_code=422, detail="Enter a valid email")
    if len(re.sub(r"\D", "", clean["phone"])) < 10:
        raise HTTPException(status_code=422, detail="Enter a phone number with area code")
    await db[PROF].update_one({"person_type": kind, "person_id": pid},
                              {"$set": {"values": clean, "completed_at": ts, "updated_by": by, "updated_at": ts}, "$setOnInsert": {"person_type": kind, "person_id": pid}}, upsert=True)
    return await get_profile(db, kind, pid)


async def merge_values(db, kind: str, pid: str) -> dict:
    """key → text for every auto-fill key (signature / date_signed are added at signing)."""
    prof = await get_profile(db, kind, pid)
    v = prof["values"]
    name = v.get("legal_name", "")
    if kind == "resident":
        role, detail = "Resident", f"Resident · Phase {v.get('phase') or 'I'}"
        title = "Resident"
    elif kind == "staff":
        role, detail, title = "Staff", v.get("job_title", ""), v.get("job_title", "")
    elif kind == "contract_vendor":
        title = "Contract Vendor"
        role, detail = title, " of ".join(x for x in (title, v.get("organization")) if x)
    else:
        title = v.get("title", "")
        role, detail = f"Partner · {title}" if title else "Partner", " of ".join(x for x in (title, v.get("organization")) if x)
    pid_txt = v.get("platform_id") or f"TEA-{pid[:6].upper()}"
    return {"full_name": name, "preferred_name": v.get("preferred_name", ""), "email": v.get("email", ""), "phone": v.get("phone", ""),
            "email_phone": " · ".join(x for x in (v.get("email"), v.get("phone")) if x), "dob": v.get("dob", ""), "address": v.get("address", ""),
            "emergency_contact": v.get("emergency_contact", ""), "person_role": role, "role_detail": detail, "platform_id": pid_txt,
            "dob_platform_id": " · ".join(x for x in (v.get("dob"), pid_txt) if x), "platform_room": " · ".join(x for x in (pid_txt, v.get("room")) if x),
            "dob_ssn4": " · ".join(x for x in (v.get("dob"), v.get("ssn4") and f"SSN ***-**-{v['ssn4']}") if x),
            "platform_site": " · ".join(x for x in (pid_txt, v.get("house")) if x),
            "intake_phase": " · ".join(x for x in (v.get("move_in"), v.get("phase") and f"Phase {v['phase']}") if x) if kind == "resident" else "",
            "house": v.get("house", ""), "case_manager": v.get("case_manager", ""), "organization": v.get("organization", ""),
            "name_title": ", ".join(x for x in (name, " of ".join(y for y in (title, v.get("organization")) if y) if kind == "partner" else title) if x),
            "today": datetime.now(TZ).strftime("%b %d, %Y"), **{k: n for k, (n, _) in PMC.items()}}
