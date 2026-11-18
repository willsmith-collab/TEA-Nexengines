"""Move people between account types: staff ↔ partner ↔ resident. A person lives in one place: the old record is retired (kept, linked, archived).
Super admins, or roles given 'move_people'. Staff/partners get a temporary password, residents a 6-digit PACT Life Pass PIN + mobile."""
from datetime import datetime, timezone
from typing import Literal, Optional
import uuid

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel

from resident_engine.access import has
from resident_engine.common import decrypt, encrypt
from resident_engine.lifepass_pin import e164, phone_hash

Kind = Literal["staff", "partner", "resident"]
FromKind = Literal["staff", "partner", "resident", "contract_vendor"]
COLL = {"staff": "users", "partner": "par_partners", "resident": "re_residents", "contract_vendor": "cv_vendors"}


class MoveIn(BaseModel):
    from_kind: FromKind
    from_id: str
    to_kind: Kind
    email: Optional[str] = None
    phone: Optional[str] = None
    temp_password: Optional[str] = None
    pin: Optional[str] = None
    role_id: Optional[str] = None
    partner_type: Optional[str] = None


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _person(kind: str, d: dict) -> dict:
    if kind == "staff":
        first, _, last = (d.get("name") or "").partition(" ")
        return {"first_name": first, "last_name": last, "email": d.get("email"), "phone": d.get("mobile_phone_number") or ""}
    if kind == "contract_vendor":
        first, _, last = (d.get("name") or d.get("company") or "").partition(" ")
        return {"first_name": first, "last_name": last, "email": d.get("email") or "", "phone": decrypt(d["mobile_phone_enc"]) if d.get("mobile_phone_enc") else ""}
    phone = d.get("phone") or (decrypt(d["mobile_phone_enc"]) if d.get("mobile_phone_enc") else "")
    return {"first_name": d.get("first_name") or "", "last_name": d.get("last_name") or "", "email": d.get("email"), "phone": phone or ""}


ACTIVE = {"staff": {"status": {"$nin": ["disabled"]}}, "partner": {"status": {"$nin": ["inactive"]}}, "resident": {"status": {"$ne": "archived"}},
          "contract_vendor": {"status": {"$ne": "inactive"}}}


async def retire(db, kind: str, pid: str, note: str, by: dict) -> None:
    """Take a staff, partner or contract-vendor record out of its group (archived, linked records kept)."""
    ts = _now()
    mark = {"moved_out_at": ts, "moved_out_note": note}
    if kind == "staff":
        await db.users.update_one({"id": pid}, {"$set": {"status": "disabled", **mark}})
    elif kind == "partner":
        await db.par_partners.update_one({"id": pid}, {"$set": {"status": "inactive", "updated_at": ts, **mark}})
        await db.users.update_many({"partner_id": pid, "role": "partner_user"}, {"$set": {"status": "disabled"}})
    elif kind == "contract_vendor":
        await db.cv_vendors.update_one({"id": pid}, {"$set": {"status": "inactive", "updated_at": ts, **mark}})
        await db.users.update_one({"id": f"cv-{pid}"}, {"$set": {"status": "disabled"}})
        await db.cv_sessions.update_many({"vendor_id": pid, "revoked_at": None}, {"$set": {"revoked_at": ts}})
    else:
        raise HTTPException(status_code=422, detail="Residents leave through Archive")
    await db.doc_requests.update_many({"person_type": kind, "person_id": pid, "status": "pending"},
                                      {"$set": {"status": "voided", "voided_at": ts, "void_reason": note}})
    await db.people_log.insert_one({"id": str(uuid.uuid4()), "kind": kind, "person_id": pid, "action": "archived", "reason": note, "by": by, "at": ts})


