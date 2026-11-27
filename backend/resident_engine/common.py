import os
import re
import uuid
from datetime import datetime, timezone
from typing import Optional

from cryptography.fernet import Fernet
from fastapi import HTTPException

PHASES = ["I", "II", "III"]
GOV_ID_KEYS = ["ss_card", "birth_certificate", "state_id", "dd214"]
GOV_ID_STATUSES = {"missing", "in_progress", "recovered"}
RESIDENT_STATUSES = {"active", "on_leave", "graduated", "exited", "suspended", "archived"}

C = {name: f"re_{name}" for name in
     ("residents", "intake", "case_notes", "check_ins", "phase_history", "documents", "properties",
      "pillars", "question_nodes", "prompt_templates", "llm_budget", "pillar_assignments", "homework_tasks",
      "participant_state", "portal_tokens", "checkins", "room_assignments", "incidents", "life_skills_progress", "conduct_ledger", "memos")}
CORE = ("residents", "intake", "case_notes", "check_ins", "phase_history", "documents", "properties")


def now() -> str:
    return datetime.now(timezone.utc).isoformat()


def new_id() -> str:
    return str(uuid.uuid4())


def actor(user: dict) -> dict:
    return {"id": user.get("id"), "name": user.get("name") or user.get("email"), "email": user.get("email")}


def encrypt(value: str) -> str:
    return "phi:" + Fernet(os.environ["HOH2_PHI_KEY"].encode()).encrypt(value.encode()).decode()


def decrypt(value: str) -> Optional[str]:
    try:
        return Fernet(os.environ["HOH2_PHI_KEY"].encode()).decrypt(value[4:].encode()).decode()
    except Exception:  # noqa: BLE001
        return None


DOB_KEYS = ("dob", "date_of_birth", "date_of_birth_501746")


def is_masked(v) -> bool:
    return isinstance(v, str) and "•" in v


def year_only(v):
    """Date of birth for people without the 'date of birth & SSN' checkbox: just the year."""
    if v in (None, ""):
        return v
    m = re.search(r"(19|20)\d{2}", str(v))
    return f"••/••/{m.group(0)}" if m else "••/••/••••"


def hide_dob(d: dict, keys=DOB_KEYS) -> dict:
    return {**d, **{k: year_only(d[k]) for k in keys if d.get(k) not in (None, "")}}


def public_resident(doc: dict) -> dict:
    gov = dict(doc.get("government_ids") or {})
    ssn = gov.pop("ssn", None)
    plain = decrypt(ssn) if ssn else None
    gov["ssn_last4"] = plain[-4:] if plain else None
    phone = decrypt(doc["mobile_phone_enc"]) if doc.get("mobile_phone_enc") else None
    out = {k: v for k, v in doc.items() if k not in ("mobile_phone_enc", "mobile_phone_hash", "pin_hash")}
    return {**out, "government_ids": gov, "mobile_phone_last4": phone[-4:] if phone else None}


async def get_or_404(db, coll: str, doc_id: str, label: str) -> dict:
    doc = await db[C[coll]].find_one({"id": doc_id}, {"_id": 0})
    if not doc:
        raise HTTPException(status_code=404, detail=f"{label} not found")
    return doc


async def assert_bed_free(db, housing: Optional[dict], resident_id: Optional[str] = None) -> None:
    if not housing or not housing.get("property_id"):
        return
    prop = await db[C["properties"]].find_one({"id": housing["property_id"]}, {"_id": 0})
    if not prop:
        raise HTTPException(status_code=422, detail="Unknown property")
    room = next((r for r in prop.get("rooms", []) if r["id"] == housing.get("room_id")), None)
    if housing.get("room_id") and not room:
        raise HTTPException(status_code=422, detail="Unknown room")
    bed_id = housing.get("bed_id")
    if not bed_id:
        return
    bed = next((b for b in (room or {}).get("beds", []) if b["id"] == bed_id), None)
    if not bed:
        raise HTTPException(status_code=422, detail="Unknown bed")
    if bed.get("staff_hold"):
        raise HTTPException(status_code=409, detail="That bed is held for staff")
    taken = await db[C["residents"]].find_one(
        {"housing.bed_id": bed_id, "status": "active", "id": {"$ne": resident_id}}, {"_id": 0, "id": 1})
    if taken:
        raise HTTPException(status_code=409, detail="That bed is already occupied. Pick another bed.")


async def ensure_indexes(db) -> None:
    await db[C["residents"]].create_index("id", unique=True)
    await db[C["properties"]].create_index("id", unique=True)
    for name in ("intake", "case_notes", "check_ins", "phase_history", "documents"):
        await db[C[name]].create_index("id", unique=True)
        await db[C[name]].create_index([("resident_id", 1), ("created_at", -1)])
    await db[C["pillars"]].create_index("id", unique=True)
    await db[C["prompt_templates"]].create_index("id", unique=True)
    await db[C["question_nodes"]].create_index("cache_key")
    await db[C["question_nodes"]].create_index("id", unique=True)
    await db[C["llm_budget"]].create_index("month", unique=True)
    for name in ("pillar_assignments", "homework_tasks"):
        await db[C[name]].create_index("id", unique=True)
        await db[C[name]].create_index([("resident_id", 1), ("pillar_id", 1), ("program_week", 1)])
    await db[C["pillar_assignments"]].create_index("status")
    await db[C["participant_state"]].create_index("resident_id", unique=True)
    await db[C["portal_tokens"]].create_index("token_hash", unique=True)
    await db[C["checkins"]].create_index("id", unique=True)
    await db[C["checkins"]].create_index([("resident_id", 1), ("week_number", 1)], unique=True)
    await db[C["residents"]].create_index("case_manager_id")
    await db[C["room_assignments"]].create_index("id", unique=True)
    await db[C["room_assignments"]].create_index("resident_id", unique=True, name="one_active_room_per_resident",
                                                 partialFilterExpression={"status": "active"})
    await db[C["incidents"]].create_index("id", unique=True)


def is_super_admin(user: dict) -> bool:
    return user.get("role") == "super_admin"
