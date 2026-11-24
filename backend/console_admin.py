"""System Console · Accounts (Super Admin only): edit staff users, partner portal and resident portal accounts.
Every change is appended to sys_console_audit (insert-only; secrets are never recorded)."""
import re
import uuid
from datetime import datetime, timezone
from typing import Callable, List, Optional

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel

from partner_engine.auth import make_invite
from partner_engine.common import C as PC, PERMISSIONS as PARTNER_PERMS, TYPES as PARTNER_TYPES, effective_permissions
from resident_engine.access import STAFF_PERMS, history_entry, log_resident
from resident_engine.common import C as RC, RESIDENT_STATUSES
from resident_engine.portal import issue_token
from resident_engine.sa_controls import apply_status_change
from login_pin import pin_status
from sch_engine.sms_notify import text_people


async def clear_case_manager(db, staff: dict, by: dict) -> int:
    """Removed staff member → no longer case manager on any resident (past records keep their name)."""
    email = (staff.get("email") or "").strip()
    ors = [{"case_manager_id": staff["id"]}]
    if email:
        ors.append({"case_manager.email": {"$regex": f"^{re.escape(email)}$", "$options": "i"}})
    entry = history_entry(by, "case_manager_cleared", None, None, f"Case manager {staff.get('name') or email} removed from staff")
    res = await db[RC["residents"]].update_many({"$or": ors}, {"$set": {"case_manager_id": None, "case_manager": None, "updated_at": entry["at"]},
                                                              "$push": {"history": entry}})
    return res.modified_count

ROLES = ("staff", "partner", "super_admin")
USER_STATUSES = ("active", "disabled")
PARTNER_STATUSES = ("pending", "active", "inactive")
AUDIT = "sys_console_audit"


def now() -> str:
    return datetime.now(timezone.utc).isoformat()


def who(u: dict) -> dict:
    return {"id": u.get("id"), "name": u.get("name"), "email": u.get("email")}


class StaffIn(BaseModel):
    name: str
    email: str
    role: str = "staff"
    title: Optional[str] = None
    mobile_phone_number: Optional[str] = None
    staff_permissions: List[str] = []
    send_email: bool = True


class StaffPatch(BaseModel):
    name: Optional[str] = None
    email: Optional[str] = None
    title: Optional[str] = None
    role: Optional[str] = None
    status: Optional[str] = None
    mobile_phone_number: Optional[str] = None
    sms_alerts_enabled: Optional[bool] = None
    staff_permissions: Optional[List[str]] = None


class PartnerPatch(BaseModel):
    first_name: Optional[str] = None
    last_name: Optional[str] = None
    email: Optional[str] = None
    phone: Optional[str] = None
    organization: Optional[str] = None
    notes: Optional[str] = None
    type: Optional[str] = None
    status: Optional[str] = None
    permissions: Optional[dict] = None  # {key: true|false|null(reset to type default)}


class ResidentPatch(BaseModel):
    first_name: Optional[str] = None
    last_name: Optional[str] = None
    preferred_name: Optional[str] = None
    status: Optional[str] = None
    status_reason: Optional[str] = None


def staff_row(u: dict) -> dict:
    return {"id": u.get("id"), "name": u.get("name"), "email": u.get("email"), "role": u.get("role", "staff"),
            "title": u.get("title"), "status": u.get("status") or "active",
            "mobile_phone_number": u.get("mobile_phone_number") or "",
            "sms_alerts_enabled": bool(u.get("sms_alerts_enabled")), "has_pin": bool(u.get("pin_hash")),
            "staff_permissions": u.get("staff_permissions") or [], "created_at": u.get("created_at"),
            "must_change_password": bool(u.get("must_change_password")),
            "is_owner": False, **pin_status("staff", u)}


class AccessIn(BaseModel):
    send_email: bool = True


