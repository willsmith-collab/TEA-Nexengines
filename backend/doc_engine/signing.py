"""Signature / acknowledgment core shared by public links, the partner + resident portals and staff My Documents."""
import asyncio
import base64
import html
import logging
from datetime import datetime, timezone

from fastapi import HTTPException, Request

from documents import APP_NAME

from .common import C, brand_email, get_or_404, history_entry, new_id, now, transition
from .documents import store_pdf, stream_pdf
from .pdf import render_signed

OPEN = ("pending", "viewed")
log = logging.getLogger(__name__)
MAILER = {"send": None}


def configure(send_email) -> None:
    MAILER["send"] = send_email


async def email_signed_copy(db, a: dict, title: str, sig: dict, data: bytes) -> None:
    """Background: email the signer their signed PDF as an attachment and note the result on the assignment."""
    if not (a.get("recipient_email") and MAILER["send"]):
        return
    body = brand_email(f"<p>Hello {html.escape(a['recipient_name'])},</p><p>Thank you for signing <b>{html.escape(title)}</b>. "
            f"Your signed copy is attached for your records.</p><p>Signed as {html.escape(sig['typed_name'])} on "
            f"{sig['signed_at'][:19].replace('T', ' ')} UTC.</p>", a.get("link_origin") or "")
    safe = "".join(ch for ch in title if ch.isalnum() or ch in " -_")[:60] or "document"
    try:
        sent = await MAILER["send"](a["recipient_email"], f"Your signed copy: {title}", body,
                                    [{"filename": f"{safe} (signed).pdf", "content": base64.b64encode(data).decode()}])
    except Exception as e:  # noqa: BLE001
        log.warning("signed copy email failed: %s", e)
        sent = None
    await db[C["assignments"]].update_one({"id": a["id"]}, {"$set": {
        "signed_copy_emailed_at": now() if sent else None, "signed_copy_email_status": "sent" if sent else "failed"}})


def signer(a: dict) -> dict:
    return {"id": a.get("recipient_id"), "name": a["recipient_name"], "email": a.get("recipient_email")}


async def expire_if_stale(db, a: dict) -> dict:
    if a["status"] in OPEN and a.get("token_expires_at") and a["token_expires_at"] < now():
        a = await transition(db, "assignments", a, "expired", None, "Token expired after 72 hours")
    return a


async def expire_stale(db) -> None:
    async for a in db[C["assignments"]].find({"status": {"$in": list(OPEN)}, "token_expires_at": {"$lt": now()}},
                                             {"_id": 0}):
        await expire_if_stale(db, a)


async def by_token(db, token: str) -> dict:
    a = await db[C["assignments"]].find_one({"token": token}, {"_id": 0}) if token else None
    if not a:
        raise HTTPException(status_code=404, detail="This link is invalid.")
    a = await expire_if_stale(db, a)
    if a["status"] not in OPEN:
        msg = {"expired": "This link has expired. Ask The Exchange Alliance for a new one.",
               "voided": "This document was withdrawn."}.get(a["status"], "This document has already been completed.")
        raise HTTPException(status_code=410, detail=msg)
    return a


async def view(db, a: dict) -> dict:
    """Mark viewed on first open and return the recipient-safe payload."""
    a = await expire_if_stale(db, a)
    if a["status"] == "pending":
        a = await transition(db, "assignments", a, "viewed", signer(a), "Opened by recipient")
    doc = await get_or_404(db, "documents", a["document_id"], "Document")
    sig = await db[C["signatures"]].find_one({"assignment_id": a["id"]}, {"_id": 0})
    return {"assignment": {k: a.get(k) for k in ("id", "document_id", "recipient_name", "recipient_type",
                                                  "assignment_type", "status", "token_expires_at", "sent_at")},
            "document": {"id": doc["id"], "title": doc["title"], "document_type": doc["document_type"],
                         "final_content": doc["final_content"], "status": doc["status"]},
            "signature": sig and {"typed_name": sig["typed_name"], "signed_at": sig["signed_at"]}}


async def pdf(db, a: dict):
    doc = await get_or_404(db, "documents", a["document_id"], "Document")
    sig = await db[C["signatures"]].find_one({"assignment_id": a["id"]}, {"_id": 0})
    return await stream_pdf((sig or {}).get("pdf_signed_url") or doc.get("pdf_url"), doc["title"])


def _require_open(a: dict) -> None:
    if a["status"] not in OPEN:
        raise HTTPException(status_code=400, detail=f"This assignment is {a['status']}")


async def _maybe_mark_doc_signed(db, doc: dict) -> None:
    left = await db[C["assignments"]].count_documents({"document_id": doc["id"], "assignment_type": "signature_required",
                                                       "status": {"$nin": ["signed", "voided"]}})
    if not left and doc["status"] == "assigned":
        await transition(db, "documents", doc, "signed", None, "All required signatures collected")


async def sign(db, a: dict, typed_name: str, adopted: bool, request: Request) -> dict:
    a = await expire_if_stale(db, a)
    _require_open(a)
    if a["assignment_type"] != "signature_required":
        raise HTTPException(status_code=400, detail="This document only needs an acknowledgment")
    typed = " ".join((typed_name or "").split())
    if len(typed) < 2:
        raise HTTPException(status_code=400, detail="Type your full name to sign")
    if not adopted:
        raise HTTPException(status_code=400, detail="You must adopt the typed name as your legal signature")
    doc = await get_or_404(db, "documents", a["document_id"], "Document")
    signed_at = datetime.now(timezone.utc).isoformat()
    ip = (request.headers.get("x-forwarded-for") or "").split(",")[0].strip() or (request.client.host if request.client else None)
    sig = {"id": new_id(), "assignment_id": a["id"], "document_id": doc["id"], "recipient_name": a["recipient_name"],
           "recipient_type": a["recipient_type"], "document_title": doc["title"], "typed_name": typed,
           "signature_font": "script", "signed_at": signed_at, "ip_address": ip,
           "user_agent": request.headers.get("user-agent"), "adopted": True, "pdf_signed_url": None, "created_at": now(),
           "history": [history_entry(signer(a), None, "adopted", "Signature adopted and signed PDF generated")]}
    from resident_engine.portal import acting_staff  # noqa: PLC0415
    staff = acting_staff()
    if staff:
        sig["signed_on_behalf_by"] = staff
        sig["history"].append(history_entry(staff, None, "staff_assisted", f"Entered by staff member {staff.get('name')} inside the resident's portal"))
    data = render_signed(doc["title"], doc["final_content"], doc.get("org_header", True), sig)
    sig["pdf_signed_url"] = await store_pdf(f"{APP_NAME}/doc/signed/{doc['id']}/{sig['id']}.pdf", data)
    await db[C["signatures"]].insert_one(dict(sig))
    await transition(db, "assignments", a, "signed", staff or signer(a), f"Signed as '{typed}'" + (f" — entered by staff member {staff.get('name')}" if staff else ""),
                     {"signed_at": signed_at, "token_used_at": now()})
    await _maybe_mark_doc_signed(db, doc)
    asyncio.create_task(email_signed_copy(db, a, doc["title"], sig, data))
    return sig


async def acknowledge(db, a: dict) -> dict:
    a = await expire_if_stale(db, a)
    _require_open(a)
    if a["assignment_type"] == "signature_required":
        raise HTTPException(status_code=400, detail="This document requires a signature")
    return await transition(db, "assignments", a, "acknowledged", signer(a), "Acknowledged by recipient",
                            {"acknowledged_at": now(), "token_used_at": now()})
