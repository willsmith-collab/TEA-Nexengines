"""PACT Life Pass app — residents upload their State ID / driver's licence from their phone. One photo per resident; a new upload replaces the old.
Staff see it in the resident's Documents (only with the view_resident_phi switch)."""
import asyncio
from typing import Optional

from fastapi import APIRouter, File, Form, HTTPException, UploadFile
from fastapi.responses import Response

from documents import get_object, put_object

from .common import C, new_id, now
from .documents import store_file
from .lp_common import resident_actor
from .portal import resident_for_token

MAX_BYTES = 10 * 1024 * 1024
OK_TYPES = {"image/jpeg", "image/png", "image/heic", "image/heif", "image/webp", "application/pdf"}
SOURCE = "resident_portal_id"
HIDE = {"_id": 0, "storage_path": 0}


def build(db, get_user) -> APIRouter:
    r = APIRouter(prefix="/lp", tags=["life-pass-id"])
    col = db[C["documents"]]

    def mine(rid: str) -> dict:
        return {"resident_id": rid, "source": SOURCE, "status": "active"}

    @r.get("/portal/resident/compliance")
    async def my_compliance(token: Optional[str] = None):
        from finance_engine.c2c_warn import portal_notices  # noqa: PLC0415
        res = await resident_for_token(db, token or "")
        return await portal_notices(db, res["id"])

    @r.post("/portal/resident/compliance/{wid}/ack")
    async def ack_compliance(wid: str, kind: str = "warning", token: Optional[str] = None):
        from finance_engine.c2c_warn import acknowledge  # noqa: PLC0415
        res = await resident_for_token(db, token or "")
        return await acknowledge(db, res["id"], wid, "ncn" if kind == "ncn" else "warning")

    @r.get("/portal/resident/id-document")
    async def my_id(token: Optional[str] = None):
        res = await resident_for_token(db, token or "")
        return {"document": await col.find_one(mine(res["id"]), HIDE)}

    @r.post("/portal/resident/id-document", status_code=201)
    async def upload_id(token: str = Form(...), file: UploadFile = File(...)):
        res = await resident_for_token(db, token)
        data = await file.read()
        ctype = (file.content_type or "").lower()
        if not data:
            raise HTTPException(status_code=422, detail="That photo is empty · please try again")
        if len(data) > MAX_BYTES:
            raise HTTPException(status_code=413, detail="That photo is larger than 10 MB · try again with a smaller photo")
        if ctype not in OK_TYPES:
            raise HTTPException(status_code=422, detail="Please upload a photo (JPG, PNG or HEIC) or a PDF")
        path = await store_file(res["id"], file.filename or "state-id.jpg", data, ctype)
        async for old in col.find(mine(res["id"]), {"_id": 0, "storage_path": 1}):  # owner rule: a new copy replaces and deletes the old one (file emptied too)
            if old.get("storage_path"):
                await asyncio.to_thread(put_object, old["storage_path"], b"", "application/octet-stream")
        await col.delete_many(mine(res["id"]))
        who, doc_id = resident_actor(res), new_id()
        doc = {"id": doc_id, "resident_id": res["id"], "document_type": "id_government", "label": "State ID / driver's licence",
               "file_url": f"/api/re/documents/{doc_id}/file", "file_name": file.filename or "state-id", "content_type": ctype, "size_bytes": len(data),
               "storage_path": path, "is_phi": True, "source": SOURCE, "notes": "Uploaded by the resident from their portal", "status": "active",
               "uploaded_by": who, "uploaded_at": now(), "created_at": now(),
               "history": [{"at": now(), "actor": who, "from_status": None, "to_status": "active", "note": "uploaded from the resident portal"}]}
        await col.insert_one(dict(doc))
        doc.pop("storage_path")
        return {"document": doc}

    @r.get("/portal/resident/id-document/file")
    async def my_id_file(token: Optional[str] = None):
        res = await resident_for_token(db, token or "")
        doc = await col.find_one(mine(res["id"]), {"_id": 0})
        if not doc:
            raise HTTPException(status_code=404, detail="No ID uploaded yet")
        data, ctype = await asyncio.to_thread(get_object, doc["storage_path"])
        return Response(content=data, media_type=doc.get("content_type") or ctype, headers={"Content-Disposition": f'inline; filename="{doc["file_name"]}"'})

    return r
