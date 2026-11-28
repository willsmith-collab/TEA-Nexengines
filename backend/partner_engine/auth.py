"""Partner-only auth: own password hash in par_partners, own JWT type ('partner_access') that staff endpoints reject.

Invite → one-time set-PIN token (sha256-hashed, 72h, single use) → partner sets a 6-digit PIN → active; then signs in on the TEA sign-in page.
Brute force: 5 failed logins per account email → 15 minute lockout (ingress IPs vary, so email is the key).
"""
import hashlib
import os
import secrets
from datetime import datetime, timedelta, timezone
from typing import Optional

import bcrypt
import jwt
from fastapi import APIRouter, Depends, Header, HTTPException
from pydantic import BaseModel

from finance_engine.common import history_entry, new_id, now

from .common import C, effective_permissions

TOKEN_TYPE = "partner_access"
TOKEN_HOURS = 12
INVITE_HOURS = 72
MAX_FAILS, LOCK_MINUTES = 5, 15
PUBLIC_EXCLUDE = {"_id": 0, "password_hash": 0}


def _secret() -> str:
    return os.environ["JWT_SECRET"]


def _sha(t: str) -> str:
    return hashlib.sha256(t.encode()).hexdigest()


def hash_pw(pw: str) -> str:
    return bcrypt.hashpw(pw.encode()[:72], bcrypt.gensalt()).decode()


def check_pw(pw: str, hashed: Optional[str]) -> bool:
    try:
        return bool(hashed) and bcrypt.checkpw(pw.encode()[:72], hashed.encode())
    except ValueError:
        return False


def partner_token(pid: str) -> str:
    return jwt.encode({"sub": pid, "type": TOKEN_TYPE, "exp": datetime.now(timezone.utc) + timedelta(hours=TOKEN_HOURS)},
                      _secret(), algorithm="HS256")


def system_actor(partner: dict) -> dict:
    return {"id": partner["id"], "name": f"{partner['first_name']} {partner['last_name']} (partner)",
            "email": partner["email"]}


async def make_invite(db, partner: dict, origin: str) -> dict:
    await db[C["invite_tokens"]].update_many({"partner_id": partner["id"], "used_at": None},
                                             {"$set": {"used_at": now(), "superseded": True}})
    token = secrets.token_urlsafe(32)
    exp = (datetime.now(timezone.utc) + timedelta(hours=INVITE_HOURS)).isoformat()
    await db[C["invite_tokens"]].insert_one({"id": new_id(), "partner_id": partner["id"], "token_hash": _sha(token),
                                             "expires_at": exp, "used_at": None, "created_at": now()})
    return {"invite_url": f"{origin.rstrip('/')}/partner/set-pin?token={token}", "expires_at": exp}


def build_dependency(db):
    async def get_current_partner(authorization: Optional[str] = Header(None)) -> dict:
        if not authorization or not authorization.startswith("Bearer "):
            raise HTTPException(status_code=401, detail="Not authenticated")
        try:
            payload = jwt.decode(authorization[7:], _secret(), algorithms=["HS256"])
        except jwt.ExpiredSignatureError:
            raise HTTPException(status_code=401, detail="Session expired") from None
        except jwt.InvalidTokenError:
            raise HTTPException(status_code=401, detail="Invalid token") from None
        if payload.get("type") != TOKEN_TYPE:
            raise HTTPException(status_code=401, detail="Partner token required")
        p = await db[C["partners"]].find_one({"id": payload["sub"]}, PUBLIC_EXCLUDE)
        if not p or p["status"] != "active":
            raise HTTPException(status_code=401, detail="Partner account is not active")
        return p
    return get_current_partner


class LoginIn(BaseModel):
    email: str
    password: str


class SetPinIn(BaseModel):
    token: str
    pin: str


async def _invite_row(db, token: str) -> dict:
    row = await db[C["invite_tokens"]].find_one({"token_hash": _sha(token)}, {"_id": 0})
    if not row or row["used_at"] or row["expires_at"] < now():
        raise HTTPException(status_code=400, detail="This invite link is invalid or has expired")
    return row


def build(db, get_partner) -> APIRouter:
    r = APIRouter(prefix="/par/auth", tags=["partner-auth"])

    @r.post("/login")
    async def login(body: LoginIn):
        raise HTTPException(status_code=410, detail="Passwords are retired. Sign in with your email and 6-digit PIN, or with Google.")
        email = body.email.strip().lower()
        ident = f"email:{email}"
        att = await db[C["login_attempts"]].find_one({"identifier": ident}, {"_id": 0}) or {}
        if att.get("locked_until") and att["locked_until"] > now():
            raise HTTPException(status_code=429, detail="Too many failed attempts — try again in 15 minutes")
        p = await db[C["partners"]].find_one({"email": email}, {"_id": 0})
        if not p or not check_pw(body.password, p.get("password_hash")):
            fails = att.get("count", 0) + 1
            lock = (datetime.now(timezone.utc) + timedelta(minutes=LOCK_MINUTES)).isoformat() if fails >= MAX_FAILS else None
            await db[C["login_attempts"]].update_one({"identifier": ident}, {"$set": {
                "count": 0 if lock else fails, "locked_until": lock, "updated_at": now()}}, upsert=True)
            raise HTTPException(status_code=401, detail="Invalid email or password")
        if p["status"] != "active":
            raise HTTPException(status_code=403, detail="Your partner account is not active")
        await db[C["login_attempts"]].delete_many({"identifier": ident})
        await db[C["partners"]].update_one({"id": p["id"]}, {"$set": {"last_login_at": now()}, "$push": {
            "history": {**history_entry(None, p["status"], p["status"], "Signed in"), "actor": system_actor(p)}}})
        return {"token": partner_token(p["id"]), "partner": {k: v for k, v in p.items() if k != "password_hash"}}

    @r.get("/invite")
    async def check_invite(token: str):
        row = await _invite_row(db, token)
        p = await db[C["partners"]].find_one({"id": row["partner_id"]}, {"_id": 0, "email": 1, "first_name": 1})
        return {"email": p["email"], "first_name": p["first_name"], "expires_at": row["expires_at"]}

    @r.post("/set-pin")
    async def set_pin(body: SetPinIn):
        raise HTTPException(status_code=403, detail="Your PIN is assigned by a Super Admin. It will be texted to you.")
        if not (body.pin.isdigit() and len(body.pin) == 6):
            raise HTTPException(status_code=422, detail="Your PIN must be exactly 6 digits")
        row = await _invite_row(db, body.token)
        p = await db[C["partners"]].find_one({"id": row["partner_id"]}, PUBLIC_EXCLUDE)
        if p["status"] == "inactive":
            raise HTTPException(status_code=403, detail="Your partner account is not active")
        res = await db[C["invite_tokens"]].update_one({"id": row["id"], "used_at": None}, {"$set": {"used_at": now()}})
        if not res.modified_count:
            raise HTTPException(status_code=400, detail="This invite link is invalid or has expired")
        entry = {**history_entry(None, p["status"], "active", "PIN set from invite"), "actor": system_actor(p)}
        await db[C["partners"]].update_one({"id": p["id"]}, {"$set": {"pin_hash": hash_pw(body.pin), "pin_updated_at": now(), "status": "active"},
                                                            "$push": {"history": entry}})
        return {"ok": True, "email": p["email"]}

    @r.get("/me")
    async def me(partner=Depends(get_partner)):
        return {"partner": partner, "permissions": await effective_permissions(db, partner)}

    return r
