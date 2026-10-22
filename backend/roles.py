"""Custom roles (Super Admin): create a role with a title, give it permissions (and, for staff, which desktop cards they see), assign people.
Staff roles add to the user's permissions and decide which cards they see; partner roles replace the partner-type defaults."""
from datetime import datetime, timezone
from typing import List, Literal, Optional
import re
import uuid

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel

COLL = "sys_roles"


class RoleIn(BaseModel):
    title: str
    audience: Literal["staff", "partner"] = "staff"
    description: str = ""
    permissions: List[str] = []
    cards: Optional[List[str]] = None  # None = sees every card


class RolePatch(BaseModel):
    title: Optional[str] = None
    description: Optional[str] = None
    permissions: Optional[List[str]] = None
    cards: Optional[List[str]] = None
    all_cards: Optional[bool] = None


class AssignIn(BaseModel):
    member_ids: List[str]


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _catalog() -> dict:
    from partner_engine.common import PERMISSIONS  # noqa: PLC0415
    from resident_engine.access import STAFF_PERMS  # noqa: PLC0415
    return {"staff": STAFF_PERMS, "partner": PERMISSIONS}


async def apply_staff_role(db, user: dict) -> dict:
    """Merge the user's role into their effective permissions and visible cards (super admins always see everything)."""
    role = user.get("role_id") and await db[COLL].find_one({"id": user["role_id"], "audience": "staff"}, {"_id": 0})
    if not role:
        return user
    return {**user, "staff_permissions": sorted(set(user.get("staff_permissions") or []) | set(role["permissions"])),
            "role_title": role["title"], "visible_cards": None if user.get("role") == "super_admin" else role.get("cards")}


async def partner_role_defaults(db, partner: dict) -> Optional[set]:
    role = partner.get("role_id") and await db[COLL].find_one({"id": partner["role_id"], "audience": "partner"}, {"_id": 0, "permissions": 1})
    return set(role["permissions"]) if role else None


def build(db, require_sa) -> APIRouter:
    r = APIRouter(prefix="/roles", tags=["roles"], dependencies=[Depends(require_sa)])
    members_coll = {"staff": "users", "partner": "par_partners"}

    def _check(audience: str, perms: List[str]) -> None:
        bad = [p for p in perms if p not in _catalog()[audience]]
        if bad:
            raise HTTPException(status_code=422, detail=f"Unknown permission(s): {', '.join(bad)}")

    async def _get(rid: str) -> dict:
        role = await db[COLL].find_one({"id": rid}, {"_id": 0})
        if not role:
            raise HTTPException(status_code=404, detail="Role not found")
        return role

    async def _people(audience: str) -> list:
        if audience == "staff":
            return [{"id": u["id"], "name": u.get("name") or u["email"], "email": u["email"], "role_id": u.get("role_id"), "is_super_admin": u.get("role") == "super_admin"}
                    async for u in db.users.find({"status": {"$ne": "disabled"}}, {"_id": 0, "id": 1, "name": 1, "email": 1, "role_id": 1, "role": 1})]
        return [{"id": p["id"], "name": f"{p.get('first_name', '')} {p.get('last_name', '')}".strip(), "email": p.get("email"), "role_id": p.get("role_id"), "type": p.get("type")}
                async for p in db.par_partners.find({"status": {"$ne": "voided"}}, {"_id": 0, "id": 1, "first_name": 1, "last_name": 1, "email": 1, "role_id": 1, "type": 1})]

    @r.get("")
    async def list_roles():
        return {"roles": await db[COLL].find({}, {"_id": 0}).sort("created_at", 1).to_list(200), "catalog": _catalog(),
                "people": {"staff": await _people("staff"), "partner": await _people("partner")}}

    @r.post("", status_code=201)
    async def create_role(body: RoleIn, user=Depends(require_sa)):
        title = body.title.strip()
        if not title:
            raise HTTPException(status_code=422, detail="Give the role a title")
        if await db[COLL].find_one({"title": {"$regex": f"^{re.escape(title)}$", "$options": "i"}, "audience": body.audience}):
            raise HTTPException(status_code=409, detail="A role with that title already exists")
        _check(body.audience, body.permissions)
        doc = {"id": str(uuid.uuid4()), **body.model_dump(), "title": title, "cards": body.cards if body.audience == "staff" else None,
               "created_by": {"id": user.get("id"), "name": user.get("name")}, "created_at": _now(), "updated_at": _now()}
        await db[COLL].insert_one(dict(doc))
        return doc

    @r.patch("/{rid}")
    async def edit_role(rid: str, body: RolePatch):
        role = await _get(rid)
        upd = body.model_dump(exclude_none=True, exclude={"all_cards"})
        if "permissions" in upd:
            _check(role["audience"], upd["permissions"])
        if body.all_cards:
            upd["cards"] = None
        if "title" in upd:
            upd["title"] = upd["title"].strip()
            if not upd["title"]:
                raise HTTPException(status_code=422, detail="Give the role a title")
            if await db[COLL].find_one({"id": {"$ne": rid}, "audience": role["audience"], "title": {"$regex": f"^{re.escape(upd['title'])}$", "$options": "i"}}):
                raise HTTPException(status_code=409, detail="A role with that title already exists")
        await db[COLL].update_one({"id": rid}, {"$set": {**upd, "updated_at": _now()}})
        return await _get(rid)

    @r.delete("/{rid}")
    async def delete_role(rid: str):
        role = await _get(rid)
        await db[members_coll[role["audience"]]].update_many({"role_id": rid}, {"$unset": {"role_id": ""}})
        await db[COLL].delete_one({"id": rid})
        return {"ok": True}

    @r.post("/{rid}/assign")
    async def assign(rid: str, body: AssignIn):
        role = await _get(rid)
        res = await db[members_coll[role["audience"]]].update_many({"id": {"$in": body.member_ids}}, {"$set": {"role_id": rid}})
        return {"assigned": res.modified_count}

    @r.post("/{rid}/unassign")
    async def unassign(rid: str, body: AssignIn):
        role = await _get(rid)
        res = await db[members_coll[role["audience"]]].update_many({"id": {"$in": body.member_ids}, "role_id": rid}, {"$unset": {"role_id": ""}})
        return {"removed": res.modified_count}

    return r


async def seed_leadership(db) -> None:
    """Starting point the owner asked for: a 'Leadership' staff role (edit or delete it on the Roles board)."""
    if await db[COLL].find_one({"title": {"$regex": "^leadership$", "$options": "i"}, "audience": "staff"}) or await db.sys_migrations.find_one({"key": "seed_leadership_v1"}):
        return
    await db.sys_migrations.insert_one({"key": "seed_leadership_v1", "at": _now()})
    await db[COLL].insert_one({"id": str(uuid.uuid4()), "title": "Leadership", "audience": "staff", "description": "Above staff — higher permissions",
                               "permissions": sorted(_catalog()["staff"]), "cards": None, "created_by": {"id": None, "name": "System"},
                               "created_at": _now(), "updated_at": _now()})
