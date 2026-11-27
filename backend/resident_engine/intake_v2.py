"""Structured intake (schema v2) stored in re_intake. not_started → in_progress → complete.
Health & Legal (PHI) values are Fernet-encrypted per field (HOH2_PHI_KEY) and only returned to view_resident_phi staff."""
import json
from typing import Any, Dict

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel

from .access import can_phi, can_ssn_dob, history_entry, log_resident, require_cm, resident_for
from .common import C, actor, decrypt, encrypt, hide_dob, is_masked, new_id, now

YES_NO = [["yes", "Yes"], ["no", "No"]]
SECTIONS = [
    {"key": "personal", "label": "Personal Information", "fields": [
        ("legal_name", "Legal name", "text", True), ("preferred_name", "Preferred name", "text"),
        ("date_of_birth", "Date of birth", "date", True),
        ("gender", "Gender", [["female", "Female"], ["male", "Male"], ["non_binary", "Non-binary"], ["prefer_not", "Prefer not to say"], ["other", "Other"]]),
        ("race_ethnicity", "Race / ethnicity", "text"), ("phone", "Phone", "text"), ("email", "Email", "email"),
        ("emergency_contact_name", "Emergency contact name", "text"), ("emergency_contact_phone", "Emergency contact phone", "text"),
        ("emergency_contact_relationship", "Emergency contact relationship", "text")]},
    {"key": "housing", "label": "Housing History", "fields": [
        ("last_known_address", "Last known address", "text"), ("length_of_homelessness", "Length of homelessness", "text"),
        ("prior_shelter_stays", "Prior shelter stays", YES_NO), ("prior_shelter_count", "How many shelter stays", "number"),
        ("reason_for_homelessness", "Reason for homelessness", "textarea")]},
    {"key": "employment", "label": "Employment and Income", "fields": [
        ("employment_status", "Current employment status", [["full_time", "Employed full-time"], ["part_time", "Employed part-time"], ["unemployed", "Unemployed"], ["disabled", "Unable to work / disabled"], ["student", "Student"], ["retired", "Retired"]]),
        ("employer_name", "Employer name", "text"), ("income_amount", "Income amount", "number"),
        ("income_frequency", "Income frequency", [["weekly", "Weekly"], ["biweekly", "Bi-weekly"], ["monthly", "Monthly"], ["annual", "Annual"], ["none", "No income"]])]},
    {"key": "health", "label": "Health and Legal", "phi": True, "fields": [
        ("current_medications", "Current medications", "textarea"), ("medical_conditions", "Medical conditions", "textarea"),
        ("mental_health_history", "Mental health history", "textarea"), ("substance_use_history", "Substance use history", "textarea"),
        ("legal_history", "Legal history", "textarea"), ("outstanding_warrants", "Outstanding warrants", YES_NO),
        ("probation_parole_status", "Probation / parole status", [["none", "None"], ["probation", "Probation"], ["parole", "Parole"], ["both", "Probation and parole"]])]},
    {"key": "agreement", "label": "Program Agreement", "fields": [
        ("agreed", "I have read and agree to the program rules", "checkbox", True)]},
]
FIELDS = {s["key"]: {f[0]: f for f in s["fields"]} for s in SECTIONS}
REQUIRED = [(s["key"], f[0]) for s in SECTIONS for f in s["fields"] if len(f) > 3 and f[3]]


def schema(phi: bool) -> list:
    out = []
    for s in SECTIONS:
        if s.get("phi") and not phi:
            continue
        out.append({**{k: v for k, v in s.items() if k != "fields"}, "fields": [
            {"key": f[0], "label": f[1], "type": f[2] if isinstance(f[2], str) else "select",
             "options": f[2] if isinstance(f[2], list) else None, "required": len(f) > 3 and f[3]} for f in s["fields"]]})
    return out


def _dec(v):
    if isinstance(v, str) and v.startswith("phi:"):
        raw = decrypt(v)
        return json.loads(raw) if raw is not None else None
    return v


class IntakeSave(BaseModel):
    sections: Dict[str, Dict[str, Any]]


