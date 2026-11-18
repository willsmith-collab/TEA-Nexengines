"""Access matrix API (SA Controls): per-person See/Edit per card, copy from person/role, save as role, migration report, audit."""
import re
import uuid
from typing import Dict, Literal, Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel

import card_access as ca
from roles import COLL as ROLES, DEFAULT_PARTNER_CARDS, apply_partner_desk, apply_staff_role, leader_desk_user, legacy_staff, partner_desk_user, resolve_access, vendor_access, vendor_desk_user

Kind = Literal["staff", "partner", "vendor", "leader"]


class LeaderIn(BaseModel):
    on: bool

MIG = "card_access_v1"
ENGINE_LABEL = {"all_engines": "Platform / Desk", "system_console": "Platform / Desk · System Console"}


class AccessIn(BaseModel):
    card_access: Dict[str, Literal["view", "edit"]]
    actions: Optional[list[str]] = None  # the action switches (formerly Staff Access / partner portal permissions); None = leave as is


class SaveRoleIn(BaseModel):
    title: str
    audience: Literal["staff", "partner"]
    card_access: Dict[str, Literal["view", "edit"]]
    permissions: list[str] = []


def _who(u: dict) -> dict:
    return {"id": u.get("id"), "name": u.get("name") or u.get("email"), "email": u.get("email")}


async def leader_target(db, rid: str) -> tuple:
    """The rl- desk account behind a Resident Leader, for Preview As / Login As."""
    x = await db.re_residents.find_one({"id": rid}, {"_id": 0})
    if not x or not x.get("resident_leader"):
        raise HTTPException(status_code=404, detail="Resident Leader not found")
    if x.get("status") != "active":
        raise HTTPException(status_code=422, detail="This Resident Leader isn't active, so their desk is off")
    u = await leader_desk_user(db, x)
    return u, f"{x.get('preferred_name') or x.get('first_name', '')} {x.get('last_name', '')}".strip()


async def _staff_people(db) -> list:
    return [{"kind": "staff", "id": u["id"], "name": u.get("name") or u.get("email"), "email": u.get("email"), "role": u.get("role"),
             "is_super_admin": u.get("role") == "super_admin", "role_id": u.get("role_id")}
            async for u in db.users.find({"role": {"$ne": "partner_user"}, "status": {"$ne": "disabled"}}, {"_id": 0, "id": 1, "name": 1, "email": 1, "role": 1, "role_id": 1}).sort("name", 1)]


async def _partner_people(db) -> list:
    return [{"kind": "partner", "id": p["id"], "name": f"{p.get('first_name', '')} {p.get('last_name', '')}".strip(), "email": p.get("email"),
             "type": p.get("type"), "status": p.get("status"), "role_id": p.get("role_id")}
            async for p in db.par_partners.find({"status": {"$nin": ["voided", "archived"]}}, {"_id": 0, "id": 1, "first_name": 1, "last_name": 1, "email": 1, "type": 1, "status": 1, "role_id": 1}).sort("first_name", 1)]


def _res_name(x: dict) -> str:
    return f"{x.get('preferred_name') or x.get('first_name', '')} {x.get('last_name', '')}".strip()


async def _leader_people(db) -> list:
    return [{"kind": "leader", "id": x["id"], "name": _res_name(x), "status": x.get("status"), "type": "resident_leader"}
            async for x in db.re_residents.find({"resident_leader": True}, {"_id": 0, "id": 1, "first_name": 1, "last_name": 1, "preferred_name": 1, "status": 1}).sort("last_name", 1)]


async def _vendor_people(db) -> list:
    return [{"kind": "vendor", "id": v["id"], "name": v.get("name") or v.get("company"), "company": v.get("company"), "status": v.get("status"), "type": "contract_vendor"}
            async for v in db.cv_vendors.find({}, {"_id": 0, "id": 1, "name": 1, "company": 1, "status": 1}).sort("name", 1)]


