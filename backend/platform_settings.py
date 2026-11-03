"""Platform-wide switches (one value for every resident). First: old_portal_comparison_enabled (seeded OFF)."""
import uuid
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel

COLL = "platform_settings"
OLD_PORTAL = "old_portal_comparison_enabled"
DEFAULTS = {OLD_PORTAL: False}
REMIT = "remit_to"
REMIT_FIELDS = ("legal_name", "entity_type", "address", "city_state_zip", "ein", "phone", "email", "managing_member", "instructions")
REMIT_DEFAULT = {  # from the L.I.F.E. invoices already on the platform
    "legal_name": "The Learning Institute for Empowerment, LLC", "entity_type": "South Carolina LLC",
    "address": "7433 Springside Drive", "city_state_zip": "Myrtle Beach, SC 29588", "ein": "92-1652917",
    "phone": "(843) 424-2655", "email": "will.smith@hoh2life.com", "managing_member": "William Oscar Smith, Managing Member / Senior Member",
    "instructions": "Make checks payable to The Learning Institute for Empowerment, LLC. ACH / wire details provided upon written request to will.smith@hoh2life.com.",
}


HELD = "savings_held_1403"
HELD_SEED = 2296.76  # owner-verified resident savings sitting in ...1403; later savings activity adjusts it


async def get_held(db) -> dict:
    d = await db[COLL].find_one({"key": HELD}, {"_id": 0})
    return {"amount": d["value"], "as_of": d["as_of"], "by": d.get("by")} if d else {"amount": HELD_SEED, "as_of": datetime.now(timezone.utc).isoformat(), "by": None}


async def get_remit(db) -> dict:
    d = await db[COLL].find_one({"key": REMIT}, {"_id": 0, "value": 1})
    return {**REMIT_DEFAULT, **((d or {}).get("value") or {})}


async def get_flag(db, key: str) -> bool:
    d = await db[COLL].find_one({"key": key}, {"_id": 0, "value": 1})
    return bool(d["value"]) if d else DEFAULTS[key]


async def seed(db) -> None:
    """Insert-only: never flips a value a super admin already chose."""
    for k, v in DEFAULTS.items():
        await db[COLL].update_one({"key": k}, {"$setOnInsert": {"key": k, "value": v, "at": datetime.now(timezone.utc).isoformat(), "by": "seed"}}, upsert=True)
    ts = datetime.now(timezone.utc).isoformat()
    await db[COLL].update_one({"key": HELD}, {"$setOnInsert": {"key": HELD, "value": HELD_SEED, "as_of": ts, "at": ts, "by": "seed"}}, upsert=True)


class FlagIn(BaseModel):
    enabled: bool


class HeldIn(BaseModel):
    amount: float


class RemitIn(BaseModel):
    legal_name: str
    entity_type: str = ""
    address: str = ""
    city_state_zip: str = ""
    ein: str = ""
    phone: str = ""
    email: str = ""
    managing_member: str = ""
    instructions: str = ""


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

    @r.get("/remit-to")
    async def get_remit_to(user=Depends(get_user)):
        return {**await get_remit(db), "can_edit": user.get("role") == "super_admin"}

    @r.put("/remit-to")
    async def put_remit_to(body: RemitIn, user=Depends(get_user)):
        if user.get("role") != "super_admin":
            raise HTTPException(status_code=403, detail="Only super admins can change this")
        new = {k: " ".join(str(getattr(body, k) or "").split()) if k != "instructions" else str(body.instructions or "").strip() for k in REMIT_FIELDS}
        new = {k: v[:600] for k, v in new.items()}
        if len(new["legal_name"]) < 3:
            raise HTTPException(status_code=422, detail="Legal company name is required")
        old = await get_remit(db)
        ts = datetime.now(timezone.utc).isoformat()
        await db[COLL].update_one({"key": REMIT}, {"$set": {"key": REMIT, "value": new, "at": ts, "by": user.get("email")}}, upsert=True)
        changes = {k: {"from": old.get(k), "to": v} for k, v in new.items() if old.get(k) != v}
        if changes:
            await db.sys_console_audit.insert_one({"id": str(uuid.uuid4()), "at": ts, "actor": {"id": user.get("id"), "email": user.get("email"), "name": user.get("name")},
                                                   "target_kind": "platform_setting", "target_id": REMIT, "target_label": "Invoice remit-to details",
                                                   "action": "update", "changes": changes})
        return {**new, "can_edit": True}

    @r.get("/savings-held")
    async def get_savings_held(user=Depends(get_user)):
        from finance_engine.cash_ledger import savings_held  # noqa: PLC0415
        return {**await savings_held(db), "can_edit": user.get("role") == "super_admin"}

    @r.put("/savings-held")
    async def put_savings_held(body: HeldIn, user=Depends(get_user)):
        if user.get("role") != "super_admin":
            raise HTTPException(status_code=403, detail="Only super admins can change this")
        if body.amount < 0:
            raise HTTPException(status_code=422, detail="Amount can't be negative")
        from finance_engine.cash_ledger import savings_held  # noqa: PLC0415
        old = (await savings_held(db))["total"]
        new = round(body.amount, 2)
        ts = datetime.now(timezone.utc).isoformat()
        await db[COLL].update_one({"key": HELD}, {"$set": {"key": HELD, "value": new, "as_of": ts, "at": ts, "by": user.get("email")}}, upsert=True)
        await db.sys_console_audit.insert_one({"id": str(uuid.uuid4()), "at": ts, "actor": {"id": user.get("id"), "email": user.get("email"), "name": user.get("name")},
                                               "target_kind": "platform_setting", "target_id": HELD, "target_label": "Resident savings held in ...1403",
                                               "action": "update", "changes": {"amount": {"from": old, "to": new}}})
        return {**await savings_held(db), "can_edit": True}

    return r