async def retire_past_moves(db) -> int:
    """One-time catch-up: moves made while both records stayed active now retire the old staff/partner record."""
    n = 0
    async for a in db.sys_audit.find({"action": "person_moved", "source_retired_at": {"$exists": False}}, {"_id": 0}):
        src, dst = a["from"], a["to"]
        ok = src["kind"] in ("staff", "partner") and await db[COLL[dst["kind"]]].find_one({"id": dst["id"], **ACTIVE[dst["kind"]]}, {"_id": 1})
        old = ok and await db[COLL[src["kind"]]].find_one({"id": src["id"], **ACTIVE[src["kind"]]}, {"_id": 0, "role": 1})
        if old and old.get("role") != "super_admin":
            await retire(db, src["kind"], src["id"], f"Moved to {dst['kind']}", {"id": None, "name": "System", "email": None})
            n += 1
        await db.sys_audit.update_one({"action": "person_moved", "at": a["at"], "from.id": src["id"]}, {"$set": {"source_retired_at": _now()}})
    return n


def build(db, get_user, hash_password) -> APIRouter:
    r = APIRouter(prefix="/people", tags=["people-moves"])

    def _need(user):
        if not has(user, "move_people"):
            raise HTTPException(status_code=403, detail="Only a super admin or a role with 'Move people' can do this")

    async def _get(kind: str, pid: str) -> dict:
        d = await db[COLL[kind]].find_one({"id": pid}, {"_id": 0})
        if not d:
            raise HTTPException(status_code=404, detail="Person not found")
        return d

    async def _group(kind: str, d: dict) -> list:
        """The source plus every record linked to it, following links of links."""
        seen, todo = {(kind, d["id"])}, list(d.get("linked_accounts") or [])
        while todo:
            ln = todo.pop()
            if (ln["kind"], ln["id"]) in seen:
                continue
            seen.add((ln["kind"], ln["id"]))
            x = await db[COLL[ln["kind"]]].find_one({"id": ln["id"]}, {"_id": 0, "linked_accounts": 1})
            todo += (x or {}).get("linked_accounts") or []
        return [{"kind": k, "id": i} for k, i in seen]

    @r.get("/move-options")
    async def options(user=Depends(get_user)):
        _need(user)
        from partner_engine.common import TYPES  # noqa: PLC0415
        return {"roles": await db.sys_roles.find({}, {"_id": 0, "id": 1, "title": 1, "audience": 1}).to_list(200), "partner_types": list(TYPES)}

    @r.get("/{kind}/{pid}/links")
    async def links(kind: FromKind, pid: str, user=Depends(get_user)):
        _need(user)
        d = await _get(kind, pid)
        out = []
        for ln in d.get("linked_accounts") or []:
            x = await db[COLL[ln["kind"]]].find_one({"id": ln["id"]}, {"_id": 0, "id": 1, "name": 1, "first_name": 1, "last_name": 1, "status": 1})
            if x:
                out.append({"kind": ln["kind"], "id": x["id"], "status": x.get("status"), "name": x.get("name") or f"{x.get('first_name', '')} {x.get('last_name', '')}".strip()})
        return {"person": _person(kind, d), "links": out}

    @r.post("/move", status_code=201)
    async def move(body: MoveIn, user=Depends(get_user)):
        _need(user)
        if body.from_kind == body.to_kind:
            raise HTTPException(status_code=422, detail="Pick a different type to move them to")
        src = await _get(body.from_kind, body.from_id)
        if body.from_kind == "resident" and src.get("status") != "archived":
            raise HTTPException(status_code=409, detail="Archive them as a resident first (that settles their funds and bed), then move them")
        if body.from_kind == "staff" and src.get("role") == "super_admin":
            raise HTTPException(status_code=403, detail="Super Admins can't be moved out of Staff")
        group = await _group(body.from_kind, src)
        for ln in group:
            if ln["kind"] == body.to_kind and await db[COLL[ln["kind"]]].find_one({"id": ln["id"], **ACTIVE[ln["kind"]]}, {"_id": 1}):
                raise HTTPException(status_code=409, detail=f"They already have an active linked {body.to_kind} record")
        p = _person(body.from_kind, src)
        email = (body.email or p["email"] or "").strip().lower()
        name = f"{p['first_name']} {p['last_name']}".strip()
        nid, ts, by = str(uuid.uuid4()), _now(), {"id": user.get("id"), "name": user.get("name"), "email": user.get("email")}
        link_back = group
        if body.to_kind in ("staff", "partner"):
            if "@" not in email:
                raise HTTPException(status_code=422, detail="An email is needed to sign in")
        if body.to_kind == "staff":
            if await db.users.find_one({"email": email}):
                raise HTTPException(status_code=409, detail="A staff account with that email already exists")
            role = body.role_id and await db.sys_roles.find_one({"id": body.role_id, "audience": "staff"}, {"_id": 1})
            if body.role_id and not role:
                raise HTTPException(status_code=404, detail="Staff role not found")
            await db.users.insert_one({"id": nid, "email": email, "name": name or email, "role": "staff", "status": "active",
                                       "password_hash": None,
                                       "staff_permissions": [], **({"role_id": body.role_id} if body.role_id else {}),
                                       "mobile_phone_number": p["phone"] or None, "linked_accounts": link_back, "created_at": ts, "created_by": by})
        elif body.to_kind == "partner":
            from partner_engine.common import TYPES  # noqa: PLC0415
            if body.partner_type not in TYPES:
                raise HTTPException(status_code=422, detail="Pick a partner type")
            if await db.par_partners.find_one({"email": email}):
                raise HTTPException(status_code=409, detail="A partner with that email already exists")
            if body.role_id and not await db.sys_roles.find_one({"id": body.role_id, "audience": "partner"}, {"_id": 1}):
                raise HTTPException(status_code=404, detail="Partner role not found")
            await db.par_partners.insert_one({"id": nid, "first_name": p["first_name"], "last_name": p["last_name"], "email": email, "phone": p["phone"],
                                              "type": body.partner_type, "organization": "", "notes": "", "status": "active",
                                              "password_hash": None, "invite_sent_at": None, "last_login_at": None,
                                              **({"role_id": body.role_id} if body.role_id else {}), "linked_accounts": link_back,
                                              "history": [{"at": ts, "by": by, "from": None, "to": "active", "note": f"Moved from {body.from_kind}"}],
                                              "created_by": by, "created_at": ts, "updated_at": ts})
        else:
            if not ((body.pin or "").isdigit() and len(body.pin) == 6):
                raise HTTPException(status_code=422, detail="PACT Life Pass PIN must be exactly 6 digits")
            ph = e164(body.phone or p["phone"] or "")
            h = phone_hash(ph)
            if await db.re_residents.find_one({"mobile_phone_hash": h, "status": "active"}, {"_id": 1}):
                raise HTTPException(status_code=409, detail="Another active resident already uses this phone number")
            await db.re_residents.insert_one({"id": nid, "first_name": p["first_name"], "last_name": p["last_name"], "preferred_name": None, "email": email or None,
                                              "status": "active", "current_phase": "I", "intake_date": ts[:10], "housing": {}, "intake_status": "not_started",
                                              "pin_hash": hash_password(body.pin), "pin_enc": encrypt(body.pin), "pin_set_at": ts, "pin_set_by": by,
                                              "mobile_phone_enc": encrypt(ph), "mobile_phone_hash": h, "mobile_phone_last4": ph[-4:],
                                              "linked_accounts": link_back, "created_by": by, "created_at": ts, "updated_at": ts,
                                              "history": [{"at": ts, "by": by, "from": None, "to": "active", "note": f"Moved from {body.from_kind}"}]})
        for ln in group:  # everyone in the linked group points at the new record too
            await db[COLL[ln["kind"]]].update_one({"id": ln["id"]}, {"$addToSet": {"linked_accounts": {"kind": body.to_kind, "id": nid}}})
        if body.from_kind != "resident":  # one place at a time: the old record leaves its group
            await retire(db, body.from_kind, body.from_id, f"Moved to {body.to_kind}", by)
        await db.sys_audit.insert_one({"id": str(uuid.uuid4()), "action": "person_moved", "from": {"kind": body.from_kind, "id": body.from_id},
                                       "to": {"kind": body.to_kind, "id": nid}, "by": by, "at": ts, "source_retired_at": ts})
        return {"kind": body.to_kind, "id": nid, "name": name}

    return r
