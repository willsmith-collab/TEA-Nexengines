"""Resident Intake built from the imported hoh2life snapshot DB (HOH2_LOCAL_DB)."""
import os
import uuid
from datetime import datetime, timezone

from cryptography.fernet import Fernet
from fastapi import HTTPException

PHI_FIELDS = {
    "substance_use_history_9af5a7", "suicidality_screen__last_30_days_1f9070",
    "currently_on_prescribed_medication_c9132a", "active_mental_health_diagnoses_30cc4e",
    "social_security_c4e610",
}
IDENTITY_MIRROR = {  # custom field -> top-level resident field
    "preferred_name___alias_1c3fdc": "preferred_name",
    "date_of_birth_501746": "dob",
    "phone_number_88cf0f": "phone",
    "email_address_ee2670": "email",
}
BIG_FOUR = [("ss_card", "Social Security Card"), ("birth_certificate", "Birth Certificate"),
            ("state_id", "State ID"), ("dd214", "DD-214 (veterans)")]
BIG_FOUR_OPTS = [{"value": "missing", "label": "Missing"}, {"value": "in_progress", "label": "In progress"},
                 {"value": "recovered", "label": "Recovered"}]
TYPE_MAP = {"select": "select", "boolean": "boolean", "number": "number", "date": "date", "text": "text"}


def _fernet() -> Fernet:
    return Fernet(os.environ["HOH2_PHI_KEY"].encode())


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _free_beds(prop: dict) -> list:
    rooms = []
    for room in prop.get("rooms") or []:
        beds = [{"value": b["bed_id"], "label": b.get("bed_name") or "Bed"}
                for b in room.get("beds") or []
                if not b.get("occupied_by") and not b.get("staff_occupant_id")]
        rooms.append({"value": room["room_id"], "label": room.get("room_name") or "Room", "beds": beds})
    return rooms


async def build_form(db) -> dict:
    custom = await db.custom_fields.find({"archived": {"$ne": True}}, {"_id": 0}).sort("order", 1).to_list(200)
    props = await db.properties.find({"archived": {"$ne": True}}, {"_id": 0}).to_list(100)
    identity = [
        {"key": "first_name", "label": "First Name", "type": "text", "required": True},
        {"key": "last_name", "label": "Last Name", "type": "text", "required": True},
    ]
    questions = []
    for c in custom:
        f = {"key": c["field_id"], "label": c["field_display_name"],
             "type": TYPE_MAP.get(c.get("field_data_type"), "text"),
             "options": c.get("field_options") or None, "help": c.get("description") or None,
             "sensitive": c["field_id"] in PHI_FIELDS}
        (identity if c["field_id"] in IDENTITY_MIRROR else questions).append(f)
    program = [
        {"key": "intake_date", "label": "Intake Date", "type": "date", "required": True,
         "default": datetime.now(timezone.utc).date().isoformat()},
        {"key": "current_phase", "label": "Phase", "type": "select", "required": True, "default": "I",
         "options": [{"value": p, "label": f"Phase {p}"} for p in ("I", "II", "III")]},
        {"key": "housing", "label": "Housing (property · room · bed)", "type": "housing",
         "properties": [{"value": p["id"], "label": (p.get("property_name") or p["id"]).strip(),
                         "rooms": _free_beds(p)} for p in props]},
    ]
    big_four = [{"key": f"big_four.{k}", "label": lbl, "type": "select", "default": "missing",
                 "options": BIG_FOUR_OPTS} for k, lbl in BIG_FOUR]
    return {"version": "hoh2life-snapshot", "sections": [
        {"id": "identity", "title": "Identity", "fields": identity},
        {"id": "program", "title": "Program & Housing", "fields": program},
        {"id": "questions", "title": "Intake Questions",
         "description": "Sensitive answers are encrypted before they are saved.", "fields": questions},
        {"id": "big_four", "title": "Big Four Documents", "fields": big_four},
    ]}


