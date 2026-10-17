"""Document Generator (doc_documents): AI draft → PMC edits → finalize to PDF in object storage → void (SA)."""
import asyncio
import io
from typing import Dict, Optional

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field

from documents import APP_NAME, get_object, put_object

from . import llm
from .common import C, actor, get_or_404, history_entry, is_pmc, new_id, now, require_pmc, require_reason, \
    require_sa, transition
from .pdf import render_document

EDITABLE = ("draft", "review")


class DocIn(BaseModel):
    template_id: str
    title: str = Field(min_length=1, max_length=200)
    variable_values: Dict[str, Optional[str]] = {}


class ContentIn(BaseModel):
    edited_content: str = Field(min_length=1, max_length=100000)


class ReasonIn(BaseModel):
    reason: str = Field(default="", max_length=1000)


async def store_pdf(path: str, data: bytes) -> str:
    await asyncio.to_thread(put_object, path, data, "application/pdf")
    return path


async def stream_pdf(path: Optional[str], name: str) -> StreamingResponse:
    if not path:
        raise HTTPException(status_code=404, detail="No PDF for this record yet")
    data, _ = await asyncio.to_thread(get_object, path)
    safe = "".join(ch for ch in name if ch.isalnum() or ch in " -_")[:80] or "document"
    return StreamingResponse(io.BytesIO(data), media_type="application/pdf",
                             headers={"Content-Disposition": f'inline; filename="{safe}.pdf"'})


def _clean_values(template: dict, values: dict) -> dict:
    out = {}
    for f in template.get("variable_fields") or []:
        v = (values.get(f["field_name"]) or "").strip() if isinstance(values.get(f["field_name"]), str) else values.get(f["field_name"])
        if f.get("required") and not v:
            raise HTTPException(status_code=400, detail=f"'{f['label']}' is required")
        out[f["field_name"]] = v or None
    return out


def build(db, get_user) -> APIRouter:
    r = APIRouter(prefix="/doc", tags=["doc-documents"])

    async def _doc(did: str) -> dict:
        return await get_or_404(db, "documents", did, "Document")

    @r.get("/documents")
    async def list_docs(status: Optional[str] = None, _=Depends(get_user)):
        q = {"archived": {"$ne": True}, **({"status": {"$in": status.split(",")}} if status else {})}
        return {"documents": await db[C["documents"]].find(q, {"_id": 0}).sort("created_at", -1).to_list(1000)}

    @r.get("/documents/{did}")
    async def get_doc(did: str, _=Depends(get_user)):
        return await _doc(did)

    @r.post("/documents", status_code=201)
    async def create(body: DocIn, user=Depends(get_user)):
        tpl = await get_or_404(db, "templates", body.template_id, "Template")
        if tpl["status"] != "active":
            raise HTTPException(status_code=400, detail="Archived templates cannot generate new documents")
        values = _clean_values(tpl, body.variable_values)
        draft = await llm.generate(tpl, body.title.strip(), values)
        doc = {"id": new_id(), "template_id": tpl["id"], "template_name": tpl["template_name"],
               "document_type": tpl["document_type"], "org_header": tpl.get("org_header", True),
               "title": body.title.strip(), "variable_values": values, "ai_draft": draft, "edited_content": None,
               "final_content": None, "status": "draft", "finalized_by": None, "finalized_at": None, "pdf_url": None,
               "void_reason": None, "created_by": actor(user), "created_at": now(), "updated_at": now(),
               "history": [history_entry(user, None, "draft", f"AI draft generated ({llm.MODEL[1]})")]}
        await db[C["documents"]].insert_one(dict(doc))
        return doc

    @r.post("/documents/{did}/regenerate")
    async def regenerate(did: str, user=Depends(get_user)):
        rec = await _doc(did)
        if rec["status"] != "draft":
            raise HTTPException(status_code=400, detail="Only drafts can be regenerated")
        if not (is_pmc(user) or rec["created_by"].get("id") == user.get("id")):
            raise HTTPException(status_code=403, detail="Only the author or a PMC lead can regenerate")
        tpl = await get_or_404(db, "templates", rec["template_id"], "Template")
        draft = await llm.generate(tpl, rec["title"], rec["variable_values"])
        await db[C["documents"]].update_one({"id": did}, {"$set": {"ai_draft": draft, "updated_at": now()},
                                            "$push": {"history": history_entry(user, "draft", "draft", "AI draft regenerated")}})
        return {**rec, "ai_draft": draft}

    @r.put("/documents/{did}/content")
    async def edit(did: str, body: ContentIn, user=Depends(get_user)):
        require_pmc(user, "edit documents")
        rec = await _doc(did)
        if rec["status"] not in EDITABLE:
            raise HTTPException(status_code=400, detail="Finalized documents are read-only")
        await db[C["documents"]].update_one({"id": did}, {"$set": {"edited_content": body.edited_content, "updated_at": now()},
                                            "$push": {"history": history_entry(user, rec["status"], rec["status"], "Content edited")}})
        return {**rec, "edited_content": body.edited_content}

    @r.post("/documents/{did}/review")
    async def to_review(did: str, user=Depends(get_user)):
        rec = await _doc(did)
        if rec["status"] != "draft":
            raise HTTPException(status_code=400, detail="Only drafts can be sent for review")
        return await transition(db, "documents", rec, "review", user, "Sent for PMC review")

    @r.post("/documents/{did}/finalize")
    async def finalize(did: str, user=Depends(get_user)):
        require_pmc(user, "finalize documents")
        rec = await _doc(did)
        if rec["status"] not in EDITABLE:
            raise HTTPException(status_code=400, detail=f"Cannot finalize a {rec['status']} document")
        final = rec.get("edited_content") or rec["ai_draft"]
        data = render_document(rec["title"], final, rec.get("org_header", True))
        path = await store_pdf(f"{APP_NAME}/doc/documents/{did}/{new_id()}.pdf", data)
        return await transition(db, "documents", rec, "finalized", user, "Finalized and PDF generated", {
            "final_content": final, "finalized_by": actor(user), "finalized_at": now(), "pdf_url": path})

    @r.post("/documents/{did}/void")
    async def void(did: str, body: ReasonIn, user=Depends(get_user)):
        require_sa(user, "void documents")
        reason = require_reason(body.reason)
        rec = await _doc(did)
        if rec["status"] == "voided":
            raise HTTPException(status_code=400, detail="Document is already voided")
        open_q = {"document_id": did, "status": {"$in": ["pending", "viewed", "expired"]}}
        async for a in db[C["assignments"]].find(open_q, {"_id": 0}):
            await transition(db, "assignments", a, "voided", user, "Document voided", {"void_reason": reason, "token": None})
        return await transition(db, "documents", rec, "voided", user, reason, {"void_reason": reason})

    @r.get("/documents/{did}/pdf")
    async def pdf(did: str, _=Depends(get_user)):
        rec = await _doc(did)
        return await stream_pdf(rec.get("pdf_url"), rec["title"])

    return r
