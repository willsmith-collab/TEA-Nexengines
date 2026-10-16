"""Life Pass PIN sign-in. Staff set a resident's 6-digit PIN + phone in the Admin OS; the app signs in with {identifier: phone, pin}.
Residents get an rp_ portal token (source pin_login — magic links stay valid); staff with a PIN on their account get their normal JWT.
5 wrong tries on one phone/email → locked 15 minutes."""
import hashlib
import hmac
import os
import re
import secrets
from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel

from .access import resident_for
from .common import C, actor, decrypt, encrypt, now
from .portal import _hash

ATTEMPTS = "lp_pin_attempts"
MAX_TRIES, LOCK_MIN = 5, 15


class PinSetIn(BaseModel):
    pin: str
    phone: str = ""


class PinLoginIn(BaseModel):
    identifier: str
    pin: str


def e164(raw: str) -> str:
    d = re.sub(r"\D", "", raw or "")
    if len(d) == 10:
        d = "1" + d
    if not (11 <= len(d) <= 15):
        raise HTTPException(status_code=422, detail="Enter a full mobile number, like (843) 555-0123")
    return "+" + d


def phone_hash(phone: str) -> str:
    return hmac.new(os.environ["HOH2_PHI_KEY"].encode(), phone.encode(), hashlib.sha256).hexdigest()


