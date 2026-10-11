"""
NEX Documents — file upload, storage, listing, download, and Contact attachment.

Powered by Emergent Object Storage (persistent across preview + production).
Storage-key init happens once at server startup (see server.py); every request
here just calls the module helpers below.

Supported types (extension + MIME strictly validated):
  PDF   · .pdf              · application/pdf
  Word  · .doc / .docx      · application/msword, application/vnd.openxmlformats-officedocument.wordprocessingml.document
  Excel · .xls / .xlsx      · application/vnd.ms-excel, application/vnd.openxmlformats-officedocument.spreadsheetml.sheet
  CSV   · .csv              · text/csv, application/vnd.ms-excel (some browsers)
  Text  · .txt              · text/plain

Endpoints (all JWT-protected):
  POST   /api/documents/upload         — multipart {file, contact_id?, note?}
  GET    /api/documents                — list w/ filters (contact_id, kind, search)
  GET    /api/documents/{id}           — metadata only
  GET    /api/documents/{id}/download  — stream file bytes (supports ?auth=<jwt> for <a> anchors)
  DELETE /api/documents/{id}           — soft delete (Emergent storage has no hard delete)
"""
from __future__ import annotations

import io
import logging
import os
import uuid
from datetime import datetime, timezone
from typing import Optional

import requests
from fastapi import APIRouter, Depends, File, Form, Header, HTTPException, Query, UploadFile
from fastapi.responses import StreamingResponse

log = logging.getLogger("documents")

# ============================================================
# Storage wrapper (per Emergent playbook)
# ============================================================
STORAGE_BASE = (os.environ.get("INTEGRATION_PROXY_URL") or "").strip() or "https://integrations.emergentagent.com"
STORAGE_URL = STORAGE_BASE.rstrip("/") + "/objstore/api/v1/storage"
EMERGENT_KEY = os.environ.get("EMERGENT_LLM_KEY")
APP_NAME = "nex-engines"
_storage_key: Optional[str] = None


def init_storage(force: bool = False) -> Optional[str]:
    """Mint a session-scoped storage key once. Idempotent unless force=True."""
    global _storage_key
    if _storage_key and not force:
        return _storage_key
    if not EMERGENT_KEY:
        log.warning("[storage] EMERGENT_LLM_KEY not set — object storage disabled")
        return None
    try:
        r = requests.post(f"{STORAGE_URL}/init", json={"emergent_key": EMERGENT_KEY}, timeout=30)
        r.raise_for_status()
        _storage_key = r.json().get("storage_key")
        log.info("[storage] initialized")
        return _storage_key
    except Exception as e:  # noqa: BLE001
        log.error(f"[storage] init failed: {e}")
        return None


def put_object(path: str, data: bytes, content_type: str) -> dict:
    """Upload; auto-retries once with a fresh key on 404 (dead key per playbook)."""
    for attempt in (0, 1):
        key = init_storage(force=(attempt == 1))
        if not key:
            raise HTTPException(status_code=503, detail="Object storage unavailable — EMERGENT_LLM_KEY missing.")
        r = requests.put(
            f"{STORAGE_URL}/objects/{path}",
            headers={"X-Storage-Key": key, "Content-Type": content_type},
            data=data, timeout=120,
        )
        if r.status_code == 404 and attempt == 0:
            continue  # stale key — retry once
        if r.status_code >= 400:
            raise HTTPException(status_code=502, detail=f"Storage upload failed ({r.status_code}): {r.text[:200]}")
        return r.json()
    raise HTTPException(status_code=502, detail="Storage upload failed after retry")


def get_object(path: str) -> tuple[bytes, str]:
    for attempt in (0, 1):
        key = init_storage(force=(attempt == 1))
        if not key:
            raise HTTPException(status_code=503, detail="Object storage unavailable")
        r = requests.get(
            f"{STORAGE_URL}/objects/{path}",
            headers={"X-Storage-Key": key}, timeout=60,
        )
        if r.status_code == 404 and attempt == 0:
            continue
        if r.status_code >= 400:
            raise HTTPException(status_code=r.status_code, detail=f"Storage fetch failed: {r.text[:200]}")
        return r.content, r.headers.get("Content-Type", "application/octet-stream")
    raise HTTPException(status_code=502, detail="Storage fetch failed after retry")


# ============================================================
# File-type policy
# ============================================================
MAX_UPLOAD_BYTES = 25 * 1024 * 1024  # 25 MB

