"""Signatures list, read-only Document Vault, and the summary-chip stats for the five Document Engine cards."""
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException

from . import signing
from .common import C, get_or_404
from .documents import stream_pdf

VAULT_STATUSES = ["finalized", "assigned", "signed", "voided"]


async def doc_stats(db) -> dict:
    await signing.expire_stale(db)
    a = db[C["assignments"]]
    return {"active_templates": await db[C["templates"]].count_documents({"status": "active"}),
            "open_drafts": await db[C["documents"]].count_documents({"status": {"$in": ["draft", "review"]}}),
            "pending_assignments": await a.count_documents({"status": {"$in": list(signing.OPEN)}}),
            "pending_signatures": await a.count_documents({"status": {"$in": list(signing.OPEN)},
                                                           "assignment_type": "signature_required"})}


def build(db, get_user) -> APIRouter:
    r = APIRouter(prefix="/doc", tags=["doc-vault"])

    @r.get("/stats")
    async def stats(_=Depends(get_user)):
        return await doc_stats(db)

    @r.get("/signatures")
    async def signatures(_=Depends(get_user)):
        await signing.expire_stale(db)
        rows = await db[C["signatures"]].find({}, {"_id": 0}).sort("signed_at", -1).to_list(2000)
        pending = await db[C["assignments"]].find({"assignment_type": "signature_required", "status": {"$in": list(signing.OPEN)}},
                                                  {"_id": 0, "token": 0}).sort("created_at", -1).to_list(2000)
        titles = {d["id"]: d["title"] async for d in db[C["documents"]].find(
            {"id": {"$in": [x["document_id"] for x in pending]}}, {"_id": 0, "id": 1, "title": 1})}
        return {"signatures": rows, "pending": [{**x, "document_title": titles.get(x["document_id"])} for x in pending]}

    @r.get("/signatures/{sid}/pdf")
    async def signed_pdf(sid: str, _=Depends(get_user)):
        sig = await get_or_404(db, "signatures", sid, "Signature")
        return await stream_pdf(sig.get("pdf_signed_url"), f"{sig['document_title']} signed")

    @r.get("/vault")
    async def vault(document_type: Optional[str] = None, status: Optional[str] = None,
                    recipient_type: Optional[str] = None, date_from: Optional[str] = None,
                    date_to: Optional[str] = None, q: Optional[str] = None, _=Depends(get_user)):
        await signing.expire_stale(db)
        dq = {"status": {"$in": status.split(",") if status else VAULT_STATUSES}}
        if document_type:
            dq["document_type"] = document_type
        docs = await db[C["documents"]].find(dq, {"_id": 0, "ai_draft": 0, "edited_content": 0, "final_content": 0,
                                                  "history": 0}).sort("finalized_at", -1).to_list(2000)
        ids = [d["id"] for d in docs]
        by_doc = {}
        async for a in db[C["assignments"]].find({"document_id": {"$in": ids}}, {"_id": 0, "token": 0, "history": 0}):
            by_doc.setdefault(a["document_id"], []).append(a)
        sigs = {s["assignment_id"]: s async for s in db[C["signatures"]].find({"document_id": {"$in": ids}}, {"_id": 0})}
        rows = []
        for d in docs:
            base = {"document_id": d["id"], "title": d["title"], "document_type": d["document_type"],
                    "document_status": d["status"], "finalized_at": d.get("finalized_at")}
            for a in by_doc.get(d["id"]) or [None]:
                s = sigs.get(a["id"]) if a else None
                rows.append({**base, "assignment_id": a and a["id"], "assignment_status": a and a["status"],
                             "recipient_type": a and a["recipient_type"], "recipient_name": a and a["recipient_name"],
                             "assigned_at": a and a["created_at"], "signed_at": s and s["signed_at"],
                             "signature_id": s and s["id"], "has_signed_pdf": bool(s and s.get("pdf_signed_url"))})
        if recipient_type:
            rows = [x for x in rows if x["recipient_type"] == recipient_type]
        when = lambda x: (x["assigned_at"] or x["finalized_at"] or "")[:10]  # noqa: E731
        if date_from:
            rows = [x for x in rows if when(x) >= date_from]
        if date_to:
            rows = [x for x in rows if when(x) and when(x) <= date_to]
        if q:
            ql = q.lower()
            rows = [x for x in rows if ql in f"{x['title']} {x['recipient_name'] or ''}".lower()]
        return {"rows": rows}

    @r.get("/vault/download")
    async def download(document_id: str, signature_id: Optional[str] = None, _=Depends(get_user)):
        doc = await get_or_404(db, "documents", document_id, "Document")
        if signature_id:
            sig = await db[C["signatures"]].find_one({"id": signature_id, "document_id": document_id}, {"_id": 0})
            if not sig:
                raise HTTPException(status_code=404, detail="Signature not found")
            return await stream_pdf(sig.get("pdf_signed_url"), f"{doc['title']} signed")
        return await stream_pdf(doc.get("pdf_url"), doc["title"])

    return r
