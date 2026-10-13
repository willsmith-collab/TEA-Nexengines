"""Assignments (doc_assignments): send finalized docs to residents, partners, staff or the public via 72h tokens."""
import html
import secrets
from datetime import datetime, timedelta, timezone
from typing import Literal, Optional

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field

from . import signing
from .common import C, TOKEN_HOURS, actor, brand_email, get_or_404, history_entry, new_id, now, require_pmc, require_reason, \
    require_sa, transition
from .documents import ReasonIn

ASSIGNABLE = ("finalized", "assigned", "signed")


class AssignIn(BaseModel):
    document_id: str
    recipient_type: Literal["resident", "partner", "staff", "public"]
    recipient_id: Optional[str] = None
    recipient_name: Optional[str] = Field(default=None, max_length=160)
    recipient_email: Optional[str] = Field(default=None, max_length=200)
    recipient_phone: Optional[str] = Field(default=None, max_length=40)
    assignment_type: Literal["signature_required", "acknowledgment_only", "for_record"] = "signature_required"


class SignIn(BaseModel):
    typed_name: str = Field(default="", max_length=160)
    adopted: bool = False


def _token() -> tuple:
    return f"ds_{secrets.token_urlsafe(32)}", (datetime.now(timezone.utc) + timedelta(hours=TOKEN_HOURS)).isoformat()


def _origin(request: Request) -> str:
    origin = request.headers.get("Origin") or request.headers.get("Referer") or str(request.base_url)
    return origin.split("/admin")[0].rstrip("/")


def _email_html(a: dict, title: str, link: str) -> str:
    verb = "sign" if a["assignment_type"] == "signature_required" else "review and acknowledge"
    return brand_email(f"<p>Hello {html.escape(a['recipient_name'])},</p><p>The Exchange Alliance has shared "
            f"<b>{html.escape(title)}</b> for you to {verb}.</p><p><a href=\"{link}\">Open the document</a></p>"
            f"<p>This one-time link expires in {TOKEN_HOURS} hours.</p>", link.split("/doc/sign")[0])


async def _recipient(db, body: AssignIn) -> dict:
    t, rid = body.recipient_type, body.recipient_id
    if t == "public":
        if not (body.recipient_name or "").strip() or "@" not in (body.recipient_email or ""):
            raise HTTPException(status_code=400, detail="Public recipients need a name and a valid email")
        return {"recipient_id": None, "recipient_name": body.recipient_name.strip(),
                "recipient_email": body.recipient_email.strip().lower(), "recipient_phone": body.recipient_phone}
    if not rid:
        raise HTTPException(status_code=400, detail=f"Pick a {t}")
    if t == "resident":
        r = await db.re_residents.find_one({"id": rid}, {"_id": 0})
        name = r and f"{r.get('preferred_name') or r.get('first_name', '')} {r.get('last_name', '')}".strip()
    elif t == "partner":
        r = await db.par_partners.find_one({"id": rid}, {"_id": 0})
        name = r and f"{r.get('first_name', '')} {r.get('last_name', '')}".strip()
    else:
        r = await db.users.find_one({"id": rid}, {"_id": 0, "password_hash": 0})
        name = r and (r.get("name") or r.get("email"))
    if not r:
        raise HTTPException(status_code=404, detail=f"{t.title()} not found")
    return {"recipient_id": rid, "recipient_name": name, "recipient_email": body.recipient_email or r.get("email"),
            "recipient_phone": body.recipient_phone or r.get("phone") or r.get("mobile_phone_number")}