def build(db, get_user) -> APIRouter:
    r = APIRouter(prefix="/re", tags=["resident-intake-v2"])

    async def _doc(rid: str) -> dict:
        return await db[C["intake"]].find_one({"resident_id": rid, "schema_version": 2}, {"_id": 0}) or {}

    def _view(doc: dict, res: dict, user: dict, legacy: dict) -> dict:
        secs = dict(doc.get("sections") or {})
        phi = can_phi(user)
        if phi:
            secs["health"] = {k: _dec(v) for k, v in (secs.get("health") or {}).items()}
        else:
            secs.pop("health", None)
        if not can_ssn_dob(user) and secs.get("personal"):
            secs["personal"] = hide_dob(secs["personal"])
        ans = (legacy or {}).get("answers") or {}
        if not can_ssn_dob(user):
            ans = hide_dob(ans)
        legacy_view = {k: (_dec_plain(v) if phi else "hidden — PHI") if isinstance(v, str) and v.startswith("phi:") else v
                       for k, v in ans.items()} if legacy else None
        return {"resident_id": res["id"], "status": res.get("intake_status") or "not_started", "id": doc.get("id"),
                "sections": secs, "completed_at": doc.get("completed_at"), "updated_at": doc.get("updated_at"),
                "can_view_phi": phi, "schema": schema(phi), "legacy_answers": legacy_view}

    def _dec_plain(v):
        return decrypt(v)

    async def _legacy(rid: str) -> dict:
        return await db[C["intake"]].find_one({"resident_id": rid, "schema_version": {"$ne": 2}}, {"_id": 0},
                                              sort=[("created_at", -1)]) or {}

    @r.get("/intake-form/schema")
    async def get_schema(user=Depends(get_user)):
        require_cm(user)
        return {"sections": schema(can_phi(user)), "can_view_phi": can_phi(user)}

    @r.get("/residents/{rid}/intake-form")
    async def get_form(rid: str, user=Depends(get_user)):
        res = await resident_for(db, user, rid)
        return _view(await _doc(rid), res, user, await _legacy(rid))

    @r.put("/residents/{rid}/intake-form")
    async def save_form(rid: str, body: IntakeSave, user=Depends(get_user)):
        res = await resident_for(db, user, rid)
        if "health" in body.sections and not can_phi(user):
            raise HTTPException(status_code=403, detail="view_resident_phi is required to edit Health and Legal")
        doc = await _doc(rid)
        secs = dict(doc.get("sections") or {})
        for key, vals in body.sections.items():
            if key not in FIELDS:
                raise HTTPException(status_code=422, detail=f"Unknown section {key}")
            bad = set(vals) - set(FIELDS[key])
            if bad:
                raise HTTPException(status_code=422, detail=f"Unknown fields in {key}: {sorted(bad)}")
            cur = dict(secs.get(key) or {})
            for f, v in vals.items():
                if is_masked(v):
                    continue  # year-only date of birth from someone without the checkbox: keep the real one
                if key == "health":
                    cur[f] = None if v in (None, "") else encrypt(json.dumps(v))
                elif key == "agreement":
                    cur["agreed"] = bool(v)
                    cur["agreed_at"] = (cur.get("agreed_at") or now()) if v else None
                else:
                    cur[f] = v
            secs[key] = cur
        status = res.get("intake_status") or "not_started"
        new_status = "in_progress" if status == "not_started" else status
        if doc:
            await db[C["intake"]].update_one({"id": doc["id"]}, {"$set": {"sections": secs, "updated_at": now(),
                                                                          "updated_by": actor(user)}})
        else:
            await db[C["intake"]].insert_one({"id": new_id(), "resident_id": rid, "schema_version": 2,
                                              "status": new_status, "sections": secs, "created_at": now(),
                                              "created_by": actor(user), "updated_at": now()})
        agr = secs.get("agreement") or {}
        extra = {"intake_status": new_status, "program_agreement_signed_at": agr.get("agreed_at")}
        if new_status != status:
            await log_resident(db, rid, history_entry(user, "intake", status, new_status, "Intake started"), extra)
        else:
            await db[C["residents"]].update_one({"id": rid}, {"$set": extra})
        await db[C["intake"]].update_one({"resident_id": rid, "schema_version": 2}, {"$set": {"status": new_status}})
        return _view(await _doc(rid), {**res, **extra}, user, await _legacy(rid))

    @r.post("/residents/{rid}/intake-form/complete")
    async def complete(rid: str, user=Depends(get_user)):
        res = await resident_for(db, user, rid)
        doc = await _doc(rid)
        if res.get("intake_status") == "complete":
            raise HTTPException(status_code=409, detail="Intake is already complete")
        secs = doc.get("sections") or {}
        missing = [f"{s}.{f}" for s, f in REQUIRED if not (secs.get(s) or {}).get(f)]
        if missing:
            raise HTTPException(status_code=422, detail=f"Complete the required fields first: {', '.join(missing)}")
        prev = res.get("intake_status") or "not_started"
        await db[C["intake"]].update_one({"id": doc["id"]}, {"$set": {"status": "complete", "completed_at": now(),
                                                                      "completed_by": actor(user)}})
        await log_resident(db, rid, history_entry(user, "intake", prev, "complete", "Intake completed"),
                           {"intake_status": "complete", "intake_completed_at": now()})
        return _view(await _doc(rid), {**res, "intake_status": "complete"}, user, await _legacy(rid))

    return r
