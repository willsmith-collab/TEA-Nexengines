"""Shared helpers for the Life Pass compat modules: reuse existing engine endpoints and mixed resident-token / staff-JWT auth."""
from typing import Optional

from fastapi import HTTPException

from .portal import acting_staff, resident_for_token


def portal_who(res: dict, who: dict) -> dict:
    """The resident actor, or 'Staff X for resident' when staff are working inside the resident's portal."""
    staff = acting_staff()
    return {**staff, "kind": "staff", "on_behalf_of": {"id": res["id"], "name": who.get("name")}, "name": f"{staff.get('name')} (staff, for {who.get('name')})"} if staff else who


def ep(router, name: str):
    """The endpoint function `name` from an engine router, so /lp routes run the exact same rules as the web Admin OS."""
    return next(x.endpoint for x in router.routes if x.endpoint.__name__ == name)


def resident_actor(res: dict) -> dict:
    name = f"{res.get('preferred_name') or res.get('first_name', '')} {res.get('last_name', '')}".strip()
    return portal_who(res, {"id": res["id"], "name": name, "email": None, "kind": "resident", "role": "resident"})


async def token_resident(db, token: Optional[str]) -> dict:
    if not token:
        raise HTTPException(status_code=401, detail="Missing portal token")
    return await resident_for_token(db, token)


async def staff_resident(db, user: dict, rid: str) -> None:
    """404 unless rid exists and (for a case manager who is not a Super Admin) is on their caseload — same scoping as the resident list."""
    flt = {"id": rid}
    if user.get("role") != "super_admin" and "case_manager" in (user.get("staff_permissions") or []):
        flt["case_manager_id"] = user.get("id")
    if not await db["re_residents"].find_one(flt, {"_id": 1}):
        raise HTTPException(status_code=404, detail="Resident not found")


async def caller(db, get_user, rid: str, token: Optional[str], authorization: Optional[str]) -> tuple:
    """('resident', resident) for a portal token that belongs to rid, else ('staff', user) from the Bearer login."""
    if token:
        res = await token_resident(db, token)
        if res["id"] != rid:
            raise HTTPException(status_code=403, detail="You can only open your own calendar")
        return "resident", res
    user = await get_user(authorization)
    await staff_resident(db, user, rid)
    return "staff", user
