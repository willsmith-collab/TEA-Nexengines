"""Set login & PIN — one function for staff, partner and resident accounts (System Console Users page + resident Profile card).
PINs are only ever stored hashed (plus the resident's existing encrypted copy for 'See resident PACT Life Pass PINs'); never logged."""
import re
import uuid
from datetime import datetime, timezone
from typing import Callable, Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel

from resident_engine.access import has
from resident_engine.common import encrypt
from resident_engine.lifepass_pin import e164, phone_hash

AUDIT = "sys_console_audit"
NO_PIN_STATUSES = ("archived", "exited")
STORE = {"staff": "users", "partner": "par_partners", "resident": "re_residents", "contract_vendor": "cv_vendors"}
PHONE_KINDS = ("resident", "contract_vendor")


class LoginPinIn(BaseModel):
    kind: str
    id: str
    login: str
    pin: str = ""  # blank = the system picks a random 6-digit PIN
    pin_confirm: str = ""
    source: str = "unknown"


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _ci(v: str) -> dict:
    return {"$regex": f"^{re.escape(v)}$", "$options": "i"}


def pin_status(kind: str, doc: dict) -> dict:
    """What every screen may show: set / not set (+ last changed). Never the PIN."""
    at = doc.get("pin_set_at") if kind == "resident" else doc.get("pin_updated_at")
    has_pin = bool(doc.get("pin_hash"))
    label = "Set" if has_pin else "Google sign-in" if kind == "staff" else "Not set"
    out = {"has_pin": has_pin, "pin_changed_at": at if has_pin else None, "pin_label": label}
    if kind == "resident":
        out["pin_blocked"] = doc.get("status") in NO_PIN_STATUSES
    return out


def can_assign(user: dict) -> bool:
    """Only Super Admins and PMCs assign PINs (owner, Nov 2026); nobody else, and nobody picks their own (PMCs excepted)."""
    from sch_engine.comm import is_pmc  # noqa: PLC0415
    return user.get("role") == "super_admin" or (user.get("role") != "resident" and is_pmc(user))


def phone_of(kind: str, doc: dict) -> Optional[str]:
    from resident_engine.common import decrypt  # noqa: PLC0415
    if doc.get("mobile_phone_enc"):
        return decrypt(doc["mobile_phone_enc"])
    return doc.get("mobile_phone_number") or doc.get("phone") or None


def label_of(doc: dict) -> str:
    return doc.get("name") or " ".join(x for x in (doc.get("first_name"), doc.get("last_name")) if x) or doc.get("email") or ""


