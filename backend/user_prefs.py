"""Small per-user settings saved on the server (e.g. the desk's Week / Month / All time picks): GET/PUT /api/me/prefs."""
import re
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel

COLL = "nex_user_prefs"
KEY = re.compile(r"^[a-z0-9_\-.]{2,60}$")


class PrefIn(BaseModel):
    key: str
    value: str


def build(db, get_user) -> APIRouter:
    r = APIRouter(prefix="/me/prefs", tags=["user-prefs"])

    @r.get("")
    async def get_prefs(user=Depends(get_user)):
        return {"prefs": {d["key"]: d["value"] async for d in db[COLL].find({"user_id": user["id"]}, {"_id": 0, "key": 1, "value": 1})}}

    @r.put("")
    async def put_pref(body: PrefIn, user=Depends(get_user)):
        if not KEY.match(body.key) or len(body.value) > 200:
            raise HTTPException(status_code=422, detail="Bad preference")
        await db[COLL].update_one({"user_id": user["id"], "key": body.key},
                                  {"$set": {"value": body.value, "updated_at": datetime.now(timezone.utc).isoformat()}}, upsert=True)
        return {"ok": True}

    return r
