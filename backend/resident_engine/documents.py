import asyncio
from typing import Optional

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile
from fastapi.responses import Response

from documents import APP_NAME, get_object, put_object

from .common import C, actor, get_or_404, new_id, now

MAX_BYTES = 25 * 1024 * 1024
KINDS = {"signed_agreement", "government_id", "case_file", "medical", "legal", "employment", "photo", "other"}


async def store_file(resident_id: str, filename: str, data: bytes, content_type: str) -> str:
    ext = filename.rsplit(".", 1)[-1].lower() if "." in filename else "bin"
    path = f"{APP_NAME}/re/{resident_id}/{new_id()}.{ext}"
    await asyncio.to_thread(put_object, path, data, content_type)
    return path


def build(db, get_user) -> APIRouter:
    r = APIRouter(prefix="/re/documents", tags=["resident-engine"])

    @r.get("")
    async def list_documents(resident_id: str, kind: Optional[str] = None, user=Depends(get_user)):  # noqa: ARG001
        flt = {"resident_id": resident_id, **({"kind": kind} if kind else {})}
        docs = await db[C["documents"]].find(flt, {"_id": 0, "storage_path": 0}).sort("uploaded_at", -1).to_list(1000)
        return {"documents": docs, "kinds": sorted(KINDS)}

    @r.post("/upload", status_code=201)
    async def upload(resident_id: str = Form(...), kind: str = Form(...), file: UploadFile = File(...),
                     user=Depends(get_user)):
        if kind not in KINDS:
            raise HTTPException(status_code=422, detail=f"kind must be one of {sorted(KINDS)}")
        await get_or_404(db, "residents", resident_id, "Resident")
        data = await file.read()
        if not data:
            raise HTTPException(status_code=422, detail="File is empty")
        if len(data) > MAX_BYTES:
            raise HTTPException(status_code=413, detail="File is larger than 25 MB")
        ctype = file.content_type or "application/octet-stream"
        path = await store_file(resident_id, file.filename or "file", data, ctype)
        doc_id = new_id()
        doc = {"id": doc_id, "resident_id": resident_id, "kind": kind,
               "file_url": f"/api/re/documents/{doc_id}/file", "file_name": file.filename,
               "content_type": ctype, "size_bytes": len(data), "storage_path": path,
               "uploaded_by": actor(user), "uploaded_at": now(), "created_at": now()}
        await db[C["documents"]].insert_one(dict(doc))
        doc.pop("storage_path")
        return doc

    @r.get("/{document_id}/file")
    async def download(document_id: str, user=Depends(get_user)):  # noqa: ARG001
        doc = await get_or_404(db, "documents", document_id, "Document")
        data, ctype = await asyncio.to_thread(get_object, doc["storage_path"])
        name = (doc.get("file_name") or "document").replace('"', "")
        return Response(content=data, media_type=doc.get("content_type") or ctype,
                        headers={"Content-Disposition": f'inline; filename="{name}"'})

    @r.delete("/{document_id}")
    async def delete_document(document_id: str, user=Depends(get_user)):  # noqa: ARG001
        if not (await db[C["documents"]].delete_one({"id": document_id})).deleted_count:
            raise HTTPException(status_code=404, detail="Document not found")
        return {"ok": True}

    return r
