import asyncio
import hashlib
import re
from typing import Optional

from pydantic import BaseModel
from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile
from fastapi.responses import Response

from documents import APP_NAME, get_object, put_object

from .access import can_phi, can_ssn_dob, desk_partner, has, require_cm, require_sa, resident_for, resident_scope
from .common import C, actor, hide_dob, is_masked, new_id, now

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


def _heic_to_jpeg(data: bytes) -> bytes:
    """iPhone ID photos (HEIC) don't open in most browsers: show them as JPEG."""
    import io  # noqa: PLC0415
    from PIL import Image, ImageOps  # noqa: PLC0415
    from pillow_heif import register_heif_opener  # noqa: PLC0415
    register_heif_opener()
    out = io.BytesIO()
    ImageOps.exif_transpose(Image.open(io.BytesIO(data))).convert("RGB").save(out, "JPEG", quality=88)
    return out.getvalue()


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

    async def _in_scope(rid: str, user: dict) -> None:
        """Staff, or a partner whose resident this is (the resident's ID photo also needs the date of birth & SSN checkbox)."""
        if not await db[C["residents"]].find_one({"id": rid, **resident_scope(user)}, {"_id": 1}):
            raise HTTPException(status_code=404, detail="Resident not found")

    async def _read_resident(rid: str, user: dict) -> dict:
        """Read-only: every staff member (not desk partners) can view a resident's documents, PHI included (owner decision, 2026-11)."""
        if desk_partner(user):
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
               **({"document_type": document_type} if document_type else {}),
               **({} if can_ssn_dob(user) else {"source": {"$ne": "resident_portal_id"}})}  # resident-uploaded IDs: only people with the date of birth & SSN checkbox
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
        waiting = await db.doc_requests.find({"person_type": "resident", "person_id": resident_id, "status": "pending"},
                                             {"_id": 0, "id": 1, "title": 1, "kind": 1, "sent_at": 1}).sort("sent_at", -1).to_list(200)
        return {"signed": rows, "waiting": waiting, "can_replace": has(user, "case_manager")}

    @r.get("/signed/{qid}/file")
    async def signed_file(qid: str, user=Depends(get_user)):
        if desk_partner(user):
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

    class ReplaceIn(BaseModel):
        reason: str
        details: dict = {}

    DETAIL_KEYS = ("first_name", "last_name", "preferred_name", "email", "dob")

    @r.get("/signed/{qid}/replace")
    async def replace_info(qid: str, user=Depends(get_user)):
        require_cm(user)
        q = await db.doc_requests.find_one({"id": qid, "person_type": "resident", "status": "signed"}, {"_id": 0, "person_id": 1, "title": 1})
        if not q:
            raise HTTPException(status_code=404, detail="Signed document not found")
        await _read_resident(q["person_id"], user)
        res = await db[C["residents"]].find_one({"id": q["person_id"]}, {"_id": 0, **{k: 1 for k in DETAIL_KEYS}})
        details = {k: (res or {}).get(k) or "" for k in DETAIL_KEYS}
        return {"title": q["title"], "details": details if can_ssn_dob(user) else hide_dob(details, ["dob"])}

    @r.post("/signed/{qid}/replace")
    async def replace_signed(qid: str, body: ReplaceIn, user=Depends(get_user)):
        """Permanently delete a wrong signed copy, optionally fix the resident's details, and send the same document to sign again."""
        require_cm(user)
        if len(body.reason.strip()) < 3:
            raise HTTPException(status_code=422, detail="Write the reason for replacing it")
        q = await db.doc_requests.find_one({"id": qid, "person_type": "resident", "status": "signed"}, {"_id": 0})
        if not q:
            raise HTTPException(status_code=404, detail="Signed document not found")
        rid = q["person_id"]
        await _read_resident(rid, user)
        lib = await db.doc_library.find_one({"id": q["library_id"]}, {"_id": 0})
        if not lib or lib.get("status") != "active":
            raise HTTPException(status_code=409, detail="This document is archived in the Document Center, so it can't be sent again")
        fix = {k: " ".join(str(v or "").split())[:200] for k, v in (body.details or {}).items() if k in DETAIL_KEYS and not is_masked(v)}
        for k in ("first_name", "last_name"):
            if k in fix and not fix[k]:
                raise HTTPException(status_code=422, detail=f"{k.replace('_', ' ').capitalize()} can't be empty")
        if fix.get("email") and not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", fix["email"]):
            raise HTTPException(status_code=422, detail="Enter a valid email")
        if fix.get("dob") and not re.fullmatch(r"\d{4}-\d{2}-\d{2}", fix["dob"]):
            raise HTTPException(status_code=422, detail="Date of birth must be YYYY-MM-DD")
        if fix:
            await db[C["residents"]].update_one({"id": rid}, {"$set": {**fix, "updated_at": now(), "updated_by": actor(user)}})
        if not (await db.doc_requests.delete_one({"id": qid, "status": "signed"})).deleted_count:
            raise HTTPException(status_code=409, detail="This document was already replaced")
        if q.get("signed_path"):  # storage has no delete: overwrite the file so the wrong copy is gone for good
            await asyncio.to_thread(put_object, q["signed_path"], b"", "application/pdf")
        res = await db[C["residents"]].find_one({"id": rid}, {"_id": 0, "first_name": 1, "last_name": 1, "email": 1})
        name, email = f"{res.get('first_name', '')} {res.get('last_name', '')}".strip(), res.get("email")
        await db.doc_requests.update_many({"person_type": "resident", "person_id": rid, "status": "pending"}, {"$set": {"person_name": name, "person_email": email}})
        row = {"id": new_id(), "library_id": lib["id"], "title": lib["title"], "kind": lib["kind"], "version": lib["version"], "min_version": lib.get("min_version", 1),
               "person_type": "resident", "person_id": rid, "person_name": name, "person_email": email,
               "status": "pending", "sent_at": now(), "sent_by": actor(user), "reminders": [], "replaces": qid}
        existing = await db.doc_requests.find_one({"library_id": lib["id"], "person_id": rid, "status": "pending"}, {"_id": 0, "id": 1})
        if existing:
            row["id"] = existing["id"]
        else:
            await db.doc_requests.insert_one(dict(row))
        await db.doc_replacements.insert_one({"id": new_id(), "deleted_request_id": qid, "new_request_id": row["id"], "resident_id": rid, "title": q["title"],
                                              "signed_at": q.get("signed_at"), "reason": body.reason.strip(), "details_fixed": sorted(fix), "by": actor(user), "at": now()})
        return {"ok": True, "new_request_id": row["id"], "title": lib["title"]}

    @r.get("/resident-id/{resident_id}")
    async def resident_id_photo(resident_id: str, user=Depends(get_user)):
        """The ID the resident uploaded in their portal, for the profile (opening the file itself is logged)."""
        await _in_scope(resident_id, user)
        d = await col.find_one({"resident_id": resident_id, "source": "resident_portal_id", "status": {"$ne": "archived"}},
                               {"_id": 0, "id": 1, "uploaded_at": 1, "content_type": 1, "file_name": 1}, sort=[("uploaded_at", -1)])
        if not can_ssn_dob(user):
            return {"has_id": bool(d), "can_view": False, "document": None}
        return {"has_id": bool(d), "can_view": True, "document": d}

    @r.get("/{document_id}/file")
    async def download(document_id: str, user=Depends(get_user)):
        doc = await col.find_one({"id": document_id}, {"_id": 0})
        if not doc:
            raise HTTPException(status_code=404, detail="Document not found")
        if doc.get("source") != "resident_portal_id":
            await _read_resident(doc["resident_id"], user)
        else:
            await _in_scope(doc["resident_id"], user)
            if not can_ssn_dob(user):
                raise HTTPException(status_code=403, detail="You need the 'Date of birth, SSN & ID photo' permission to open a resident's ID")
            from .residents import pii_log  # noqa: PLC0415
            res = await db[C["residents"]].find_one({"id": doc["resident_id"]}, {"_id": 0, "id": 1, "first_name": 1, "last_name": 1})
            await pii_log(db, user, res or {"id": doc["resident_id"]}, "resident_id_photo", "viewed_id_photo")
        data, ctype = await asyncio.to_thread(get_object, doc["storage_path"])
        if doc.get("source") == "resident_portal_id" and (doc.get("content_type") or ctype) in ("image/heic", "image/heif"):
            data = await asyncio.to_thread(_heic_to_jpeg, data)
            return Response(content=data, media_type="image/jpeg", headers={"Content-Disposition": 'inline; filename="photo-id.jpg"', "Cache-Control": "no-store"})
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
