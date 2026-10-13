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
        q = {"status": status} if status else {}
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