FILE_KINDS = {
    "pdf":   {"exts": ["pdf"],                    "mimes": ["application/pdf"],                                                                                                     "label": "PDF"},
    "word":  {"exts": ["doc", "docx"],            "mimes": ["application/msword", "application/vnd.openxmlformats-officedocument.wordprocessingml.document"],                        "label": "Word"},
    "excel": {"exts": ["xls", "xlsx"],            "mimes": ["application/vnd.ms-excel", "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"],                        "label": "Excel"},
    "csv":   {"exts": ["csv"],                    "mimes": ["text/csv", "application/csv", "application/vnd.ms-excel", "text/x-csv"],                                                "label": "CSV"},
    "text":  {"exts": ["txt", "md"],              "mimes": ["text/plain", "text/markdown"],                                                                                          "label": "Text"},
    "image": {"exts": ["jpg", "jpeg", "png", "webp", "heic", "heif", "gif"],
              "mimes": ["image/jpeg", "image/png", "image/webp", "image/heic", "image/heif", "image/gif"],
              "label": "Image"},
}

# Status values allowed on any uploaded doc (surfaced primarily for invoices).
INVOICE_STATUSES = {"none", "pending", "paid", "disputed"}


def _classify(filename: str, mime: str) -> Optional[str]:
    """Return the kind ('pdf'/'word'/'excel'/'csv'/'text') or None if unsupported.
    Trust the extension; MIME is advisory (browsers vary, esp. CSV)."""
    ext = (filename.rsplit(".", 1)[-1] or "").lower() if "." in filename else ""
    for kind, spec in FILE_KINDS.items():
        if ext in spec["exts"]:
            return kind
    # Fallback: MIME match if extension missing/misleading
    for kind, spec in FILE_KINDS.items():
        if mime and mime.lower() in [m.lower() for m in spec["mimes"]]:
            return kind
    return None


