"""Shared helpers for the Life Pass compat modules: reuse existing engine endpoints and mixed resident-token / staff-JWT auth."""
from typing import Optional

from fastapi import HTTPException

from .portal import resident_for_token


def ep(router, name: str):
    """The endpoint function `name` from an engine router, so /lp routes run the exact same rules as the web Admin OS."""
    return next(x.endpoint for x in router.routes if x.endpoint.__name__ == name)


def resident_actor(res: dict) -> dict:
    name = f"{res.get('preferred_name') or res.get('first_name', '')} {res.get('last_name', '')}".strip()
    return {"id": res["id"], "name": name, "email": None, "kind": "resident", "role": "resident"}


async def token_resident(db, token: Optional[str]) -> dict:
    if not token:
        raise HTTPException(status_code=401, detail="Missing portal token")
    return await resident_for_token(db, token)


async def caller(db, get_user, rid: str, token: Optional[str], authorization: Optional[str]) -> tuple:
    """('resident', resident) for a portal token that belongs to rid, else ('staff', user) from the Bearer login."""
    if token:
        res = await token_resident(db, token)
        if res["id"] != rid:
            raise HTTPException(status_code=403, detail="You can only open your own calendar")
        return "resident", res
    return "staff", await get_user(authorization)
