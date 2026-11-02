import asyncio
import hashlib
from typing import Optional

from pydantic import BaseModel
from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile
from fastapi.responses import Response

from documents import APP_NAME, get_object, put_object

from .access import can_phi, has, require_cm, require_sa, resident_for, resident_scope
from .common import C, actor, new_id, now

MAX_BYTES = 25 * 1024 * 1024
DOC_TYPES = ("id_government", "social_security", "birth_certificate", "lease", "employment_letter", "court_order",
             "medical_record", "signed_agreement", "demerit_writeup", "paystub", "other")
PHI_TYPES = {"medical_record", "court_order"}
LEGACY_MAP = {"government_id": "id_government", "medical": "medical_record", "legal": "court_order",
              "employment": "employment_letter", "signed_agreement": "other", "case_file": "other", "photo": "other"}


async def store_file(resident_id: str, filename: str, data: bytes, content_type: str) -> str:
    ext = filename.rsplit(".", 1)[-1].lower() if "." in filename else "bin"
    path = f"{APP_NAME}/re/{resident_id}/{new_id()}.{ext}"
    await asyncio.to_thread(put_object, path, data, content_type)
    return path


def build(db, get_user) -> APIRouter:
    r = APIRouter(prefix="/re/documents", tags=["resident-documents"])
    col = db[C["documents"]]
    HIDE = {"_id": 0, "storage_path": 0}

    async def _load(doc_id: str, user: dict) -> dict:
        require_cm(user)
        doc = await col.find_one({"id": doc_id}, {"_id": 0})
        if not doc or (doc.get("is_phi") and not can_phi(user)):
            raise HTTPException(status_code=404, detail="Document not found")
        await resident_for(db, user, doc["resident_id"])
        return doc

    async def _read_resident(rid: str, user: dict) -> dict:
        """Read-only: every staff member (not desk partners) can view a resident's documents, PHI included (owner decision, 2026-11)."""
        if user.get("role") == "partner_user":
            raise HTTPException(status_code=403, detail="Staff access required")
        res = await db[C["residents"]].find_one({"id": rid, **resident_scope(user)}, {"_id": 0, "id": 1})
        if not res:
            raise HTTPException(status_code=404, detail="Resident not found")
        return res

    def _hist(user, frm, to, note=""):
        return {"at": now(), "actor": actor(user), "from_status": frm, "to_status": to, "note": note}

    @r.get("")
    async def list_documents(resident_id: str, status: Optional[str] = None, document_type: Optional[str] = None,
                             user=Depends(get_user)):
        await _read_resident(resident_id, user)
        flt = {"resident_id": resident_id, **({"status": status} if status else {}),
               **({"document_type": document_type} if document_type else {})}
        docs = await col.find(flt, HIDE).sort("uploaded_at", -1).to_list(1000)
        active = await col.count_documents({**flt, "status": "active"})
        return {"documents": docs, "types": list(DOC_TYPES), "phi_types": sorted(PHI_TYPES), "active_count": active,
                "can_view_phi": can_phi(user), "can_edit": has(user, "case_manager")}

    @r.post("/upload", status_code=201)
    async def upload(resident_id: str = Form(...), document_type: str = Form(...), label: str = Form(""),
                     notes: str = Form(""), file: UploadFile = File(...), user=Depends(get_user)):
        await resident_for(db, user, resident_id)
        if document_type not in DOC_TYPES:
            raise HTTPException(status_code=422, detail=f"document_type must be one of {list(DOC_TYPES)}")
        if document_type in PHI_TYPES and not can_phi(user):
            raise HTTPException(status_code=403, detail="view_resident_phi is required for medical and legal documents")
        data = await file.read()
        if not data:
            raise HTTPException(status_code=422, detail="File is empty")
        if len(data) > MAX_BYTES:
            raise HTTPException(status_code=413, detail="File is larger than 25 MB")
        ctype = file.content_type or "application/octet-stream"
        path = await store_file(resident_id, file.filename or "file", data, ctype)
        doc_id = new_id()
        doc = {"id": doc_id, "resident_id": resident_id, "document_type": document_type,
               "label": label.strip() or file.filename or document_type, "file_url": f"/api/re/documents/{doc_id}/file",
               "file_name": file.filename, "content_type": ctype, "size_bytes": len(data), "storage_path": path,
               "is_phi": document_type in PHI_TYPES, "notes": notes.strip(), "status": "active",
               "uploaded_by": actor(user), "uploaded_at": now(), "created_at": now(),
               "history": [_hist(user, None, "active", "uploaded")]}
        await col.insert_one(dict(doc))
        doc.pop("storage_path")
        return doc

    @r.get("/signed")
    async def signed_list(resident_id: str, user=Depends(get_user)):
        await _read_resident(resident_id, user)
        rows = await db.doc_requests.find({"person_type": "resident", "person_id": resident_id, "status": "signed"},
                                          {"_id": 0, "id": 1, "title": 1, "kind": 1, "signed_at": 1, "signed_at_local": 1}).sort("signed_at", -1).to_list(500)
        return {"signed": rows}

    @r.get("/signed/{qid}/file")
    async def signed_file(qid: str, user=Depends(get_user)):
        if user.get("role") == "partner_user":
            raise HTTPException(status_code=403, detail="Staff access required")
        q = await db.doc_requests.find_one({"id": qid, "person_type": "resident", "status": "signed"}, {"_id": 0})
        if not q or not q.get("signed_path"):
            raise HTTPException(status_code=404, detail="Signed document not found")
        await _read_resident(q["person_id"], user)
        data, _ = await asyncio.to_thread(get_object, q["signed_path"])
        if hashlib.sha256(data).hexdigest() != q.get("signed_sha256"):
            raise HTTPException(status_code=409, detail="This signed copy doesn't match its tamper seal. Contact a super admin.")
        name = f'{q.get("title") or "document"} - {q.get("person_name") or ""} (signed).pdf'.replace('"', "")
        return Response(content=data, media_type="application/pdf", headers={"Content-Disposition": f'attachment; filename="{name}"'})

    @r.get("/{document_id}/file")
    async def download(document_id: str, user=Depends(get_user)):
        doc = await col.find_one({"id": document_id}, {"_id": 0})
        if not doc:
            raise HTTPException(status_code=404, detail="Document not found")
        await _read_resident(doc["resident_id"], user)
        data, ctype = await asyncio.to_thread(get_object, doc["storage_path"])
        name = (doc.get("file_name") or "document").replace('"', "")
        return Response(content=data, media_type=doc.get("content_type") or ctype,
                        headers={"Content-Disposition": f'inline; filename="{name}"'})

    async def _move(document_id: str, user: dict, frm: str, to: str, note: str) -> dict:
        require_sa(user, f"{'archive' if to == 'archived' else 'restore'} documents")
        doc = await _load(document_id, user)
        if doc.get("status", "active") != frm:
            raise HTTPException(status_code=409, detail=f"Document is {doc.get('status')}")
        await col.update_one({"id": document_id}, {"$set": {"status": to, f"{to}_at": now(), f"{to}_by": actor(user)},
                                                   "$push": {"history": _hist(user, frm, to, note)}})
        return await col.find_one({"id": document_id}, HIDE)

    class DocEdit(BaseModel):
        label: Optional[str] = None
        document_type: Optional[str] = None
        is_phi: Optional[bool] = None

    @r.patch("/{document_id}")
    async def edit(document_id: str, body: DocEdit, user=Depends(get_user)):
        doc = await _load(document_id, user)
        upd = {k: v for k, v in body.model_dump().items() if v is not None}
        if "label" in upd:
            upd["label"] = upd["label"].strip() or doc.get("label")
        if upd.get("document_type") and upd["document_type"] not in DOC_TYPES:
            raise HTTPException(status_code=422, detail=f"document_type must be one of {list(DOC_TYPES)}")
        if upd.get("document_type", doc.get("document_type")) in PHI_TYPES:
            upd["is_phi"] = True
        if (upd.get("is_phi") or upd.get("document_type") in PHI_TYPES) and not can_phi(user):
            raise HTTPException(status_code=403, detail="view_resident_phi is required for medical and legal documents")
        changes = {k: {"from": doc.get(k), "to": v} for k, v in upd.items() if doc.get(k) != v}
        if changes:
            await col.update_one({"id": document_id}, {"$set": {**upd, "edited_at": now(), "edited_by": actor(user)},
                                                       "$push": {"history": {"at": now(), "actor": actor(user), "action": "edited", "changes": changes}}})
        return await col.find_one({"id": document_id}, HIDE)

    @r.patch("/{document_id}/archive")
    async def archive(document_id: str, user=Depends(get_user)):
        return await _move(document_id, user, "active", "archived", "archived")

    @r.patch("/{document_id}/restore")
    async def restore(document_id: str, user=Depends(get_user)):
        return await _move(document_id, user, "archived", "active", "restored")

    @r.delete("/{document_id}")
    async def delete_document(document_id: str, user=Depends(get_user)):
        return await _move(document_id, user, "active", "archived", "archived (delete)")

    return r


async def backfill(db) -> None:
    async for d in db[C["documents"]].find({"document_type": {"$exists": False}}, {"_id": 0, "id": 1, "kind": 1, "file_name": 1}):
        t = LEGACY_MAP.get(d.get("kind"), "other")
        label = (d.get("kind") or "").replace("_", " ").capitalize() if d.get("kind") in ("signed_agreement", "case_file", "photo") else ""
        await db[C["documents"]].update_one({"id": d["id"]}, {"$set": {
            "document_type": t, "label": label or d.get("file_name") or t, "is_phi": t in PHI_TYPES,
            "status": "active", "notes": ""}})