async def _effective(db, kind: str, pid: str) -> tuple:
    """(desk user doc, effective user with card_access, partner/vendor doc or None)."""
    if kind == "leader":
        x = await db.re_residents.find_one({"id": pid}, {"_id": 0, "id": 1, "first_name": 1, "last_name": 1, "preferred_name": 1, "status": 1, "resident_leader": 1})
        if not x:
            raise HTTPException(status_code=404, detail="Resident not found")
        u = await db.users.find_one({"id": f"rl-{pid}"}, {"_id": 0, "password_hash": 0}) or {"id": f"rl-{pid}", "role": "partner_user", "resident_leader_id": pid}
        return u, {**u, "card_access": vendor_access(u), "partner_name": _res_name(x)}, x
    if kind == "vendor":
        v = await db.cv_vendors.find_one({"id": pid}, {"_id": 0, "pin_hash": 0})
        if not v:
            raise HTTPException(status_code=404, detail="Vendor not found")
        u = await db.users.find_one({"id": f"cv-{pid}"}, {"_id": 0, "password_hash": 0}) or {"id": f"cv-{pid}", "role": "partner_user", "vendor_id": pid}
        return u, {**u, "card_access": vendor_access(u), "partner_name": v.get("name") or v.get("company")}, v
    if kind == "staff":
        u = await db.users.find_one({"id": pid, "role": {"$ne": "partner_user"}}, {"_id": 0, "password_hash": 0, "pin_hash": 0})
        if not u:
            raise HTTPException(status_code=404, detail="Staff member not found")
        return u, await apply_staff_role(db, u), None
    p = await db.par_partners.find_one({"id": pid}, {"_id": 0})
    if not p:
        raise HTTPException(status_code=404, detail="Partner not found")
    u = await db.users.find_one({"id": f"par-{pid}"}, {"_id": 0, "password_hash": 0}) or {"id": f"par-{pid}", "role": "partner_user", "partner_id": pid}
    if p.get("status") != "active":
        role = p.get("role_id") and await db[ROLES].find_one({"id": p["role_id"]}, {"_id": 0})
        eff = {**u, **(await resolve_access(db, u, role, role.get("cards") if role else DEFAULT_PARTNER_CARDS, set(), partner=True))}
        return u, eff, p
    return u, await apply_partner_desk(db, {**u, "partner_id": pid}), p


async def run_migration(db) -> None:
    """Once: store each person's card_access from what they see today (Edit where a matching action permission exists, otherwise read-only)."""
    raw = getattr(db, "_raw", db)
    if await raw.sys_migrations.find_one({"key": MIG}):
        return
    card_ids = [c["id"] for c in await ca.all_cards(raw)]
    rows = []
    async for u in raw.users.find({"role": {"$nin": ["super_admin"]}, "card_access": {"$exists": False}}, {"_id": 0, "password_hash": 0, "pin_hash": 0}):
        try:
            if u.get("role") == "partner_user":
                eff = await apply_partner_desk(raw, u)
                old = eff.get("visible_cards")
            else:
                role = u.get("role_id") and await raw[ROLES].find_one({"id": u["role_id"], "audience": "staff"}, {"_id": 0})
                leg = legacy_staff(u, role)
                old = leg.get("visible_cards")
                eff = {**leg, "card_access": ca.derive(old, set(leg.get("staff_permissions") or []), card_ids)}
        except HTTPException:
            continue  # inactive partner desk account: resolved on their next sign-in
        access = eff["card_access"]
        await raw.users.update_one({"id": u["id"]}, {"$set": {"card_access": access, "visible_cards": sorted(access),
                                                               "card_access_updated": {"by": {"id": None, "name": "System migration"}, "at": ca.now()}}})
        old_list = card_ids if old is None else old
        rows.append({"user_id": u["id"], "name": u.get("name") or u.get("email"), "kind": "partner" if u.get("role") == "partner_user" else "staff",
                     "old_visible": "all cards" if old is None else sorted(old), "edit": sorted(c for c, v in access.items() if v == "edit"),
                     "view": sorted(c for c, v in access.items() if v == "view"),
                     "lost": sorted(set(old_list) - set(access) - ca.SA_ONLY if u.get("role") == "partner_user" else set(old_list) - set(access))})
    await raw.sys_migrations.insert_one({"key": MIG, "at": ca.now(), "rows": rows})


