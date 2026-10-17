"""Template Library (doc_templates) + the SA-extensible document_type list (doc_config)."""
import re
from typing import List, Literal, Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from .common import C, DEFAULT_TYPES, FIELD_TYPES, actor, get_or_404, history_entry, new_id, now, require_pmc, \
    require_sa, transition


class VarField(BaseModel):
    field_name: Optional[str] = Field(default=None, max_length=60)
    label: str = Field(min_length=1, max_length=120)
    field_type: Literal[FIELD_TYPES] = "text"
    required: bool = False


class TemplateIn(BaseModel):
    template_name: str = Field(min_length=1, max_length=160)
    document_type: str = Field(min_length=1, max_length=80)
    description: str = Field(default="", max_length=1000)
    base_prompt: str = Field(min_length=1, max_length=8000)
    variable_fields: List[VarField] = []
    org_header: bool = True


class TypeIn(BaseModel):
    name: str = Field(min_length=1, max_length=80)


async def document_types(db) -> list:
    cfg = await db[C["config"]].find_one({"key": "document_types"}, {"_id": 0}) or {}
    return DEFAULT_TYPES + [t for t in cfg.get("values", []) if t not in DEFAULT_TYPES]


def _fields(fields: List[VarField]) -> list:
    out, seen = [], set()
    for f in fields:
        name = re.sub(r"[^a-z0-9]+", "_", (f.field_name or f.label).lower()).strip("_")[:60] or "field"
        while name in seen:
            name += "_2"
        seen.add(name)
        out.append({**f.model_dump(), "field_name": name})
    return out


def build(db, get_user) -> APIRouter:
    r = APIRouter(prefix="/doc", tags=["doc-templates"])

    async def _check_type(t: str):
        if t not in await document_types(db):
            raise HTTPException(status_code=400, detail=f"Unknown document type '{t}'")

    @r.get("/config")
    async def config(_=Depends(get_user)):
        return {"document_types": await document_types(db), "field_types": list(FIELD_TYPES)}

    @r.post("/config/document-types", status_code=201)
    async def add_type(body: TypeIn, user=Depends(get_user)):
        require_sa(user, "add document types")
        name = body.name.strip()
        if name.lower() in {t.lower() for t in await document_types(db)}:
            raise HTTPException(status_code=409, detail="That document type already exists")
        await db[C["config"]].update_one({"key": "document_types"}, {"$push": {"values": name},
                                         "$set": {"updated_at": now(), "updated_by": actor(user)}}, upsert=True)
        return {"document_types": await document_types(db)}

    @r.get("/templates")
    async def list_templates(status: Optional[str] = None, _=Depends(get_user)):
        q = {"archived": {"$ne": True}, **({"status": status} if status else {})}
        return {"templates": await db[C["templates"]].find(q, {"_id": 0}).sort("created_at", -1).to_list(1000)}

    @r.get("/templates/{tid}")
    async def get_template(tid: str, _=Depends(get_user)):
        return await get_or_404(db, "templates", tid, "Template")

    @r.post("/templates", status_code=201)
    async def create(body: TemplateIn, user=Depends(get_user)):
        require_pmc(user, "create templates")
        await _check_type(body.document_type)
        doc = {"id": new_id(), **body.model_dump(), "variable_fields": _fields(body.variable_fields),
               "status": "active", "created_by": actor(user), "created_at": now(), "updated_at": now(),
               "history": [history_entry(user, None, "active", "Created")]}
        await db[C["templates"]].insert_one(dict(doc))
        return doc

    @r.put("/templates/{tid}")
    async def update(tid: str, body: TemplateIn, user=Depends(get_user)):
        require_pmc(user, "edit templates")
        rec = await get_or_404(db, "templates", tid, "Template")
        if rec["status"] == "archived":
            raise HTTPException(status_code=400, detail="Archived templates cannot be edited")
        await _check_type(body.document_type)
        patch = {**body.model_dump(), "variable_fields": _fields(body.variable_fields), "updated_at": now()}
        await db[C["templates"]].update_one({"id": tid}, {"$set": patch, "$push": {
            "history": history_entry(user, rec["status"], rec["status"], "Edited")}})
        return {**rec, **patch}

    @r.post("/templates/{tid}/archive")
    async def archive(tid: str, user=Depends(get_user)):
        require_pmc(user, "archive templates")
        rec = await get_or_404(db, "templates", tid, "Template")
        if rec["status"] == "archived":
            raise HTTPException(status_code=400, detail="Template is already archived")
        return await transition(db, "templates", rec, "archived", user, "Archived")

    return r


