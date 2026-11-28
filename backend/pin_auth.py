"""One sign-in for everyone: email (or resident mobile) + 6-digit PIN, or Google. No passwords.
First-time / forgotten PIN: email a 6-digit code (and text it if a phone is on file), then choose a PIN."""
from typing import Optional
from datetime import datetime, timedelta, timezone
import hashlib
import re
import secrets

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from resident_engine.common import decrypt, encrypt
from resident_engine.lifepass_pin import e164, phone_hash
from resident_engine.portal import _hash

ATTEMPTS = "auth_pin_attempts"
CODES = "auth_pin_codes"
MAX_FAILS, WAIT_MINUTES, CODE_MINUTES = 5, 1, 15


class SignInIn(BaseModel):
    identifier: str
    pin: str
    group: Optional[str] = None  # staff | partner | resident — the choice picked on the sign-in page


class CodeIn(BaseModel):
    email: str


class SetPinIn(BaseModel):
    email: str
    code: str
    pin: str


def _ts() -> datetime:
    return datetime.now(timezone.utc)


def build(db, create_access_token, user_public, hash_password, verify_password, send_email, sms) -> APIRouter:
    r = APIRouter(prefix="/auth", tags=["pin-auth"])

    async def _wait(key: str) -> None:
        d = await db[ATTEMPTS].find_one({"key": key}, {"_id": 0}) or {}
        until = d.get("until")
        if until and datetime.fromisoformat(until) > _ts():
            raise HTTPException(status_code=429, detail="Too many wrong PINs. Wait 1 minute and try again.")

    async def _fail(key: str):
        d = await db[ATTEMPTS].find_one({"key": key}, {"_id": 0}) or {}
        n = d.get("count", 0) + 1
        upd = {"count": 0, "until": (_ts() + timedelta(minutes=WAIT_MINUTES)).isoformat()} if n >= MAX_FAILS else {"count": n}
        await db[ATTEMPTS].update_one({"key": key}, {"$set": upd}, upsert=True)
        raise HTTPException(status_code=401, detail="That email/number and PIN don't match")

    async def staff_session(user: dict) -> dict:
        from roles import apply_staff_role  # noqa: PLC0415
        user.pop("password_hash", None)
        return {"kind": "staff", "token": create_access_token(user["id"], user["email"]), "user": user_public(await apply_staff_role(db, user))}

    async def partner_session(p: dict) -> dict:
        from roles import apply_partner_desk, partner_desk_user  # noqa: PLC0415
        u = await partner_desk_user(db, p)
        await db.par_partners.update_one({"id": p["id"]}, {"$set": {"last_login_at": _ts().isoformat()}})
        return {"kind": "staff", "token": create_access_token(u["id"], u["email"]), "user": user_public(await apply_partner_desk(db, u))}

    async def resident_session(res: dict) -> dict:
        from roles import leader_login_extra  # noqa: PLC0415
        token = f"rp_{secrets.token_urlsafe(32)}"
        who = {"id": res["id"], "name": "pin sign-in", "email": None}
        await db.re_portal_tokens.insert_one({"resident_id": res["id"], "token_hash": _hash(token), "source": "pin_login", "created_by": who,
                                              "created_at": _ts().isoformat(), "revoked_at": None, "last_used_at": None})
        return {"kind": "resident", "token": token, "resident": {"id": res["id"], "first_name": res.get("first_name"), "last_name": res.get("last_name"),
                                                                 "preferred_name": res.get("preferred_name"), "phase": res.get("current_phase")},
                **(await leader_login_extra(db, res, create_access_token))}

    async def accounts(email: str) -> list:
        """Every account (staff, partner, resident) that uses this email — one person can be several types."""
        out = [("staff", u) async for u in db.users.find({"email": email, "status": {"$ne": "disabled"}, "role": {"$ne": "partner_user"}}, {"_id": 0})]
        out += [("partner", p) async for p in db.par_partners.find({"email": email, "status": "active", "desk_login": {"$ne": False}}, {"_id": 0})]
        out += [("resident", x) async for x in db.re_residents.find({"email": {"$regex": f"^{re.escape(email)}$", "$options": "i"}, "status": "active"}, {"_id": 0})]
        return out

    async def session_for(kind: str, doc: dict) -> dict:
        if kind == "contract_vendor":
            from vendor_portal import vendor_session  # noqa: PLC0415
            return await vendor_session(db, doc)
        return await (staff_session(doc) if kind == "staff" else partner_session(doc) if kind == "partner" else resident_session(doc))

    @r.post("/sign-in")
    async def sign_in(body: SignInIn):
        ident = body.identifier.strip().lower()
        if "@" not in ident:
            try:
                ident = e164(ident)
            except HTTPException:
                raise HTTPException(status_code=401, detail="That email/number and PIN don't match")
        key = f"pin:{ident}"
        await _wait(key)
        if not (body.pin.isdigit() and len(body.pin) == 6):
            await _fail(key)
        if "@" in ident:
            cands = [(k, d) for k, d in await accounts(ident) if d.get("pin_hash")]
        else:
            ph = ident
            cands = [("resident", x) async for x in db.re_residents.find({"mobile_phone_hash": phone_hash(ph), "status": "active", "pin_hash": {"$exists": True}}, {"_id": 0})]
            cands += [("staff", u) async for u in db.users.find({"mobile_phone_number": ph, "pin_hash": {"$nin": [None, ""]}, "status": {"$ne": "disabled"}}, {"_id": 0})]
            cands += [("contract_vendor", v) async for v in db.cv_vendors.find({"mobile_phone_hash": phone_hash(ph), "status": "active", "pin_hash": {"$nin": [None, ""]}}, {"_id": 0})]
        if body.group in ("staff", "partner", "resident", "contract_vendor"):
            cands = [(k, d) for k, d in cands if k == body.group]
        for kind, d in cands:
            if verify_password(body.pin, d["pin_hash"]):
                await db[ATTEMPTS].delete_one({"key": key})
                return await session_for(kind, d)
        await _fail(key)

    @r.post("/pin-code/request")
    async def request_code(body: CodeIn):
        email = body.email.strip().lower()
        ok = {"ok": True, "message": "If that email is on file, a 6-digit code is on its way. It works for 15 minutes."}
        accs = await accounts(email)
        if not accs:
            return ok
        prev = await db[CODES].find_one({"email": email}, {"_id": 0, "sent_at": 1})
        if prev and prev.get("sent_at") and datetime.fromisoformat(prev["sent_at"]) > _ts() - timedelta(seconds=60):
            raise HTTPException(status_code=429, detail="A code was just sent. Wait a minute before asking again.")
        code = f"{secrets.randbelow(10**6):06d}"
        await db[CODES].update_one({"email": email}, {"$set": {"code_hash": hashlib.sha256(code.encode()).hexdigest(), "tries": 0, "sent_at": _ts().isoformat(),
                                                                "expires_at": (_ts() + timedelta(minutes=CODE_MINUTES)).isoformat()}}, upsert=True)
        await send_email(email, "Your TEA sign-in code", f"<p>Your code to set your TEA PIN is <b style='font-size:20px'>{code}</b>.</p><p>It works for 15 minutes. If you didn't ask for it, ignore this email.</p>")
        phones = [d.get("mobile_phone_number") or d.get("phone") or (decrypt(d["mobile_phone_enc"]) if d.get("mobile_phone_enc") else None) for _, d in accs]
        phone = next((p for p in phones if p), None)
        if phone:
            try:
                await sms.send(recipient_phone=e164(phone), recipient_name=email, message_body=f"TEA: your code to set your PIN is {code} (15 min).",
                               category="pin_code", actor_email="system")
            except Exception:  # noqa: BLE001 — email already sent; a text is a bonus
                pass
        return ok

    @r.post("/pin-code/verify")
    async def set_pin(body: SetPinIn):
        email = body.email.strip().lower()
        c = await db[CODES].find_one({"email": email}, {"_id": 0})
        if not c or datetime.fromisoformat(c["expires_at"]) < _ts() or c.get("tries", 0) >= 5:
            raise HTTPException(status_code=400, detail="That code expired — ask for a new one")
        if hashlib.sha256(body.code.strip().encode()).hexdigest() != c["code_hash"]:
            await db[CODES].update_one({"email": email}, {"$inc": {"tries": 1}})
            raise HTTPException(status_code=400, detail="That code isn't right")
        if not (body.pin.isdigit() and len(body.pin) == 6):
            raise HTTPException(status_code=422, detail="Your PIN must be exactly 6 digits")
        h, ts = hash_password(body.pin), _ts().isoformat()
        accs = await accounts(email)
        from sch_engine.comm import is_pmc  # noqa: PLC0415
        if not any(kind == "staff" and is_pmc(d) for kind, d in accs):  # only PMCs set their own PIN; everyone else waits for a Super Admin
            raise HTTPException(status_code=403, detail="Your PIN is assigned by a Super Admin. Ask them to set it, and it will be texted to you.")
        for kind, d in accs:
            coll = {"staff": "users", "partner": "par_partners", "resident": "re_residents"}[kind]
            extra = {"pin_enc": encrypt(body.pin), "pin_set_at": ts} if kind == "resident" else {"pin_updated_at": ts}
            await db[coll].update_one({"id": d["id"]}, {"$set": {"pin_hash": h, **extra}})
        await db[CODES].delete_one({"email": email})
        await db[ATTEMPTS].delete_one({"key": f"pin:{email}"})
        if not accs:
            raise HTTPException(status_code=400, detail="That code expired — ask for a new one")
        order = {"staff": 0, "partner": 1, "resident": 2}
        kind, d = sorted(accs, key=lambda x: order[x[0]])[0]
        return await session_for(kind, {**d, "pin_hash": h})

    r.session_for = session_for  # used by the Google exchange
    r.accounts = accounts
    return r