ONE_SOURCE = "access_one_source_v1"


async def run_one_source(db) -> None:
    """Once: the Access Matrix becomes the only place access is set. Role-granted action switches and cards are copied onto each
    staff member so nobody loses anything; from now on a role only quick-fills the matrix."""
    raw = getattr(db, "_raw", db)
    if await raw.sys_migrations.find_one({"key": ONE_SOURCE}):
        return
    rows = []
    async for u in raw.users.find({"role": {"$nin": ["super_admin", "partner_user", "resident"]}, "role_id": {"$exists": True, "$ne": None}}, {"_id": 0, "password_hash": 0, "pin_hash": 0}):
        role = await raw[ROLES].find_one({"id": u["role_id"], "audience": "staff"}, {"_id": 0})
        if not role:
            continue
        perms = sorted(set(u.get("staff_permissions") or []) | set(role.get("permissions") or []))
        upd = {"staff_permissions": perms}
        if u.get("card_access") is None:
            eff = await apply_staff_role(raw, u)
            upd.update(card_access=eff.get("card_access") or {}, visible_cards=sorted(eff.get("card_access") or {}))
        await raw.users.update_one({"id": u["id"]}, {"$set": upd})
        rows.append({"user_id": u["id"], "name": u.get("name"), "added_actions": sorted(set(perms) - set(u.get("staff_permissions") or []))})
    await raw.sys_migrations.insert_one({"key": ONE_SOURCE, "at": ca.now(), "rows": rows})


