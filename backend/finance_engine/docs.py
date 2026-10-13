"""Supporting-document upload/download for fin_* records. Bytes go to object storage; Mongo keeps the URL only."""
import asyncio

from fastapi import HTTPException, UploadFile
from fastapi.responses import Response

from documents import APP_NAME, get_object, put_object

from .common import C, new_id, now

MAX_BYTES = 25 * 1024 * 1024


async def attach(db, coll: str, doc_id: str, url_prefix: str, file: UploadFile, label: str,
                 url_field: str = "document_url", collection=None) -> dict:
    name_ = collection or C[coll]
    doc = await db[name_].find_one({"id": doc_id}, {"_id": 0})
    if not doc:
        raise HTTPException(status_code=404, detail=f"{label} not found")
    if doc.get("status") == "voided":
        raise HTTPException(status_code=409, detail=f"{label} is voided")
    data = await file.read()
    if not data:
        raise HTTPException(status_code=422, detail="File is empty")
    if len(data) > MAX_BYTES:
        raise HTTPException(status_code=413, detail="File is larger than 25 MB")
    name = file.filename or "document"
    ext = name.rsplit(".", 1)[-1].lower() if "." in name else "bin"
    path = f"{APP_NAME}/{name_.split('_', 1)[0]}/{coll}/{doc_id}/{new_id()}.{ext}"
    ctype = file.content_type or "application/octet-stream"
    await asyncio.to_thread(put_object, path, data, ctype)
    await db[name_].update_one({"id": doc_id}, {"$set": {
        url_field: f"/api{url_prefix}/{doc_id}/document", "document_name": name,
        "document_content_type": ctype, "document_path": path}})
    return {url_field: f"/api{url_prefix}/{doc_id}/document", "document_name": name, "updated_at": now()}


async def download(db, coll: str, doc_id: str, label: str, collection=None) -> Response:
    doc = await db[collection or C[coll]].find_one({"id": doc_id}, {"_id": 0})
    if not doc or not doc.get("document_path"):
        raise HTTPException(status_code=404, detail="No document attached")
    data, ctype = await asyncio.to_thread(get_object, doc["document_path"])
    name = (doc.get("document_name") or "document").replace('"', "")
    return Response(content=data, media_type=doc.get("document_content_type") or ctype,
                    headers={"Content-Disposition": f'inline; filename="{name}"'})
