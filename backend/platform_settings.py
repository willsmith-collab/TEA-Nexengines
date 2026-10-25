"""Platform-wide switches (one value for every resident). First: old_portal_comparison_enabled (seeded OFF)."""
import uuid
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel

COLL = "platform_settings"
OLD_PORTAL = "old_portal_comparison_enabled"
DEFAULTS = {OLD_PORTAL: False}


async def get_flag(db, key: str) -> bool:
    d = await db[COLL].find_one({"key": key}, {"_id": 0, "value": 1})
    return bool(d["value"]) if d else DEFAULTS[key]


async def seed(db) -> None:
    """Insert-only: never flips a value a super admin already chose."""
    for k, v in DEFAULTS.items():
        await db[COLL].update_one({"key": k}, {"$setOnInsert": {"key": k, "value": v, "at": datetime.now(timezone.utc).isoformat(), "by": "seed"}}, upsert=True)


class FlagIn(BaseModel):
    enabled: bool


def build(db, get_user) -> APIRouter:
    r = APIRouter(prefix="/platform-settings", tags=["platform-settings"])

    @r.get("/old-portal")
    async def get_old_portal(user=Depends(get_user)):
        sa = user.get("role") == "super_admin"
        return {"enabled": await get_flag(db, OLD_PORTAL) and user.get("role") != "partner_user", "can_edit": sa}

    @r.put("/old-portal")
    async def put_old_portal(body: FlagIn, user=Depends(get_user)):
        if user.get("role") != "super_admin":
            raise HTTPException(status_code=403, detail="Only super admins can change this")
        old = await get_flag(db, OLD_PORTAL)
        ts = datetime.now(timezone.utc).isoformat()
        await db[COLL].update_one({"key": OLD_PORTAL}, {"$set": {"key": OLD_PORTAL, "value": body.enabled, "at": ts, "by": user.get("email")}}, upsert=True)
        await db.sys_console_audit.insert_one({"id": str(uuid.uuid4()), "at": ts, "actor": {"id": user.get("id"), "email": user.get("email"), "name": user.get("name")},
                                               "target_kind": "platform_setting", "target_id": OLD_PORTAL, "target_label": "Show old-portal comparison",
                                               "action": "update", "changes": {"value": {"from": old, "to": body.enabled}}})
        return {"enabled": body.enabled}

    return r