_FEE = ("Reference TEA's standard Program Fee: $300 flat weekly, split $175 Rent plus $125 Case Management, and the "
        "$500 weekly Earnings Cap (anything above auto-diverts to the resident's savings).")
STARTERS = [
    {"seed_key": "starter_program_agreement", "template_name": "Resident Program Agreement", "document_type": "Program Agreement",
     "description": "Standard residential program agreement covering fees, earnings cap and house rules.",
     "base_prompt": ("Draft a residential Program Agreement between The Exchange Alliance (TEA) and the resident named below. "
                     f"{_FEE} Include sections: Parties, Program Overview, Program Fee and Payment Schedule (weekly due day), "
                     "Earnings Cap and Savings Diversion, House Rules (100-Point Demerit System, One-Hour Rule, 6-to-10 "
                     "Immersion Protocol), Resident Responsibilities, TEA Responsibilities, C2C Initiative eligibility after "
                     "graduation, Exit and Discharge, and Acknowledgment with signature lines for the resident and a TEA PMC lead."),
     "variable_fields": [{"label": "Resident full name", "field_type": "text", "required": True},
                         {"label": "Property / house", "field_type": "text", "required": True},
                         {"label": "Move-in date", "field_type": "date", "required": True},
                         {"label": "Weekly payment due day", "field_type": "text", "required": False},
                         {"label": "Case manager", "field_type": "text", "required": False}]},
    {"seed_key": "starter_mou", "template_name": "Partner Memorandum of Understanding", "document_type": "MOU",
     "description": "MOU between TEA and a partner organization defining roles, referrals and fee responsibilities.",
     "base_prompt": ("Draft a Memorandum of Understanding between The Exchange Alliance (TEA) and the partner organization "
                     "below. Include: Purpose, Parties, Term, Roles and Responsibilities of each party, Referral Process, "
                     f"Program Fees (when the partner sponsors or refers residents: {_FEE}), Confidentiality and data "
                     "handling, Non-exclusivity, Termination, and signature lines for both parties' authorized signers."),
     "variable_fields": [{"label": "Partner organization", "field_type": "text", "required": True},
                         {"label": "Partner signer name and title", "field_type": "text", "required": True},
                         {"label": "Effective date", "field_type": "date", "required": True},
                         {"label": "Term (months)", "field_type": "number", "required": False},
                         {"label": "Scope of partnership", "field_type": "textarea", "required": True}]},
    {"seed_key": "starter_reference_letter", "template_name": "Resident Reference Letter", "document_type": "Reference Letter",
     "description": "Character / progress reference letter for a resident (employment, housing or court).",
     "base_prompt": ("Write a professional reference letter on behalf of The Exchange Alliance (TEA) for the resident below. "
                     "Describe their participation and progress factually using only the details provided. Where relevant, "
                     f"note consistent payment of the weekly program fee ({_FEE}). Close with an offer to verify by "
                     "contacting TEA and a signature line for the PMC lead."),
     "variable_fields": [{"label": "Resident full name", "field_type": "text", "required": True},
                         {"label": "Addressed to", "field_type": "text", "required": False},
                         {"label": "Purpose (employment, housing, court)", "field_type": "text", "required": True},
                         {"label": "Program start date", "field_type": "date", "required": False},
                         {"label": "Key achievements", "field_type": "textarea", "required": False}]},
]


async def seed_starters(db) -> None:
    """Idempotent: each starter is inserted once (by seed_key); later edits/archives are never overwritten."""
    for s in STARTERS:
        if await db[C["templates"]].find_one({"seed_key": s["seed_key"]}, {"_id": 1}):
            continue
        fields = _fields([VarField(**f) for f in s["variable_fields"]])
        await db[C["templates"]].insert_one({
            "id": new_id(), **s, "variable_fields": fields, "org_header": True, "status": "active",
            "created_by": {"id": None, "name": "System (starter template)", "email": None},
            "created_at": now(), "updated_at": now(), "history": [history_entry(None, None, "active", "Starter template")]})