def build(db, get_user, hash_password: Callable, normalize_phone: Callable, owner_email: str, send_email: Callable) -> APIRouter:
    def require_sa(user=Depends(get_user)) -> dict:
        if user.get("role") != "super_admin" and not user.get("card_grant"):
            raise HTTPException(status_code=403, detail="Only a Super Admin can manage accounts")
        return user

    r = APIRouter(prefix="/console", tags=["system-console"], dependencies=[Depends(require_sa)])

    async def audit(actor: dict, kind: str, target_id: str, label: str, action: str, changes: dict) -> None:
        await db[AUDIT].insert_one({"id": str(uuid.uuid4()), "at": now(), "actor": who(actor), "target_kind": kind,
                                    "target_id": target_id, "target_label": label, "action": action,
                                    "changes": changes})

    def diff(before: dict, upd: dict) -> dict:
        return {k: {"from": before.get(k), "to": v} for k, v in upd.items() if before.get(k) != v}

    # ---------- catalog + audit ----------
    @r.get("/meta")
    async def meta():
        return {"roles": ROLES, "user_statuses": USER_STATUSES, "staff_permissions": STAFF_PERMS,
                "partner_permissions": PARTNER_PERMS, "partner_types": PARTNER_TYPES,
                "partner_statuses": PARTNER_STATUSES, "resident_statuses": sorted(RESIDENT_STATUSES)}

    @r.get("/audit")
    async def audit_log(kind: Optional[str] = None, target_id: Optional[str] = None, limit: int = 200):
        flt = {k: v for k, v in {"target_kind": kind, "target_id": target_id}.items() if v}
        rows = await db[AUDIT].find(flt, {"_id": 0}).sort("at", -1).to_list(max(1, min(limit, 1000)))
        return {"entries": rows}

    async def deliver_access(u: dict, temp: str, request: Request, wanted: bool) -> bool:
        if not wanted:
            return False
        origin = (request.headers.get("Origin") or str(request.base_url)).rstrip("/")
        msg_id = await send_email(u["email"], "The Exchange Alliance · Set up your sign-in",  # passwords retired: PIN via emailed code
                                  f"<p>Hi {u.get('name') or ''},</p><p>You have a TEA account for <b>{u['email']}</b>.</p>"
                                  f"<p>Go to <a href='{origin}/login'>{origin}/login</a>, tap <b>Get a code by email</b>, and choose your 6-digit PIN. You can also sign in with Google.</p>")
        return bool(msg_id)

    # ---------- staff users ----------
    async def load_user(uid: str) -> dict:
        u = await db.users.find_one({"id": uid}, {"_id": 0, "password_hash": 0})
        if not u:
            raise HTTPException(status_code=404, detail="User not found")
        return u

    async def active_sa_count(exclude: str) -> int:
        return await db.users.count_documents({"role": "super_admin", "status": {"$ne": "disabled"}, "id": {"$ne": exclude}})

    def clean_perms(perms: List[str]) -> List[str]:
        bad = [p for p in perms if p not in STAFF_PERMS]
        if bad:
            raise HTTPException(status_code=422, detail=f"Unknown permission(s): {', '.join(bad)}")
        return sorted(set(perms))

    def clean_phone(raw: str) -> str:
        raw = (raw or "").strip()
        if not raw:
            return ""
        e164 = normalize_phone(raw)
        if not e164:
            raise HTTPException(status_code=422, detail="Phone must be a valid number (e.g. +15125551234)")
        return e164

    @r.get("/users")
    async def list_users():
        rows = await db.users.find({"role": {"$ne": "partner_user"}}, {"_id": 0, "password_hash": 0}).sort("created_at", 1).to_list(2000)
        return {"users": [{**staff_row(u), "is_owner": (u.get("email") or "").lower() == owner_email}
                          for u in rows]}

    @r.post("/users", status_code=201)
    async def create_user(body: StaffIn, request: Request, user=Depends(require_sa)):
        email = body.email.strip().lower()
        if not body.name.strip() or "@" not in email:
            raise HTTPException(status_code=422, detail="Name and a valid email are required")
        if body.role not in ROLES:
            raise HTTPException(status_code=422, detail=f"Role must be one of {list(ROLES)}")
        if await db.users.find_one({"email": email}, {"_id": 1}):
            raise HTTPException(status_code=409, detail=f"A user with email {email} already exists")
        if not (body.mobile_phone_number or "").strip():
            raise HTTPException(status_code=422, detail="A mobile number is required so we can text their sign-in link")
        doc = {"id": str(uuid.uuid4()), "email": email, "name": body.name.strip(), "role": body.role,
               "title": (body.title or "").strip() or None, "status": "active",
               "mobile_phone_number": clean_phone(body.mobile_phone_number or ""), "sms_alerts_enabled": False,
               "staff_permissions": [], "password_hash": None,  # switches are set only in the Access Matrix
               "must_change_password": False, "created_at": now(), "created_by": who(user)}
        if body.role != "super_admin":  # new people start with no cards until a Super Admin assigns them in SA Controls
            doc.update(card_access={}, visible_cards=[], cards_pending=True)
        await db.users.insert_one(dict(doc))
        await audit(user, "staff", doc["id"], email, "created",
                    {k: {"from": None, "to": doc[k]} for k in ("name", "email", "role", "title", "staff_permissions")})
        sent = await deliver_access(doc, "", request, body.send_email)
        origin = (request.headers.get("Origin") or str(request.base_url)).rstrip("/")
        text_people(db, msg=f"TEA: Hi {doc['name'].split()[0]}, you've been added to The Exchange Alliance. Sign in at {origin}/login with {email}: "
                            f"tap 'Get a code by email' to choose your 6-digit PIN.", category="welcome", trigger="person_added", actor=who(user),
                    related={"kind": "staff", "id": doc["id"]}, user_ids=[doc["id"]])
        from people_sync import sync_partner_logins  # noqa: PLC0415
        await sync_partner_logins(db)  # a Partner-role login also gets its People board record
        return {"user": staff_row(doc), "temporary_password": None, "email_sent": sent, "welcome_text": True}

    @r.patch("/users/{uid}")
    async def edit_user(uid: str, body: StaffPatch, user=Depends(require_sa)):
        cur = await load_user(uid)
        is_owner = (cur.get("email") or "").lower() == owner_email
        upd = {}
        raw = body.model_dump(exclude_unset=True)
        if "name" in raw:
            if not (raw["name"] or "").strip():
                raise HTTPException(status_code=422, detail="Name cannot be empty")
            upd["name"] = raw["name"].strip()
        if "title" in raw:
            upd["title"] = (raw["title"] or "").strip() or None
        if "email" in raw:
            email = (raw["email"] or "").strip().lower()
            if "@" not in email:
                raise HTTPException(status_code=422, detail="A valid email is required")
            if email != cur["email"]:
                if is_owner:
                    raise HTTPException(status_code=403, detail="The primary owner's login email is protected")
                if await db.users.find_one({"email": email, "id": {"$ne": uid}}, {"_id": 1}):
                    raise HTTPException(status_code=409, detail=f"{email} is already in use")
                upd["email"] = email
        if "role" in raw and raw["role"] != cur.get("role"):
            if raw["role"] not in ROLES:
                raise HTTPException(status_code=422, detail=f"Role must be one of {list(ROLES)}")
            if uid == user["id"] or is_owner:
                raise HTTPException(status_code=403, detail="You can't change your own role or the primary owner's role")
            if cur.get("role") == "super_admin" and not await active_sa_count(uid):
                raise HTTPException(status_code=409, detail="Can't demote the last active Super Admin")
            upd["role"] = raw["role"]
        if "status" in raw and raw["status"] != (cur.get("status") or "active"):
            if raw["status"] not in USER_STATUSES:
                raise HTTPException(status_code=422, detail=f"Status must be one of {list(USER_STATUSES)}")
            if raw["status"] == "disabled":
                if uid == user["id"] or is_owner:
                    raise HTTPException(status_code=403, detail="You can't disable your own account or the primary owner")
                if cur.get("role") == "super_admin" and not await active_sa_count(uid):
                    raise HTTPException(status_code=409, detail="Can't disable the last active Super Admin")
            upd["status"] = raw["status"]
        if "mobile_phone_number" in raw:
            upd["mobile_phone_number"] = clean_phone(raw["mobile_phone_number"] or "")
            if not upd["mobile_phone_number"]:
                upd["sms_alerts_enabled"] = False
        if raw.get("sms_alerts_enabled") is not None:
            phone = upd.get("mobile_phone_number", cur.get("mobile_phone_number") or "")
            if raw["sms_alerts_enabled"] and not phone:
                raise HTTPException(status_code=422, detail="Add a mobile number before enabling SMS alerts")
            upd["sms_alerts_enabled"] = bool(raw["sms_alerts_enabled"])
        if raw.get("staff_permissions") is not None and sorted(clean_perms(raw["staff_permissions"])) != sorted(cur.get("staff_permissions") or []):
            raise HTTPException(status_code=410, detail="Access is set in one place only: SA Controls · Access Matrix")
        changes = diff(cur, upd)
        if not changes:
            raise HTTPException(status_code=400, detail="Nothing changed")
        upd["profile_updated_at"] = now()
        await db.users.update_one({"id": uid}, {"$set": upd})
        if "email" in upd:
            await db.login_attempts.delete_one({"email": cur["email"]})
        await audit(user, "staff", uid, upd.get("email", cur["email"]), "updated", changes)
        fresh = await load_user(uid)
        from people_sync import sync_partner_logins  # noqa: PLC0415
        await sync_partner_logins(db)
        return {"user": {**staff_row(fresh), "is_owner": is_owner}}

    @r.post("/users/{uid}/reset-password")
    async def reset_password(uid: str, request: Request, body: AccessIn = AccessIn(), user=Depends(require_sa)):
        cur = await load_user(uid)
        await db.users.update_one({"id": uid}, {"$unset": {"pin_hash": "", "pin_updated_at": ""}})  # passwords retired: reset = new PIN via emailed code
        await audit(user, "staff", uid, cur["email"], "pin_reset", {"pin": {"from": "set", "to": None}})
        origin = request.headers.get("origin") or ""
        sent = bool(body.send_email) and bool(await send_email(cur["email"], "Set your TEA PIN",
            f"<p>Your TEA sign-in was reset.</p><p>Go to <a href='{origin}/login'>{origin}/login</a>, tap <b>Get a code by email</b>, and choose a new 6-digit PIN. You can also sign in with Google.</p>"))
        return {"temporary_password": None, "email_sent": sent}

    @r.delete("/users/{uid}/pin")
    async def clear_pin(uid: str, user=Depends(require_sa)):
        cur = await load_user(uid)
        if not cur.get("pin_hash"):
            raise HTTPException(status_code=409, detail="This user has no PIN set")
        await db.users.update_one({"id": uid}, {"$unset": {"pin_hash": "", "pin_updated_at": ""}})
        await audit(user, "staff", uid, cur["email"], "pin_cleared", {"pin": {"from": "set", "to": None}})
        return {"has_pin": False}

    @r.delete("/users/{uid}")
    async def remove_user(uid: str, user=Depends(require_sa)):
        cur = await load_user(uid)
        if uid == user["id"] or (cur.get("email") or "").lower() == owner_email:
            raise HTTPException(status_code=403, detail="You can't remove your own account or the primary owner")
        if cur.get("role") == "super_admin" and not await active_sa_count(uid):
            raise HTTPException(status_code=409, detail="Can't remove the last active Super Admin")
        await db.users.delete_one({"id": uid})
        cm = await clear_case_manager(db, cur, user)
        await audit(user, "staff", uid, cur["email"], "removed",
                    {**{k: {"from": cur.get(k), "to": None} for k in ("name", "email", "role")},
                     **({"case_manager_cleared_on": {"from": None, "to": f"{cm} resident(s)"}} if cm else {})})
        return {"removed": True, "case_manager_cleared": cm}

    # ---------- partner portal accounts ----------
    async def load_partner(pid: str) -> dict:
        p = await db[PC["partners"]].find_one({"id": pid}, {"_id": 0, "password_hash": 0, "history": 0})
        if not p:
            raise HTTPException(status_code=404, detail="Partner not found")
        return p

    @r.get("/partners")
    async def list_partners():
        rows = await db[PC["partners"]].find({}, {"_id": 0, "password_hash": 0, "history": 0}).sort(
            "created_at", -1).to_list(2000)
        return {"partners": [{**{k: v for k, v in x.items() if k not in ("pin_hash", "pin_enc")}, **pin_status("partner", x)} for x in rows]}

    @r.get("/partners/{pid}")
    async def get_partner(pid: str):
        p = await load_partner(pid)
        return {"partner": p, "permissions": await effective_permissions(db, p)}

    @r.patch("/partners/{pid}")
    async def edit_partner(pid: str, body: PartnerPatch, user=Depends(require_sa)):
        cur = await load_partner(pid)
        raw = body.model_dump(exclude_unset=True)
        perms = raw.pop("permissions", None)
        if perms:
            raise HTTPException(status_code=410, detail="Access is set in one place only: SA Controls · Access Matrix")
        upd = {}
        for k in ("first_name", "last_name", "phone", "organization", "notes"):
            if k in raw:
                upd[k] = (raw[k] or "").strip()
        if not upd.get("first_name", "x") or not upd.get("last_name", "x"):
            raise HTTPException(status_code=422, detail="First and last name cannot be empty")
        if "email" in raw:
            email = (raw["email"] or "").strip().lower()
            if "@" not in email:
                raise HTTPException(status_code=422, detail="A valid email is required")
            if email != cur["email"] and await db[PC["partners"]].find_one({"email": email, "id": {"$ne": pid}}, {"_id": 1}):
                raise HTTPException(status_code=409, detail=f"{email} is already used by another partner")
            upd["email"] = email
        if "type" in raw:
            if raw["type"] not in PARTNER_TYPES:
                raise HTTPException(status_code=422, detail=f"Type must be one of {list(PARTNER_TYPES)}")
            upd["type"] = raw["type"]
        if "status" in raw:
            if raw["status"] not in PARTNER_STATUSES:
                raise HTTPException(status_code=422, detail=f"Status must be one of {list(PARTNER_STATUSES)}")
            upd["status"] = raw["status"]
        changes = diff(cur, upd)
        if perms:
            current = await effective_permissions(db, cur)
            for key, granted in perms.items():
                if key not in PARTNER_PERMS:
                    raise HTTPException(status_code=422, detail=f"Unknown permission key: {key}")
                if granted is None:
                    await db[PC["permissions"]].delete_one({"partner_id": pid, "key": key})
                else:
                    await db[PC["permissions"]].update_one({"partner_id": pid, "key": key}, {"$set": {
                        "granted": bool(granted), "set_by": who(user), "set_at": now()}}, upsert=True)
                changes[f"perm:{key}"] = {"from": current[key]["granted"],
                                          "to": "type default" if granted is None else bool(granted)}
        if not changes:
            raise HTTPException(status_code=400, detail="Nothing changed")
        entry = {"at": now(), "actor": who(user), "from_status": cur.get("status"),
                 "to_status": upd.get("status", cur.get("status")), "note": "System Console edit · " + ", ".join(changes)}
        await db[PC["partners"]].update_one({"id": pid}, {"$set": {**upd, "updated_at": now()}, "$push": {"history": entry}})
        await audit(user, "partner", pid, upd.get("email", cur["email"]), "updated", changes)
        return await get_partner(pid)

    class PartnerNew(BaseModel):
        first_name: str
        last_name: str
        email: str
        phone: str = ""
        organization: str = ""
        type: str
        notes: str = ""

    @r.post("/partners", status_code=201)
    async def create_partner(body: PartnerNew, request: Request, user=Depends(require_sa)):
        """Add a partner from System Console · Accounts: active, PIN setup link issued, and no cards until assigned in SA Controls."""
        email = body.email.strip().lower()
        if not body.first_name.strip() or not body.last_name.strip() or "@" not in email:
            raise HTTPException(status_code=422, detail="First name, last name and a valid email are required")
        if body.type not in PARTNER_TYPES:
            raise HTTPException(status_code=422, detail=f"Type must be one of {list(PARTNER_TYPES)}")
        if await db[PC["partners"]].find_one({"email": email}, {"_id": 1}):
            raise HTTPException(status_code=409, detail="A partner with that email already exists")
        if await db.users.find_one({"email": email, "status": {"$ne": "disabled"}}, {"_id": 1}):
            raise HTTPException(status_code=409, detail="That email belongs to an active staff account · a person can only be in one place (use Move instead)")
        if not body.phone.strip():
            raise HTTPException(status_code=422, detail="A mobile number is required so we can text their sign-in link")
        pid, ts = str(uuid.uuid4()), now()
        doc = {"id": pid, "first_name": body.first_name.strip(), "last_name": body.last_name.strip(), "email": email, "phone": clean_phone(body.phone),
               "type": body.type, "organization": body.organization.strip(), "notes": body.notes.strip(), "status": "active", "invite_sent_at": None,
               "last_login_at": None, "password_hash": None, "created_at": ts, "updated_at": ts, "created_by": who(user),
               "history": [{"at": ts, "actor": who(user), "from_status": None, "to_status": "active", "note": "Added in System Console · no cards until assigned"}]}
        await db[PC["partners"]].insert_one(dict(doc))
        await db.users.update_one({"id": f"par-{pid}"}, {"$set": {"email": f"{pid}@partner.desk", "name": f"{doc['first_name']} {doc['last_name']}", "role": "partner_user",
                                                                 "partner_id": pid, "status": "active", "card_access": {}, "visible_cards": [], "cards_pending": True},
                                                        "$setOnInsert": {"created_at": ts, "password_hash": None, "staff_permissions": []}}, upsert=True)
        await audit(user, "partner", pid, email, "created", {k: {"from": None, "to": doc[k]} for k in ("first_name", "last_name", "email", "type")})
        origin = request.headers.get("Origin") or request.headers.get("Referer") or str(request.base_url)
        base = origin.split("/admin")[0].rstrip("/")
        inv = await make_invite(db, doc, base)
        text_people(db, msg=f"TEA: Hi {doc['first_name']}, you're now a partner with The Exchange Alliance. Set your 6-digit PIN here (link works 72 hours): "
                            f"{inv.get('invite_url')} · then sign in at {base}/partner/login with {email}.", category="welcome", trigger="person_added",
                    actor=who(user), related={"kind": "partner", "id": pid}, partner_ids=[pid])
        return {"partner": {k: v for k, v in doc.items() if k not in ("password_hash", "history")}, "invite_url": inv.get("invite_url"), "welcome_text": True}

    @r.post("/partners/{pid}/reset-access")
    async def partner_reset(pid: str, request: Request, user=Depends(require_sa)):
        p = await load_partner(pid)
        if p["status"] == "inactive":
            raise HTTPException(status_code=409, detail="Activate the partner before sending a PIN setup link")
        origin = request.headers.get("Origin") or request.headers.get("Referer") or str(request.base_url)
        inv = await make_invite(db, p, origin.split("/admin")[0])
        await audit(user, "partner", pid, p["email"], "pin_link_issued", {"set_pin_link": {"from": None, "to": "issued (72h)"}})
        return inv

    # ---------- resident portal accounts ----------
    async def load_resident(rid: str) -> dict:
        res = await db[RC["residents"]].find_one({"id": rid}, {"_id": 0, "history": 0})
        if not res:
            raise HTTPException(status_code=404, detail="Resident not found")
        return res

    @r.get("/residents")
    async def list_residents():
        rows = await db[RC["residents"]].find({}, {"_id": 0, "id": 1, "first_name": 1, "last_name": 1, "resident_leader": 1, "leader_since": 1, "tea_phone": 1,
                                                   "preferred_name": 1, "status": 1, "current_phase": 1, "pin_hash": 1, "pin_set_at": 1, "mobile_phone_last4": 1}
                                              ).sort("last_name", 1).to_list(5000)
        toks = {t["resident_id"]: t async for t in db[RC["portal_tokens"]].find(
            {"revoked_at": None}, {"_id": 0, "resident_id": 1, "created_at": 1, "last_used_at": 1})}
        return {"residents": [{**{k: v for k, v in x.items() if k not in ("pin_hash", "pin_set_at")}, **pin_status("resident", x), "portal_active": x["id"] in toks,
                               "portal_created_at": toks.get(x["id"], {}).get("created_at"),
                               "portal_last_used_at": toks.get(x["id"], {}).get("last_used_at")} for x in rows]}

    @r.patch("/residents/{rid}")
    async def edit_resident(rid: str, body: ResidentPatch, user=Depends(require_sa)):
        cur = await load_resident(rid)
        raw = body.model_dump(exclude_unset=True)
        upd = {}
        for k in ("first_name", "last_name"):
            if k in raw:
                if not (raw[k] or "").strip():
                    raise HTTPException(status_code=422, detail=f"{k.replace('_', ' ')} cannot be empty")
                upd[k] = raw[k].strip()
        if "preferred_name" in raw:
            upd["preferred_name"] = (raw["preferred_name"] or "").strip() or None
        changes = diff(cur, upd)
        new_status = raw.get("status")
        if new_status and new_status != cur.get("status"):
            if not (raw.get("status_reason") or "").strip():
                raise HTTPException(status_code=422, detail="A reason note is required to change resident status")
            if new_status not in RESIDENT_STATUSES:
                raise HTTPException(status_code=422, detail=f"Status must be one of {sorted(RESIDENT_STATUSES)}")
            changes["status"] = {"from": cur.get("status"), "to": new_status, "reason": raw["status_reason"].strip()}
        if not changes:
            raise HTTPException(status_code=400, detail="Nothing changed")
        if upd:
            await log_resident(db, rid, history_entry(user, "profile_edit", None, None,
                                                      "System Console edit · " + ", ".join(upd)),
                               {**upd, "updated_at": now(), "updated_by": who(user)})
        if "status" in changes:
            await apply_status_change(db, rid, new_status, raw["status_reason"].strip(), user, cur)
        await audit(user, "resident", rid, f"{cur['first_name']} {cur['last_name']}", "updated", changes)
        return {"resident": await load_resident(rid)}

    @r.post("/residents/{rid}/portal-link", status_code=201)
    async def mint_link(rid: str, user=Depends(require_sa)):
        cur = await load_resident(rid)
        out = await issue_token(db, rid, who(user))
        await log_resident(db, rid, history_entry(user, "magic_link", None, None, "New portal link minted from System Console"))
        await audit(user, "resident", rid, f"{cur['first_name']} {cur['last_name']}", "portal_link_issued",
                    {"portal_link": {"from": None, "to": "issued (previous links revoked)"}})
        return out

    @r.delete("/residents/{rid}/portal-link")
    async def revoke_link(rid: str, user=Depends(require_sa)):
        cur = await load_resident(rid)
        res = await db[RC["portal_tokens"]].update_many({"resident_id": rid, "revoked_at": None},
                                                        {"$set": {"revoked_at": now(), "revoked_by": who(user)}})
        if not res.modified_count:
            raise HTTPException(status_code=409, detail="No active portal link to revoke")
        await audit(user, "resident", rid, f"{cur['first_name']} {cur['last_name']}", "portal_link_revoked",
                    {"portal_link": {"from": "active", "to": "revoked"}})
        return {"revoked": res.modified_count}

    return r