def build(db, get_user, send_email) -> APIRouter:
    r = APIRouter(prefix="/doc", tags=["doc-assignments"])

    async def _send(a: dict, title: str, origin: str) -> dict:
        link = f"{origin}/doc/sign?token={a['token']}"
        sent = await send_email(a["recipient_email"], f"Document to {'sign' if a['assignment_type'] == 'signature_required' else 'review'}: {title}",
                                _email_html(a, title, link)) if a.get("recipient_email") else None
        return {"link": link, "email_sent": bool(sent)}

    @r.get("/recipients")
    async def recipients(type: Literal["resident", "partner", "staff"], _=Depends(get_user)):
        if type == "resident":
            rows = await db.re_residents.find({"status": {"$in": ["active", "on_leave"]}}, {"_id": 0, "id": 1, "first_name": 1, "last_name": 1, "preferred_name": 1}).to_list(2000)
            return {"items": [{"id": x["id"], "name": f"{x.get('preferred_name') or x.get('first_name', '')} {x.get('last_name', '')}".strip()} for x in rows]}
        if type == "partner":
            rows = await db.par_partners.find({"status": "active"}, {"_id": 0, "id": 1, "first_name": 1, "last_name": 1, "email": 1}).to_list(2000)
            return {"items": [{"id": x["id"], "name": f"{x['first_name']} {x['last_name']}", "email": x.get("email")} for x in rows]}
        rows = await db.users.find({}, {"_id": 0, "id": 1, "name": 1, "email": 1}).to_list(2000)
        return {"items": [{"id": x["id"], "name": x.get("name") or x["email"], "email": x["email"]} for x in rows]}

    @r.get("/assignments")
    async def list_assignments(status: Optional[str] = None, document_id: Optional[str] = None, _=Depends(get_user)):
        await signing.expire_stale(db)
        q = {**({"status": {"$in": status.split(",")}} if status else {}), **({"document_id": document_id} if document_id else {})}
        rows = await db[C["assignments"]].find(q, {"_id": 0}).sort("created_at", -1).to_list(2000)
        titles = {d["id"]: d["title"] async for d in db[C["documents"]].find(
            {"id": {"$in": list({x["document_id"] for x in rows})}}, {"_id": 0, "id": 1, "title": 1})}
        return {"assignments": [{**x, "document_title": titles.get(x["document_id"])} for x in rows]}

    @r.post("/assignments", status_code=201)
    async def create(body: AssignIn, request: Request, user=Depends(get_user)):
        require_pmc(user, "assign documents")
        doc = await get_or_404(db, "documents", body.document_id, "Document")
        if doc["status"] not in ASSIGNABLE:
            raise HTTPException(status_code=400, detail="Only finalized documents can be assigned")
        token, exp = _token()
        a = {"id": new_id(), "document_id": doc["id"], "recipient_type": body.recipient_type, **await _recipient(db, body),
             "assignment_type": body.assignment_type, "token": token, "token_expires_at": exp, "sent_at": now(),
             "link_origin": _origin(request), "reminder_sent_at": None,
             "status": "pending", "void_reason": None, "created_by": actor(user), "created_at": now(), "updated_at": now(),
             "history": [history_entry(user, None, "pending", f"Assigned to {body.recipient_type}")]}
        await db[C["assignments"]].insert_one(dict(a))
        if doc["status"] in ("finalized", "signed"):
            await transition(db, "documents", doc, "assigned", user, f"Assigned to {a['recipient_name']}")
        return {**a, **await _send(a, doc["title"], _origin(request))}

    @r.post("/assignments/{aid}/void")
    async def void(aid: str, body: ReasonIn, user=Depends(get_user)):
        require_sa(user, "void assignments")
        reason = require_reason(body.reason)
        a = await get_or_404(db, "assignments", aid, "Assignment")
        if a["status"] in ("signed", "acknowledged", "voided"):
            raise HTTPException(status_code=400, detail=f"A {a['status']} assignment cannot be voided")
        return await transition(db, "assignments", a, "voided", user, reason, {"void_reason": reason, "token": None})

    @r.post("/assignments/{aid}/refresh")
    async def refresh(aid: str, request: Request, user=Depends(get_user)):
        require_sa(user, "refresh links")
        a = await signing.expire_if_stale(db, await get_or_404(db, "assignments", aid, "Assignment"))
        if a["status"] != "expired":
            raise HTTPException(status_code=400, detail="Only expired links can be refreshed")
        token, exp = _token()
        a = await transition(db, "assignments", a, "pending", user, "Link refreshed (new 72-hour window)",
                             {"token": token, "token_expires_at": exp, "sent_at": now(), "link_origin": _origin(request),
                              "reminder_sent_at": None})
        doc = await get_or_404(db, "documents", a["document_id"], "Document")
        return {**a, **await _send(a, doc["title"], _origin(request))}

    @r.get("/assignments/{aid}/link")
    async def link(aid: str, request: Request, user=Depends(get_user)):
        require_sa(user, "copy signing links")
        a = await signing.expire_if_stale(db, await get_or_404(db, "assignments", aid, "Assignment"))
        if a["status"] not in signing.OPEN:
            raise HTTPException(status_code=400, detail=f"No active link ({a['status']})")
        return {"link": f"{_origin(request)}/doc/sign?token={a['token']}", "expires_at": a["token_expires_at"]}

    # ── Staff "My Documents" ──────────────────────────────
    async def _mine(aid: str, user: dict) -> dict:
        a = await db[C["assignments"]].find_one({"id": aid, "recipient_type": "staff", "recipient_id": user["id"]}, {"_id": 0})
        if not a:
            raise HTTPException(status_code=404, detail="Assignment not found")
        return a

    @r.get("/my/assignments")
    async def mine(user=Depends(get_user)):
        await signing.expire_stale(db)
        rows = await db[C["assignments"]].find({"recipient_type": "staff", "recipient_id": user["id"],
                                                "status": {"$ne": "voided"}}, {"_id": 0, "token": 0}).sort("created_at", -1).to_list(500)
        titles = {d["id"]: d["title"] async for d in db[C["documents"]].find(
            {"id": {"$in": [x["document_id"] for x in rows]}}, {"_id": 0, "id": 1, "title": 1})}
        return {"assignments": [{**x, "document_title": titles.get(x["document_id"])} for x in rows]}

    @r.get("/my/assignments/{aid}")
    async def my_view(aid: str, user=Depends(get_user)):
        return await signing.view(db, await _mine(aid, user))

    @r.get("/my/assignments/{aid}/pdf")
    async def my_pdf(aid: str, user=Depends(get_user)):
        return await signing.pdf(db, await _mine(aid, user))

    @r.post("/my/assignments/{aid}/sign")
    async def my_sign(aid: str, body: SignIn, request: Request, user=Depends(get_user)):
        return await signing.sign(db, await _mine(aid, user), body.typed_name, body.adopted, request)

    @r.post("/my/assignments/{aid}/acknowledge")
    async def my_ack(aid: str, user=Depends(get_user)):
        return await signing.acknowledge(db, await _mine(aid, user))

    return r