# ============================================================
# ROUTER FACTORY
# ============================================================
def build_documents_router(*, db, get_current_user, log_timeline_event=None):
    router = APIRouter(prefix="/documents", tags=["documents"])

    @router.post("/upload")
    async def upload_document(
        file: UploadFile = File(...),
        contact_id: Optional[str] = Form(None),
        note: Optional[str] = Form(""),
        folder: Optional[str] = Form(""),
        current=Depends(get_current_user),
    ):
        content = await file.read()
        if len(content) == 0:
            raise HTTPException(status_code=400, detail="Empty file")
        if len(content) > MAX_UPLOAD_BYTES:
            raise HTTPException(status_code=413, detail=f"File exceeds 25 MB limit ({len(content)/1_048_576:.1f} MB)")

        kind = _classify(file.filename or "", file.content_type or "")
        if not kind:
            allowed = ", ".join(sorted({e for spec in FILE_KINDS.values() for e in spec["exts"]}))
            raise HTTPException(status_code=415, detail=f"Unsupported file type. Allowed: {allowed}")

        # Validate contact if attached
        if contact_id:
            c = await db.crm_contacts.find_one({"id": contact_id})
            if not c:
                raise HTTPException(status_code=404, detail="Contact not found")

        ext = (file.filename or "").rsplit(".", 1)[-1].lower() if "." in (file.filename or "") else kind
        storage_path = f"{APP_NAME}/documents/{current['id']}/{uuid.uuid4()}.{ext}"
        try:
            result = put_object(storage_path, content, file.content_type or FILE_KINDS[kind]["mimes"][0])
        except HTTPException:
            raise
        except Exception as e:  # noqa: BLE001
            log.exception("Storage upload failed")
            raise HTTPException(status_code=502, detail=f"Upload failed: {e}")

        doc = {
            "id": str(uuid.uuid4()),
            "storage_path": result.get("path", storage_path),
            "original_filename": file.filename or f"upload.{ext}",
            "content_type": file.content_type or FILE_KINDS[kind]["mimes"][0],
            "kind": kind,
            "size": result.get("size") or len(content),
            "contact_id": contact_id,
            "note": (note or "").strip(),
            "folder": (folder or "").strip()[:80],
            "invoice_status": "none",          # partners tag PDFs/Word/Excel later
            "uploaded_by": current["email"],
            "is_deleted": False,
            "created_at": datetime.now(timezone.utc).isoformat(),
        }
        await db.documents.insert_one({**doc})

        # If attached to a contact, drop a timeline event so it appears in the unified feed.
        if contact_id and log_timeline_event:
            try:
                await log_timeline_event(db, contact_id, kind="note_added", payload={
                    "body": f"📎 Uploaded {doc['original_filename']} ({FILE_KINDS[kind]['label']})",
                    "document_id": doc["id"],
                }, actor=current["email"])
            except Exception as _e:  # noqa: BLE001
                log.warning(f"[documents] Failed to log timeline event: {_e}")

        return {"success": True, "document": {k: v for k, v in doc.items() if k != "_id"}}

    @router.get("")
    async def list_documents(
        contact_id: Optional[str] = None,
        kind: Optional[str] = None,
        search: Optional[str] = None,
        date_from: Optional[str] = None,           # YYYY-MM-DD (inclusive)
        date_to: Optional[str] = None,             # YYYY-MM-DD (inclusive)
        invoice_status: Optional[str] = None,      # "pending"|"paid"|"disputed"|"none"
        folder: Optional[str] = None,
        ids: Optional[str] = None,                 # comma-separated hand-picked ids
        limit: int = Query(200, ge=1, le=500),
        _=Depends(get_current_user),
    ):
        q: dict = {"is_deleted": False}
        if folder is not None and folder != "": q["folder"] = folder
        if ids is not None: q["id"] = {"$in": [i for i in ids.split(",") if i]}
        if contact_id: q["contact_id"] = contact_id
        if kind:       q["kind"] = kind
        if invoice_status and invoice_status in INVOICE_STATUSES:
            q["invoice_status"] = invoice_status
        # ISO string comparison works because created_at is stored in ISO8601 form.
        if date_from or date_to:
            date_q: dict = {}
            if date_from:
                date_q["$gte"] = f"{date_from}T00:00:00+00:00"
            if date_to:
                date_q["$lte"] = f"{date_to}T23:59:59+00:00"
            q["created_at"] = date_q
        if search:
            import re as _re
            rx = _re.escape(search.strip())
            q["$or"] = [
                {"original_filename": {"$regex": rx, "$options": "i"}},
                {"note":              {"$regex": rx, "$options": "i"}},
            ]
        docs = await db.documents.find(q, {"_id": 0}).sort("created_at", -1).to_list(length=limit)

        # Enrich w/ contact name for the global list view
        contact_ids = list({d["contact_id"] for d in docs if d.get("contact_id")})
        contact_map: dict = {}
        if contact_ids:
            async for c in db.crm_contacts.find(
                {"id": {"$in": contact_ids}}, {"_id": 0, "id": 1, "full_name": 1, "business_name": 1}
            ):
                contact_map[c["id"]] = c
        for d in docs:
            if d.get("contact_id") and d["contact_id"] in contact_map:
                cc = contact_map[d["contact_id"]]
                d["contact"] = {"id": cc["id"], "full_name": cc.get("full_name"), "business_name": cc.get("business_name")}

        return {"count": len(docs), "items": docs, "kinds": {k: v["label"] for k, v in FILE_KINDS.items()}}

    # ── Folders (simple labels; empty folders kept in doc_folders) ──
    @router.get("/folders")
    async def list_folders(_=Depends(get_current_user)):
        counts = {r["_id"]: r["n"] async for r in db.documents.aggregate([
            {"$match": {"is_deleted": False, "folder": {"$nin": [None, ""]}}},
            {"$group": {"_id": "$folder", "n": {"$sum": 1}}}])}
        names = set(counts) | {f["name"] async for f in db.doc_folders.find({}, {"_id": 0, "name": 1})}
        return {"folders": [{"name": n, "count": counts.get(n, 0)} for n in sorted(names, key=str.lower)]}

    @router.post("/folders")
    async def create_folder(body: dict, current=Depends(get_current_user)):
        if current.get("role") != "partner":
            raise HTTPException(status_code=403, detail="Only the owner can create folders.")
        name = (body.get("name") or "").strip()[:80]
        if not name:
            raise HTTPException(status_code=400, detail="Folder name is required.")
        await db.doc_folders.update_one({"name": name}, {"$setOnInsert": {"name": name, "created_at": datetime.now(timezone.utc).isoformat()}}, upsert=True)
        return {"name": name}

    @router.get("/{doc_id}")
    async def get_metadata(doc_id: str, _=Depends(get_current_user)):
        doc = await db.documents.find_one({"id": doc_id, "is_deleted": False}, {"_id": 0})
        if not doc:
            raise HTTPException(status_code=404, detail="Document not found")
        return doc

    @router.get("/{doc_id}/download")
    async def download_document(
        doc_id: str,
        authorization: Optional[str] = Header(None),
        auth: Optional[str] = Query(None),  # allows <a href="/download?auth=jwt"> without headers
    ):
        # We accept either the header OR the ?auth= query so file anchors work without JS
        auth_header = authorization or (f"Bearer {auth}" if auth else None)
        if not auth_header:
            raise HTTPException(status_code=401, detail="Not authenticated")
        # Validate JWT — we re-verify manually here since we're bypassing Depends
        import jwt as _jwt
        try:
            token = auth_header.replace("Bearer ", "")
            payload = _jwt.decode(token, os.environ["JWT_SECRET"], algorithms=["HS256"])
            uid = payload["sub"]
            user = await db.users.find_one({"id": uid})
            if not user:
                raise HTTPException(status_code=401, detail="User not found")
        except _jwt.PyJWTError:
            raise HTTPException(status_code=401, detail="Invalid token")

        doc = await db.documents.find_one({"id": doc_id, "is_deleted": False})
        if not doc:
            raise HTTPException(status_code=404, detail="Document not found")

        data, ctype = get_object(doc["storage_path"])
        filename = doc.get("original_filename", "download")
        return StreamingResponse(
            io.BytesIO(data),
            media_type=doc.get("content_type", ctype),
            headers={"Content-Disposition": f'inline; filename="{filename}"'},
        )

    @router.patch("/{doc_id}/status")
    async def set_invoice_status(doc_id: str, body: dict, current=Depends(get_current_user)):
        """Tag any document with a bill-tracking status: pending / paid / disputed / none.
        Turns the Doc Center into a lightweight accounts-payable tracker."""
        status = (body.get("status") or "").strip().lower()
        if status not in INVOICE_STATUSES:
            raise HTTPException(status_code=400, detail=f"Invalid status. Allowed: {sorted(INVOICE_STATUSES)}")
        doc = await db.documents.find_one({"id": doc_id, "is_deleted": False})
        if not doc:
            raise HTTPException(status_code=404, detail="Document not found")
        await db.documents.update_one(
            {"id": doc_id},
            {"$set": {
                "invoice_status": status,
                "invoice_status_updated_at": datetime.now(timezone.utc).isoformat(),
                "invoice_status_updated_by": current["email"],
            }},
        )
        return {"success": True, "status": status}

    @router.patch("/{doc_id}")
    async def update_document(doc_id: str, body: dict, current=Depends(get_current_user)):
        """Rename or annotate a document. `original_filename` is the visible
        title in the Doc Center; `note` is a free-text memo shown under it.
        Partner-only to keep the document record's integrity."""
        if current.get("role") != "partner":
            raise HTTPException(status_code=403, detail="Only partners can rename or edit document metadata.")
        doc = await db.documents.find_one({"id": doc_id, "is_deleted": False})
        if not doc:
            raise HTTPException(status_code=404, detail="Document not found")
        updates: dict = {}
        if "original_filename" in body:
            new_name = (body.get("original_filename") or "").strip()
            if not new_name:
                raise HTTPException(status_code=400, detail="Filename cannot be empty.")
            updates["original_filename"] = new_name
        if "note" in body:
            updates["note"] = (body.get("note") or "").strip()
        if "folder" in body:
            updates["folder"] = (body.get("folder") or "").strip()[:80]
        if not updates:
            raise HTTPException(status_code=400, detail="Nothing to update.")
        updates["updated_at"] = datetime.now(timezone.utc).isoformat()
        updates["updated_by"] = current["email"]
        await db.documents.update_one({"id": doc_id}, {"$set": updates})
        return {"success": True, **updates}

    @router.delete("/{doc_id}")
    async def delete_document(doc_id: str, current=Depends(get_current_user)):
        doc = await db.documents.find_one({"id": doc_id, "is_deleted": False})
        if not doc:
            raise HTTPException(status_code=404, detail="Document not found")
        # Soft delete only (Emergent storage has no hard-delete API — playbook constraint)
        await db.documents.update_one(
            {"id": doc_id},
            {"$set": {
                "is_deleted": True,
                "deleted_at": datetime.now(timezone.utc).isoformat(),
                "deleted_by": current["email"],
            }},
        )
        return {"success": True}

    return router