def build(db, get_user, hash_password: Callable, owner_email: str, sms=None) -> APIRouter:
    r = APIRouter(prefix="/accounts", tags=["login-pin"])

    async def audit(user: dict, body: LoginPinIn, action: str, label: str, changes: dict) -> None:
        await db[AUDIT].insert_one({"id": str(uuid.uuid4()), "at": _now(), "actor": {"id": user.get("id"), "name": user.get("name"), "email": user.get("email")},
                                    "target_kind": body.kind, "target_id": body.id, "target_label": label, "action": action,
                                    "changes": {**changes, "source": {"from": None, "to": body.source[:40]}}})

    async def login_taken(login: str, kind: str, tid: str) -> bool:
        """Any OTHER account of any type already using this login (case-insensitive)."""
        def other(k):
            return {"id": {"$ne": tid}} if k == kind else {}
        if "@" in login:
            return bool(await db.users.find_one({"email": _ci(login), "role": {"$ne": "partner_user"}, **other("staff")}, {"_id": 1})
                        or await db.par_partners.find_one({"email": _ci(login), **other("partner")}, {"_id": 1})
                        or await db.re_residents.find_one({"email": _ci(login), "status": {"$nin": list(NO_PIN_STATUSES)}, **other("resident")}, {"_id": 1}))
        return bool(await db.re_residents.find_one({"mobile_phone_hash": phone_hash(login), "status": {"$nin": list(NO_PIN_STATUSES)}, **other("resident")}, {"_id": 1})
                    or await db.users.find_one({"mobile_phone_number": login, "role": {"$ne": "partner_user"}, **other("staff")}, {"_id": 1})
                    or await db.cv_vendors.find_one({"mobile_phone_hash": phone_hash(login), **other("contract_vendor")}, {"_id": 1}))

    def current_login(kind: str, doc: dict) -> Optional[str]:
        if kind in PHONE_KINDS:
            from resident_engine.common import decrypt  # noqa: PLC0415
            return decrypt(doc["mobile_phone_enc"]) if doc.get("mobile_phone_enc") else None
        return (doc.get("email") or "").lower() or None

    async def _apply(body: LoginPinIn, user: dict, doc: dict) -> dict:
        kind = body.kind
        if not (body.pin.isdigit() and len(body.pin) == 6):
            raise HTTPException(status_code=422, detail="PIN must be exactly 6 digits")
        if body.pin != body.pin_confirm:
            raise HTTPException(status_code=422, detail="The two PINs don't match")
        old = current_login(kind, doc)
        if kind in PHONE_KINDS:
            if kind == "resident" and doc.get("status") in NO_PIN_STATUSES:
                raise HTTPException(status_code=409, detail=f"{doc.get('status', '').title()} residents can't get a new PIN")
            login = e164(body.login)
        else:
            login = body.login.strip().lower()
            if not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", login):
                raise HTTPException(status_code=422, detail="Login must be a valid email address")
            if kind == "staff" and login != old and (old or "") == owner_email:
                raise HTTPException(status_code=403, detail="The primary owner's login email is protected")
        if login != old and await login_taken(login, kind, doc["id"]):
            raise HTTPException(status_code=409, detail="That login is already used by another account")
        ts, who = _now(), {"id": user.get("id"), "name": user.get("name"), "email": user.get("email")}
        upd = {"pin_hash": hash_password(body.pin), "pin_enc": encrypt(body.pin), "pin_set_by": who, "pin_assigned": True}  # encrypted copy: Super Admins / PMCs can view it
        if kind == "resident":
            upd.update(pin_set_at=ts)
            if login != old:
                upd.update(mobile_phone_enc=encrypt(login), mobile_phone_hash=phone_hash(login), mobile_phone_last4=login[-4:])
        elif kind == "contract_vendor":
            upd["pin_updated_at"] = ts
            if login != old:
                upd.update(mobile_phone_enc=encrypt(login), mobile_phone_hash=phone_hash(login), mobile_phone_last4=login[-4:])
        else:
            upd["pin_updated_at"] = ts
            if login != (doc.get("email") or ""):
                upd["email"] = login
        await db[STORE[kind]].update_one({"id": doc["id"]}, {"$set": upd})
        # clear failed-attempt lockouts on every key this account signs in with (old and new login)
        keys = {f"pin:{x}" for x in (old, login) if x}
        await db.auth_pin_attempts.update_many({"key": {"$in": list(keys)}}, {"$set": {"count": 0, "until": None}})
        notice = None
        if kind == "contract_vendor":
            await db.cv_sessions.update_many({"vendor_id": doc["id"], "revoked_at": None}, {"$set": {"revoked_at": ts}})
        if kind == "resident":
            lp = {f"phone:{phone_hash(x)}" for x in (old, login) if x and "@" not in x}
            await db.lp_pin_attempts.update_many({"key": {"$in": list(lp)}}, {"$set": {"count": 0, "locked_until": None}})
            await db.re_portal_tokens.update_many({"resident_id": doc["id"], "source": "pin_login", "revoked_at": None}, {"$set": {"revoked_at": ts, "revoked_by": who}})
            import problems  # noqa: PLC0415
            problems._count.clear()  # no_pin is computed live; drop the cached count so the inbox clears now
            from doc_engine.packs import REQ, required_ids  # noqa: PLC0415
            ids = await required_ids(db, "resident")
            n = await db[REQ].count_documents({"person_type": "resident", "person_id": doc["id"], "status": "pending", "library_id": {"$in": ids}}) if ids else 0
            if n:
                notice = f"PIN saved. PACT Life Pass access stays limited until {n} agreement pack(s) are signed."
        changes = {"pin": {"from": "set" if doc.get("pin_hash") else "not set", "to": "set"}}
        if login != old:
            changes["login"] = {"from": old, "to": login}
        await audit(user, body, "login_pin_set", login, changes)
        fresh = await db[STORE[kind]].find_one({"id": doc["id"]}, {"_id": 0})
        texted = False
        to = phone_of(kind, fresh) or (login if "@" not in login else None)
        if sms and to:
            try:
                from sms_engine import normalize_e164  # noqa: PLC0415
                r = await sms.send(recipient_phone=normalize_e164(to), recipient_name=label_of(fresh), category="pin_code", actor_email=user.get("email"), trigger="pin_assigned",
                                   message_body=f"TEA: your sign-in PIN is {body.pin}. Sign in with {login}. Keep it private.", redact=body.pin)
                texted = isinstance(r, dict) and r.get("status") not in ("failed", "skipped", "blocked", "error", "dry_run", None)
            except Exception:  # noqa: BLE001 — the PIN is saved; staff can read it to them
                texted = False
        return {"ok": True, "kind": kind, "id": doc["id"], "login": login, **pin_status(kind, fresh), "notice": notice, "pin": body.pin, "texted": texted}

    @r.get("/pin/{kind}/{tid}")
    async def view_pin(kind: str, tid: str, user=Depends(get_user)):
        """Super Admins and PMCs can see any assigned PIN; every look is audited."""
        if kind not in STORE:
            raise HTTPException(status_code=422, detail="Unknown account type")
        if not can_assign(user):
            raise HTTPException(status_code=403, detail="Only Super Admins and PMCs can see PINs")
        doc = await db[STORE[kind]].find_one({"id": tid}, {"_id": 0})
        if not doc:
            raise HTTPException(status_code=404, detail="Account not found")
        from resident_engine.common import decrypt  # noqa: PLC0415
        pin = decrypt(doc["pin_enc"]) if doc.get("pin_enc") else None
        await db[AUDIT].insert_one({"id": str(uuid.uuid4()), "at": _now(), "actor": {"id": user.get("id"), "name": user.get("name"), "email": user.get("email")},
                                    "target_kind": kind, "target_id": tid, "target_label": label_of(doc), "action": "pin_viewed", "changes": {}})
        return {"pin": pin, "has_pin": bool(doc.get("pin_hash")),
                "note": None if pin else ("Set before · not viewable. Assign a new PIN to see it." if doc.get("pin_hash") else "No PIN assigned yet")}

    @r.post("/login-pin")
    async def set_login_pin(body: LoginPinIn, user=Depends(get_user)):
        if body.kind not in STORE:
            raise HTTPException(status_code=422, detail="Account type must be staff, partner, resident or contract_vendor")
        doc = await db[STORE[body.kind]].find_one({"id": body.id}, {"_id": 0})
        label = (doc or {}).get("email") or (doc or {}).get("name") or " ".join(x for x in ((doc or {}).get("first_name"), (doc or {}).get("last_name")) if x) or body.id
        try:
            if not can_assign(user):
                raise HTTPException(status_code=403, detail="Only Super Admins and PMCs assign PINs")
            if not body.pin:
                import secrets  # noqa: PLC0415
                body.pin = body.pin_confirm = f"{secrets.randbelow(900000) + 100000}"
            if not doc or (body.kind == "staff" and doc.get("role") == "partner_user"):
                raise HTTPException(status_code=404, detail="Account not found")
            if body.kind == "staff" and doc.get("role") == "super_admin" and user.get("role") != "super_admin":
                raise HTTPException(status_code=403, detail="Only a Super Admin can set a Super Admin's login and PIN")
            return await _apply(body, user, doc)
        except HTTPException as e:
            await audit(user, body, "login_pin_refused", label, {"reason": {"from": None, "to": str(e.detail)[:200]}, "status_code": {"from": None, "to": e.status_code}})
            raise

    @r.get("/login-pin/resident/{rid}")
    async def resident_login_status(rid: str, user=Depends(get_user)):
        """Profile card row: Set / Not set. Login shown only to people who can change it."""
        from resident_engine.access import resident_for  # noqa: PLC0415
        res = await resident_for(db, user, rid)
        can = can_assign(user)
        return {**pin_status("resident", res), "can_set": can, "login": current_login("resident", res) if can else None,
                "phone_last4": res.get("mobile_phone_last4"), "status": res.get("status")}

    async def apply_for(kind: str, aid: str, login: str, pin: str, pin_confirm: str, source: str, user: dict) -> dict:
        """Same function, called from other screens (e.g. the Contract Vendor invite)."""
        body = LoginPinIn(kind=kind, id=aid, login=login, pin=pin, pin_confirm=pin_confirm, source=source)
        doc = await db[STORE[kind]].find_one({"id": aid}, {"_id": 0})
        try:
            return await _apply(body, user, doc)
        except HTTPException as e:
            await audit(user, body, "login_pin_refused", (doc or {}).get("name") or aid, {"reason": {"from": None, "to": str(e.detail)[:200]}})
            raise

    r.login_taken, r.apply_for = login_taken, apply_for
    return r
