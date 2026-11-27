import json
from pathlib import Path
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel

from .access import can_ssn_dob
from .common import C, GOV_ID_KEYS, PHASES, actor, encrypt, get_or_404, hide_dob, new_id, now
from .residents import CaseManager, Housing, ResidentIn, create_resident

SCHEMA_VERSION = "2026-10-tea-1"
QUESTIONS = json.loads((Path(__file__).parent / "intake_questions.json").read_text())
SENSITIVE = {q["key"] for q in QUESTIONS if q.get("sensitive")}
GOV_LABELS = {"ss_card": "Social Security Card", "birth_certificate": "Birth Certificate",
              "state_id": "State ID", "dd214": "DD-214 (veterans)"}
GOV_OPTS = [{"value": "missing", "label": "Missing"}, {"value": "in_progress", "label": "In progress"},
            {"value": "recovered", "label": "Recovered"}]
PROFILE_KEYS = {"first_name", "last_name", "preferred_name", "intake_date", "current_phase", "housing", "ssn",
                *[f"gov.{k}" for k in GOV_ID_KEYS]}


class IntakeSubmit(BaseModel):
    answers: dict


class Review(BaseModel):
    status: str
    note: Optional[str] = None


async def _housing_tree(db) -> list:
    occupied = {d["housing"]["bed_id"] for d in await db[C["residents"]].find(
        {"status": "active", "housing.bed_id": {"$ne": None}}, {"housing": 1}).to_list(5000)}
    props = await db[C["properties"]].find({}, {"_id": 0}).sort("name", 1).to_list(500)
    return [{"value": p["id"], "label": p["name"], "rooms": [
        {"value": r["id"], "label": r["name"], "beds": [
            {"value": b["id"], "label": b["name"]} for b in r.get("beds", [])
            if b["id"] not in occupied and not b.get("staff_hold")]}
        for r in p.get("rooms", [])]} for p in props]


def _mask(intake: dict, user: dict) -> dict:
    answers = {k: ("encrypted" if isinstance(v, str) and v.startswith("phi:") else v)
               for k, v in (intake.get("answers") or {}).items()}
    return {**intake, "answers": answers if can_ssn_dob(user) else hide_dob(answers)}


def build(db, get_user) -> APIRouter:
    r = APIRouter(prefix="/re/intake", tags=["resident-engine"])

    @r.get("/schema")
    async def schema(user=Depends(get_user)):
        identity = [
            {"key": "first_name", "label": "First Name", "type": "text", "required": True},
            {"key": "last_name", "label": "Last Name", "type": "text", "required": True},
            {"key": "preferred_name", "label": "Preferred Name / Alias", "type": "text"},
            {"key": "dob", "label": "Date of Birth", "type": "date"},
            {"key": "phone", "label": "Phone Number", "type": "phone"},
            {"key": "email", "label": "Email Address", "type": "email"},
        ]
        program = [
            {"key": "intake_date", "label": "Intake Date", "type": "date", "required": True, "default": now()[:10]},
            {"key": "current_phase", "label": "Phase", "type": "select", "required": True, "default": "I",
             "options": [{"value": p, "label": f"Phase {p}"} for p in PHASES]},
            {"key": "housing", "label": "Housing (property · room · bed)", "type": "housing",
             "properties": await _housing_tree(db)},
        ]
        gov = [{"key": "ssn", "label": "Social Security #", "type": "text", "sensitive": True,
                "placeholder": "9 digits"}] + [
            {"key": f"gov.{k}", "label": GOV_LABELS[k], "type": "select", "default": "missing", "options": GOV_OPTS}
            for k in GOV_ID_KEYS]
        return {"version": SCHEMA_VERSION, "sections": [
            {"id": "identity", "title": "Identity", "fields": identity},
            {"id": "program", "title": "Program & Housing", "fields": program},
            {"id": "questions", "title": "Intake Questions",
             "description": "Sensitive answers are encrypted before they are saved.", "fields": QUESTIONS},
            {"id": "gov", "title": "Government IDs", "fields": gov},
        ]}

    @r.get("")
    async def list_intakes(resident_id: Optional[str] = None, status: Optional[str] = None,
                           user=Depends(get_user)):
        flt = {k: v for k, v in {"resident_id": resident_id, "status": status}.items() if v}
        docs = await db[C["intake"]].find(flt, {"_id": 0}).sort("submitted_at", -1).to_list(500)
        return {"intakes": [_mask(d, user) for d in docs]}

    @r.get("/{intake_id}")
    async def get_intake(intake_id: str, user=Depends(get_user)):
        return _mask(await get_or_404(db, "intake", intake_id, "Intake"), user)

    @r.post("/submit", status_code=201)
    async def submit(body: IntakeSubmit, user=Depends(get_user)):
        a = body.answers
        h = a.get("housing") or {}
        resident = await create_resident(db, ResidentIn(
            first_name=a.get("first_name") or "", last_name=a.get("last_name") or "",
            preferred_name=a.get("preferred_name") or None, intake_date=a.get("intake_date"),
            current_phase=a.get("current_phase") or "I",
            housing=Housing(property_id=h.get("property"), room_id=h.get("room"), bed_id=h.get("bed")) if h else None,
            case_manager=await _house_manager(db, h.get("property")),
            government_ids={"ssn": a.get("ssn"), **{k: a[f"gov.{k}"] for k in GOV_ID_KEYS if a.get(f"gov.{k}")}},
        ), user)
        answers = {}
        for k, v in a.items():
            if k in PROFILE_KEYS or v in (None, ""):
                continue
            answers[k] = encrypt(str(v)) if k in SENSITIVE else v
        ts = now()
        intake = {"id": new_id(), "resident_id": resident["id"], "status": "submitted",
                  "schema_version": SCHEMA_VERSION, "answers": answers, "submitted_at": ts,
                  "submitted_by": actor(user), "reviewed_by": None, "reviewed_at": None, "created_at": ts}
        await db[C["intake"]].insert_one(dict(intake))
        return {"resident": {k: resident[k] for k in ("id", "first_name", "last_name", "status", "current_phase",
                                                       "intake_date")}, "intake": _mask(intake, user)}

    @r.patch("/{intake_id}/review")
    async def review(intake_id: str, body: Review, user=Depends(get_user)):
        if body.status not in ("approved", "rejected"):
            raise HTTPException(status_code=422, detail="status must be approved or rejected")
        await get_or_404(db, "intake", intake_id, "Intake")
        await db[C["intake"]].update_one({"id": intake_id}, {"$set": {
            "status": body.status, "review_note": body.note, "reviewed_by": actor(user), "reviewed_at": now()}})
        return _mask(await get_or_404(db, "intake", intake_id, "Intake"), user)

    @r.delete("/{intake_id}")
    async def delete_intake(intake_id: str, user=Depends(get_user)):
        res = await db[C["intake"]].delete_one({"id": intake_id})
        if not res.deleted_count:
            raise HTTPException(status_code=404, detail="Intake not found")
        return {"ok": True}

    return r


async def _house_manager(db, property_id: Optional[str]) -> Optional[CaseManager]:
    if not property_id:
        return None
    p = await db[C["properties"]].find_one({"id": property_id}, {"house_manager": 1})
    hm = (p or {}).get("house_manager") or {}
    return CaseManager(name=hm.get("name"), email=hm.get("email")) if hm else None