async def _claim_bed(db, prop_id: str, room_id: str, bed_id: str, resident_id: str) -> None:
    res = await db.properties.update_one(
        {"id": prop_id},
        {"$set": {"rooms.$[r].beds.$[b].occupied_by": resident_id, "updated_at": _now()}},
        array_filters=[{"r.room_id": room_id},
                       {"b.bed_id": bed_id, "b.occupied_by": None, "b.staff_occupant_id": None}],
    )
    prop = await db.properties.find_one({"id": prop_id}, {"rooms": 1})
    bed = next((b for r in (prop or {}).get("rooms", []) if r["room_id"] == room_id
                for b in r.get("beds", []) if b["bed_id"] == bed_id), None)
    if not res.modified_count or not bed or bed.get("occupied_by") != resident_id:
        raise HTTPException(status_code=409, detail="That bed was just taken. Pick another bed.")


async def create_resident(db, answers: dict, user: dict) -> dict:
    first, last = (answers.get("first_name") or "").strip(), (answers.get("last_name") or "").strip()
    if not first or not last:
        raise HTTPException(status_code=422, detail="First and last name are required.")
    custom = {c["field_id"]: c for c in await db.custom_fields.find({"archived": {"$ne": True}}).to_list(200)}
    rid, now = str(uuid.uuid4()), _now()
    fernet = _fernet()
    dyn = {}
    for key, c in custom.items():
        v = answers.get(key)
        if v in (None, ""):
            continue
        if key in PHI_FIELDS:
            dyn[key] = "phi:" + fernet.encrypt(str(v).strip().encode()).decode()
            continue
        if c.get("field_data_type") == "number":
            try:
                v = float(v)
            except (TypeError, ValueError):
                raise HTTPException(status_code=422, detail=f"{c['field_display_name']} must be a number.") from None
        if c.get("field_data_type") == "select" and c.get("field_options") and v not in c["field_options"]:
            raise HTTPException(status_code=422, detail=f"Invalid option for {c['field_display_name']}.")
        dyn[key] = v

    housing = answers.get("housing") or {}
    prop_id, room_id, bed_id = housing.get("property"), housing.get("room"), housing.get("bed")
    assignment, bed_label = None, None
    if prop_id:
        prop = await db.properties.find_one({"id": prop_id})
        if not prop:
            raise HTTPException(status_code=422, detail="Unknown property.")
        if bed_id:
            await _claim_bed(db, prop_id, room_id, bed_id, rid)
            bed_label = next((b.get("bed_name") for r in prop.get("rooms", []) for b in r.get("beds", [])
                              if b["bed_id"] == bed_id), None)
        assignment = {
            "assigned_property_id": prop_id, "assigned_room_id": room_id, "assigned_bed_id": bed_id,
            "assigned_bed_label": bed_label,
            "house_manager_email": prop.get("assigned_house_manager_email"),
            "house_manager_name": prop.get("assigned_house_manager_name"),
            "house_manager_phone": prop.get("assigned_house_manager_phone"),
            "move_in_timestamp": answers.get("intake_date"),
            "physical_occupancy_state": "Occupying" if bed_id else "Housing Pending",
            "updated_at": now,
        }
    trade = (answers.get("trade_track_preference_549c20") or "").lower() or None
    doc = {
        "id": rid, "first_name": first, "last_name": last,
        **{top: answers.get(k) or None for k, top in IDENTITY_MIRROR.items()},
        "intake_date": answers.get("intake_date"), "current_phase": answers.get("current_phase") or "I",
        "phase_started_at": now, "trade_track": trade if trade in ("carpentry", "other") else ("other" if trade else None),
        "status": "active", "status_health": "GREEN",
        "housing_assignment": assignment, "housing_pending": bool(prop_id and not bed_id),
        "bed_id": bed_id, "unit_number": room_id, "move_in_date": answers.get("intake_date") if bed_id else None,
        "dynamic_attributes": dyn,
        "big_four": {k: {"status": answers.get(f"big_four.{k}") or "missing",
                         "recovered_at": now if answers.get(f"big_four.{k}") == "recovered" else None, "note": None}
                     for k, _ in BIG_FOUR},
        "certifications": [], "cumulative_earnings": 0.0, "verified_career_placement": False,
        "created_at": now, "created_by": user.get("id") or user.get("email"), "created_by_email": user.get("email"),
        "intake_source": "tea", "deleted_at": None, "archived_at": None,
    }
    await db.residents.insert_one(doc)
    return {"resident": {"id": rid, "first_name": first, "last_name": last, "status": "active",
                         "current_phase": doc["current_phase"], "intake_date": doc["intake_date"]}}
