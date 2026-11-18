"""par_partners — partner directory (SA only): pending → active ⇄ inactive, invites, per-partner permission overrides."""
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel

from finance_engine.common import actor, history_entry, now, require_super
from finance_engine.workflow import build_workflow_router

from .auth import make_invite
from .common import C, ENGINE, PERMISSIONS, TYPES, effective_permissions

STATUSES = ("pending", "active", "inactive")


class PartnerIn(BaseModel):
    first_name: str
    last_name: str
    email: str
    phone: str = ""
    type: str
    organization: str = ""
    notes: str = ""


class PartnerPatch(BaseModel):
    first_name: Optional[str] = None
    last_name: Optional[str] = None
    phone: Optional[str] = None
    organization: Optional[str] = None
    notes: Optional[str] = None


class OverrideIn(BaseModel):
    granted: Optional[bool] = None


async def _create(db, body: PartnerIn, user: dict) -> dict:
    email = body.email.strip().lower()
    if not body.first_name.strip() or not body.last_name.strip() or "@" not in email:
        raise HTTPException(status_code=422, detail="First name, last name and a valid email are required")
    if body.type not in TYPES:
        raise HTTPException(status_code=422, detail=f"type must be one of {list(TYPES)}")
    if await db[C["partners"]].find_one({"email": email}, {"_id": 1}):
        raise HTTPException(status_code=409, detail="A partner with that email already exists")
    return {"first_name": body.first_name.strip(), "last_name": body.last_name.strip(), "email": email,
            "phone": body.phone.strip(), "type": body.type, "organization": body.organization.strip(),
            "notes": body.notes.strip(), "invite_sent_at": None, "last_login_at": None, "password_hash": None}


async def _summary(db, scope: dict) -> dict:
    return {"count": await db[C["partners"]].count_documents({"status": "pending"})}


def _invite_html(p: dict, url: str) -> str:
    return (f"<p>Hi {p['first_name']},</p><p>You've been invited to The Exchange Alliance partner portal.</p>"
            f"<p><a href=\"{url}\">Set your 6-digit PIN</a> (link expires in 72 hours).</p>"
            f"<p>After that, sign in at the TEA sign-in page: choose <b>Partner / Referring agency</b>, then your email and PIN (or Google).</p>")


def build(db, get_user, send_email) -> APIRouter:
    r = build_workflow_router(
        db, get_user, coll="partners", collection=C["partners"], prefix="/par/partners", label="Partner",
        ref_type="partner", create_model=PartnerIn, on_create=_create, initial="pending", statuses=STATUSES,
        summary=_summary, sa_only=True, hidden=("password_hash",), engine=ENGINE, tag="partner-engine",
        sort=("created_at", -1),
        transitions={
            "activate": {"frm": ("pending", "inactive"), "to": "active"},
            "deactivate": {"frm": ("pending", "active"), "to": "inactive"},
        })

    async def _log(pid: str, user: dict, status: str, note: str, extra: Optional[dict] = None) -> None:
        await db[C["partners"]].update_one({"id": pid}, {"$set": extra or {},
                                                         "$push": {"history": history_entry(user, status, status, note)}})

    @r.patch("/{rid}")
    async def edit_partner(rid: str, body: PartnerPatch, user=Depends(get_user)):
        require_super(user, "edit partners")
        rec = await r.load(rid, user)
        upd = {k: v.strip() for k, v in body.model_dump(exclude_none=True).items()}
        if not upd or any(not upd.get(k, "x") for k in ("first_name", "last_name")):
            raise HTTPException(status_code=422, detail="Nothing valid to update")
        await _log(rid, user, rec["status"], "Profile edited · " + ", ".join(upd), upd)
        return r.view(await r.load(rid, user))

    @r.post("/{rid}/invite")
    async def send_invite(rid: str, request: Request, user=Depends(get_user)):
        require_super(user, "invite partners")
        rec = await r.load(rid, user)
        if rec["status"] == "inactive":
            raise HTTPException(status_code=409, detail="Activate the partner before sending an invite")
        origin = request.headers.get("Origin") or request.headers.get("Referer") or str(request.base_url)
        inv = await make_invite(db, rec, origin.split("/admin")[0])
        sent = await send_email(rec["email"], "Your Exchange Alliance partner invite", _invite_html(rec, inv["invite_url"]))
        await _log(rid, user, rec["status"], f"Invite sent{'' if sent else ' (email not delivered — link copied)'}",
                   {"invite_sent_at": now()})
        return {**inv, "email_sent": bool(sent)}

    @r.get("/{rid}/permissions")
    async def get_permissions(rid: str, user=Depends(get_user)):
        require_super(user, "view partner permissions")
        return {"permissions": await effective_permissions(db, await r.load(rid, user))}

    @r.put("/{rid}/permissions/{key}")
    async def set_permission(rid: str, key: str, body: OverrideIn, user=Depends(get_user)):
        require_super(user, "change partner permissions")
        raise HTTPException(status_code=410, detail="Access is set in one place only: SA Controls · Access Matrix")
        if key not in PERMISSIONS:
            raise HTTPException(status_code=422, detail="Unknown permission key")
        rec = await r.load(rid, user)
        if body.granted is None:
            await db[C["permissions"]].delete_one({"partner_id": rid, "key": key})
            note = f"Permission {key} reset to type default"
        else:
            await db[C["permissions"]].update_one({"partner_id": rid, "key": key}, {"$set": {
                "granted": body.granted, "set_by": actor(user), "set_at": now()}}, upsert=True)
            note = f"Permission {key} {'granted' if body.granted else 'denied'} (override)"
        await _log(rid, user, rec["status"], note)
        return {"permissions": await effective_permissions(db, rec)}

    return r