def build(db, get_user) -> APIRouter:
    r = APIRouter(prefix="/access", tags=["access-matrix"])

    def sa(user: dict) -> None:
        if user.get("role") != "super_admin":
            raise HTTPException(status_code=403, detail="Only a Super Admin can open the Access matrix")

    @r.get("/catalog")
    async def catalog(user=Depends(get_user)):
        sa(user)
        sch = await getattr(db, "_raw", db).nex_os_schema.find_one({"version": 1}, {"_id": 0, "verticals.id": 1, "verticals.label": 1}, sort=[("updated_at", -1)]) or {}
        cards = await ca.all_cards(db)
        engines = []
        for v in [*(sch.get("verticals") or []), {"id": "system_console", "label": "System Console"}]:
            items = [{**c, "sections": ca.CARD_SECTIONS.get(c["id"]) or ([c["description"]] if c["description"] else []), "sa_only": c["id"] in ca.SA_ONLY}
                     for c in cards if c["vertical_id"] == v["id"]]
            if items:
                engines.append({"id": v["id"], "label": ENGINE_LABEL.get(v["id"]) or v["label"].title(), "cards": items})
        from partner_engine.common import PERMISSIONS as PPERMS  # noqa: PLC0415
        from resident_engine.access import STAFF_PERMS  # noqa: PLC0415
        actions = {"staff": [{"key": k, "label": v, "card": ca.STAFF_ACTION_HOME.get(k, "cap_00")} for k, v in STAFF_PERMS.items()],
                   "partner": [{"key": k, "label": v, "card": ca.PARTNER_ACTION_HOME.get(k, "cap_00")} for k, v in PPERMS.items()]}
        return {"engines": engines, "actions": actions, "perm_cards": {"staff": ca.STAFF_PERM_CARDS, "staff_view": ca.STAFF_PERM_VIEW, "partner": ca.PARTNER_PERM_CARDS},
                "sa_only": sorted(ca.SA_ONLY)}

    @r.get("/people")
    async def people(user=Depends(get_user)):
        sa(user)
        return {"staff": await _staff_people(db), "partners": await _partner_people(db), "vendors": await _vendor_people(db), "leaders": await _leader_people(db),
                "roles": await db[ROLES].find({}, {"_id": 0, "id": 1, "title": 1, "audience": 1, "card_access": 1, "cards": 1, "permissions": 1}).sort("title", 1).to_list(200)}

    async def _actions(kind: str, u: dict, p: Optional[dict]) -> Optional[list]:
        """The action switches this person holds today (staff and leaders: staff_permissions; partners: effective portal permissions)."""
        if kind == "partner":
            from partner_engine.common import effective_permissions  # noqa: PLC0415
            return sorted(k for k, v in (await effective_permissions(db, p)).items() if v["granted"])
        if kind == "vendor":
            return None
        return sorted(u.get("staff_permissions") or [])

    async def _save_actions(kind: str, u: dict, p: Optional[dict], want: list, by: dict) -> list:
        from partner_engine.common import PERMISSIONS as PPERMS, effective_permissions  # noqa: PLC0415
        from resident_engine.access import STAFF_PERMS  # noqa: PLC0415
        if kind == "vendor":
            return []
        if kind == "partner":
            cur = await effective_permissions(db, p)
            want_s, out = set(want) & set(PPERMS), []
            for k, v in cur.items():
                on = k in want_s
                if on == v["granted"]:
                    continue
                await db.par_permissions.update_one({"partner_id": p["id"], "key": k}, {"$set": {"granted": on, "set_by": by, "set_at": ca.now()}}, upsert=True)
                out.append((f"action:{k}", "on" if v["granted"] else "off", "on" if on else "off"))
            return out
        old_s, new_s = set(u.get("staff_permissions") or []), set(want) & set(STAFF_PERMS)
        if old_s != new_s:
            await db.users.update_one({"id": u["id"]}, {"$set": {"staff_permissions": sorted(new_s)}})
        return [(f"action:{k}", "on" if k in old_s else "off", "on" if k in new_s else "off") for k in sorted(old_s ^ new_s)]

    @r.get("/person/{kind}/{pid}")
    async def person(kind: Kind, pid: str, user=Depends(get_user)):
        sa(user)
        u, eff, p = await _effective(db, kind, pid)
        is_sa = u.get("role") == "super_admin"
        return {"kind": kind, "id": pid, "actions": None if is_sa else await _actions(kind, u, p),
                "name": (eff.get("partner_name") or u.get("name")) if kind != "staff" else u.get("name"),
                "is_super_admin": is_sa, "card_access": None if is_sa else eff.get("card_access") or {},
                "source": "own" if u.get("card_access") is not None else "role/derived", "last_changed": u.get("card_access_updated"),
                "partner_type": (p or {}).get("type"), "partner_status": (p or {}).get("status")}

    @r.put("/person/{kind}/{pid}")
    async def save(kind: Kind, pid: str, body: AccessIn, user=Depends(get_user)):
        sa(user)
        u, eff, p = await _effective(db, kind, pid)
        if u.get("role") == "super_admin":
            raise HTTPException(status_code=422, detail="Super admins always keep full access, so their matrix can't be changed")
        valid = {c["id"] for c in await ca.all_cards(db)}
        new = ca.clean(body.card_access, valid, kind != "staff")
        old = eff.get("card_access") or {}
        if kind == "leader":
            if not p.get("resident_leader"):
                raise HTTPException(status_code=422, detail="Make this resident a Resident Leader first")
            u = await leader_desk_user(db, p)
        elif kind == "vendor":
            u = await vendor_desk_user(db, p)
        elif kind == "partner" and p.get("status") == "active":
            u = await partner_desk_user(db, p)
        elif kind == "partner":
            await db.users.update_one({"id": u["id"]}, {"$set": {"role": "partner_user", "partner_id": pid, "email": f"{pid}@partner.desk",
                                                                  "name": f"{p.get('first_name', '')} {p.get('last_name', '')}".strip(), "status": p.get("status") or "pending"},
                                                         "$setOnInsert": {"created_at": ca.now(), "password_hash": None, "staff_permissions": []}}, upsert=True)
        stamp = {"by": _who(user), "at": ca.now()}
        await db.users.update_one({"id": u["id"]}, {"$set": {"card_access": new, "visible_cards": sorted(new), "card_access_updated": stamp}, "$unset": {"cards_pending": ""}})
        changes = [(c, old.get(c), new.get(c)) for c in sorted(set(old) | set(new)) if old.get(c) != new.get(c)]
        if body.actions is not None:
            changes += await _save_actions(kind, u, p, body.actions, stamp["by"])
        label = eff.get("partner_name") or u.get("name") or pid
        for c, a, b in changes:
            await db.sys_console_audit.insert_one({"id": str(uuid.uuid4()), "at": stamp["at"], "actor": stamp["by"], "target_kind": f"{kind}_card_access",
                                                   "target_id": pid, "target_label": label, "action": "card_access_changed",
                                                   "changes": {"card": c, "from": a or "none", "to": b or "none"}})
        return {"ok": True, "changed": len(changes), "card_access": new, "last_changed": stamp, "actions": await _actions(kind, await db.users.find_one({"id": u["id"]}, {"_id": 0}) or u, p)}

    @r.post("/roles", status_code=201)
    async def save_role(body: SaveRoleIn, user=Depends(get_user)):
        sa(user)
        title = body.title.strip()
        if not title:
            raise HTTPException(status_code=422, detail="Give the role a title")
        if await db[ROLES].find_one({"title": {"$regex": f"^{re.escape(title)}$", "$options": "i"}, "audience": body.audience}):
            raise HTTPException(status_code=409, detail="A role with that title already exists")
        access = ca.clean(body.card_access, {c["id"] for c in await ca.all_cards(db)}, body.audience == "partner")
        doc = {"id": str(uuid.uuid4()), "title": title, "audience": body.audience, "description": "Saved from the Access matrix", "permissions": sorted(set(body.permissions)),
               "cards": sorted(access), "card_access": access, "created_by": {"id": user.get("id"), "name": user.get("name")}, "created_at": ca.now(), "updated_at": ca.now()}
        await db[ROLES].insert_one(dict(doc))
        await db.sys_console_audit.insert_one({"id": str(uuid.uuid4()), "at": ca.now(), "actor": _who(user), "target_kind": "role", "target_id": doc["id"],
                                               "target_label": title, "action": "role_saved_from_access_matrix", "changes": {"cards": len(access)}})
        return doc

    @r.put("/leader/{rid}")
    async def set_leader(rid: str, body: LeaderIn, user=Depends(get_user)):
        """Elevate a resident to Resident Leader (or step them back). Same phone + PIN; they start with no cards."""
        sa(user)
        x = await db.re_residents.find_one({"id": rid}, {"_id": 0, "pin_enc": 0})
        if not x:
            raise HTTPException(status_code=404, detail="Resident not found")
        stamp = {"by": _who(user), "at": ca.now()}
        if body.on:
            await db.re_residents.update_one({"id": rid}, {"$set": {"resident_leader": True, "leader_since": stamp["at"], "leader_by": stamp["by"]}})
        else:
            await db.re_residents.update_one({"id": rid}, {"$set": {"resident_leader": False}, "$unset": {"leader_since": "", "leader_by": ""}})
        await leader_desk_user(db, {**x, "resident_leader": body.on})
        if not body.on:  # stepping back wipes their cards, so a later re-elevation starts with none
            await db.users.update_one({"id": f"rl-{rid}"}, {"$unset": {"card_access": "", "visible_cards": "", "card_access_updated": ""}})
        await db.sys_console_audit.insert_one({"id": str(uuid.uuid4()), "at": stamp["at"], "actor": stamp["by"], "target_kind": "resident", "target_id": rid,
                                               "target_label": _res_name(x), "action": "resident_leader_on" if body.on else "resident_leader_off", "changes": {"resident_leader": body.on}})
        return {"id": rid, "resident_leader": body.on, "leader_since": stamp["at"] if body.on else None}

    @r.post("/preview/{kind}/{pid}")
    async def preview(kind: Literal["staff", "partner", "leader"], pid: str, user=Depends(get_user)):
        """A read-only, 1-hour desk token for seeing the platform exactly as this staff member, partner or Resident Leader does. The super admin stays signed in as themselves."""
        from datetime import timedelta  # noqa: PLC0415
        from server import create_access_token  # noqa: PLC0415
        sa(user)
        if kind == "leader":
            u, label = await leader_target(db, pid)
        elif kind == "partner":
            p = await db.par_partners.find_one({"id": pid}, {"_id": 0, "pin_hash": 0})
            if not p:
                raise HTTPException(status_code=404, detail="Partner not found")
            u = await partner_desk_user(db, p)
            label = f"{p.get('first_name', '')} {p.get('last_name', '')}".strip()
        else:
            u = await db.users.find_one({"id": pid, "role": {"$ne": "partner_user"}}, {"_id": 0, "password_hash": 0})
            if not u:
                raise HTTPException(status_code=404, detail="Staff member not found")
            label = u.get("name") or u.get("email")
        if u.get("status") == "disabled":
            raise HTTPException(status_code=422, detail="This account is disabled, so there is nothing to preview")
        await db.sys_console_audit.insert_one({"id": str(uuid.uuid4()), "at": ca.now(), "actor": _who(user), "target_kind": kind, "target_id": pid,
                                               "target_label": label, "action": "preview_as", "changes": {"read_only": True}})
        return {"token": create_access_token(u["id"], u["email"], extra={"ro": True, "preview_by": user["id"]}, ttl=timedelta(hours=1)), "name": label}

    @r.put("/tea-phone/{rid}")
    async def tea_phone(rid: str, body: LeaderIn, user=Depends(get_user)):
        """Mark a resident as carrying one of TEA's phones (a tag on the resident list)."""
        sa(user)
        x = await db.re_residents.find_one({"id": rid}, {"_id": 0, "id": 1, "first_name": 1, "last_name": 1, "preferred_name": 1})
        if not x:
            raise HTTPException(status_code=404, detail="Resident not found")
        stamp = {"by": _who(user), "at": ca.now()}
        await db.re_residents.update_one({"id": rid}, {"$set": {"tea_phone": body.on, "tea_phone_updated": stamp}})
        await db.sys_console_audit.insert_one({"id": str(uuid.uuid4()), "at": stamp["at"], "actor": stamp["by"], "target_kind": "resident", "target_id": rid,
                                               "target_label": _res_name(x), "action": "tea_phone_on" if body.on else "tea_phone_off", "changes": {"tea_phone": body.on}})
        return {"id": rid, "tea_phone": body.on}

    @r.get("/migration")
    async def migration(user=Depends(get_user)):
        sa(user)
        return await db.sys_migrations.find_one({"key": MIG}, {"_id": 0}) or {"rows": []}

    @r.get("/me")
    async def me(user=Depends(get_user)):
        if user.get("role") == "partner_user":
            raise HTTPException(status_code=403, detail="Not available for partner accounts")
        return {"is_super_admin": user.get("role") == "super_admin", "card_access": user.get("card_access"),
                "cards": {c["id"]: c["label"] for c in await ca.all_cards(db)}}

    @r.get("/denied")
    async def denied(user=Depends(get_user)):
        sa(user)
        return {"rows": await db.sys_console_audit.find({"action": "card_access_denied"}, {"_id": 0}).sort("at", -1).to_list(50)}

    return r