def build(db, get_user, hash_password, verify_password, create_access_token, user_public) -> APIRouter:
    r = APIRouter(tags=["life-pass-pin"])
    R = db[C["residents"]]

    async def _locked(key: str):
        doc = await db[ATTEMPTS].find_one({"key": key}, {"_id": 0})
        if doc and doc.get("locked_until") and datetime.fromisoformat(doc["locked_until"]) > datetime.now(timezone.utc):
            mins = int((datetime.fromisoformat(doc["locked_until"]) - datetime.now(timezone.utc)).total_seconds() // 60) + 1
            raise HTTPException(status_code=423, detail=f"Too many wrong PINs. Try again in {mins} minutes.")

    async def _fail(key: str):
        doc = await db[ATTEMPTS].find_one({"key": key}, {"_id": 0}) or {}
        n = 1 if doc.get("locked_until") else doc.get("count", 0) + 1
        upd = {"key": key, "count": n, "last_at": now(), "locked_until": None}
        if n >= MAX_TRIES:
            upd["locked_until"] = (datetime.now(timezone.utc) + timedelta(minutes=LOCK_MIN)).isoformat()
        await db[ATTEMPTS].update_one({"key": key}, {"$set": upd}, upsert=True)
        raise HTTPException(status_code=401, detail="That phone number and PIN don't match")

    async def _revoke_pin_sessions(rid: str, who: dict):
        await db[C["portal_tokens"]].update_many({"resident_id": rid, "source": "pin_login", "revoked_at": None},
                                                 {"$set": {"revoked_at": now(), "revoked_by": who}})

    # ── Staff: manage a resident's PIN ─────────────────────
    @r.get("/re/residents/{rid}/lifepass-pin")
    async def pin_status(rid: str, user=Depends(get_user)):
        res = await resident_for(db, user, rid)
        lock = None
        if res.get("mobile_phone_hash"):
            doc = await db[ATTEMPTS].find_one({"key": f"phone:{res['mobile_phone_hash']}"}, {"_id": 0}) or {}
            lock = doc.get("locked_until") if doc.get("locked_until") and doc["locked_until"] > now() else None
        return {"has_pin": bool(res.get("pin_hash")), "phone_last4": res.get("mobile_phone_last4"), "has_phone": bool(res.get("mobile_phone_hash")),
                "pin_set_at": res.get("pin_set_at"), "pin_set_by": res.get("pin_set_by"), "locked_until": lock}

    @r.post("/re/residents/{rid}/lifepass-pin")
    async def set_pin(rid: str, body: PinSetIn, user=Depends(get_user)):
        res = await resident_for(db, user, rid)
        if not (body.pin.isdigit() and len(body.pin) == 6):
            raise HTTPException(status_code=422, detail="PIN must be exactly 6 digits")
        upd = {"pin_hash": hash_password(body.pin), "pin_set_at": now(), "pin_set_by": actor(user)}
        if body.phone.strip():
            ph = e164(body.phone)
            h = phone_hash(ph)
            if await R.find_one({"mobile_phone_hash": h, "id": {"$ne": rid}, "status": "active"}, {"_id": 1}):
                raise HTTPException(status_code=409, detail="Another active resident already uses this phone number")
            upd.update(mobile_phone_enc=encrypt(ph), mobile_phone_hash=h, mobile_phone_last4=ph[-4:])
        elif not res.get("mobile_phone_hash"):
            raise HTTPException(status_code=422, detail="Add the resident's mobile number — they sign in with it")
        await R.update_one({"id": rid}, {"$set": upd})
        await _revoke_pin_sessions(rid, actor(user))
        await db[ATTEMPTS].delete_one({"key": f"phone:{upd.get('mobile_phone_hash') or res['mobile_phone_hash']}"})
        return await pin_status(rid, user)

    @r.delete("/re/residents/{rid}/lifepass-pin")
    async def remove_pin(rid: str, user=Depends(get_user)):
        await resident_for(db, user, rid)
        await R.update_one({"id": rid}, {"$unset": {"pin_hash": "", "pin_set_at": "", "pin_set_by": ""}})
        await _revoke_pin_sessions(rid, actor(user))
        return await pin_status(rid, user)

    # ── App: sign in with phone (or staff email) + PIN ─────
    @r.post("/lp/auth/login-pin")
    async def login_pin(body: PinLoginIn):
        ident = body.identifier.strip()
        is_email = "@" in ident
        phone = None if is_email else e164(ident)
        key = f"email:{ident.lower()}" if is_email else f"phone:{phone_hash(phone)}"
        await _locked(key)
        if not (body.pin.isdigit() and len(body.pin) == 6):
            await _fail(key)
        if not is_email:
            matches = await R.find({"mobile_phone_hash": phone_hash(phone), "status": "active", "pin_hash": {"$exists": True}}, {"_id": 0}).to_list(5)
            res = next((x for x in matches if verify_password(body.pin, x["pin_hash"])), None)
            if res:
                await db[ATTEMPTS].delete_one({"key": key})
                await _revoke_pin_sessions(res["id"], {"id": res["id"], "name": "pin sign-in", "email": None})
                token = f"rp_{secrets.token_urlsafe(32)}"
                await db[C["portal_tokens"]].insert_one({"resident_id": res["id"], "token_hash": _hash(token), "source": "pin_login",
                                                         "created_by": {"id": res["id"], "name": "pin sign-in", "email": None},
                                                         "created_at": now(), "revoked_at": None, "last_used_at": None})
                return {"kind": "resident", "token": token, "resident": {
                    "id": res["id"], "first_name": res.get("first_name"), "last_name": res.get("last_name"),
                    "preferred_name": res.get("preferred_name"), "phase": res.get("current_phase")}}
        flt = {"email": ident.lower()} if is_email else {"mobile_phone_number": phone}
        user = await db.users.find_one({**flt, "pin_hash": {"$nin": [None, ""]}, "status": {"$ne": "disabled"}}, {"_id": 0})
        if user and verify_password(body.pin, user["pin_hash"]):
            await db[ATTEMPTS].delete_one({"key": key})
            user.pop("password_hash", None)
            return {"kind": "staff", "token": create_access_token(user["id"], user["email"]), "user": user_public(user)}
        await _fail(key)

    @r.post("/lp/auth/logout-pin")
    async def logout_pin(token: str = ""):
        """Sign a PIN session out (website / app). Magic links are left alone — staff manage those."""
        if token:
            await db[C["portal_tokens"]].update_one({"token_hash": _hash(token), "source": "pin_login", "revoked_at": None},
                                                    {"$set": {"revoked_at": now(), "revoked_by": {"id": None, "name": "signed out", "email": None}}})
        return {"ok": True}

    return r


async def backfill(db) -> None:
    """Idempotent: lookup hash + last4 for residents whose phone was stored before PIN sign-in existed."""
    async for x in db[C["residents"]].find({"mobile_phone_enc": {"$nin": [None, ""]}, "mobile_phone_hash": {"$exists": False}}, {"_id": 0, "id": 1, "mobile_phone_enc": 1}):
        try:
            ph = e164(decrypt(x["mobile_phone_enc"]))
        except HTTPException:
            continue
        await db[C["residents"]].update_one({"id": x["id"]}, {"$set": {"mobile_phone_hash": phone_hash(ph), "mobile_phone_last4": ph[-4:]}})
    await db[ATTEMPTS].create_index("key", unique=True)
