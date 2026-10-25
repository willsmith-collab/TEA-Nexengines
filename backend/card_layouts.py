"""One saved card order (and hidden cards) per board, set by a super admin and shown to everyone (GET/PUT /api/card-layouts/{board})."""
import re
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel

COLL = "nex_card_layouts"
BOARD = re.compile(r"^[a-z0-9_\-]{2,60}$")


class LayoutIn(BaseModel):
    order: list[str] = []
    hidden: list[str] = []


def build(db, get_user) -> APIRouter:
    r = APIRouter(prefix="/card-layouts", tags=["card-layouts"])

    def _board(board: str) -> str:
        if not BOARD.match(board):
            raise HTTPException(status_code=422, detail="Unknown board")
        return board

    @r.get("/{board}")
    async def get_layout(board: str, user=Depends(get_user)):  # noqa: ARG001
        doc = await db[COLL].find_one({"board": _board(board)}, {"_id": 0})
        return {**doc, "saved": True} if doc else {"board": board, "order": [], "hidden": [], "saved": False}

    @r.put("/{board}")
    async def put_layout(board: str, body: LayoutIn, user=Depends(get_user)):
        if user.get("role") != "super_admin":
            raise HTTPException(status_code=403, detail="Only a super admin can arrange cards for everyone")
        doc = {"board": _board(board), "order": [str(x)[:80] for x in body.order][:200], "hidden": [str(x)[:80] for x in body.hidden][:200],
               "updated_at": datetime.now(timezone.utc).isoformat(), "updated_by": user.get("name") or user.get("email")}
        await db[COLL].update_one({"board": board}, {"$set": doc}, upsert=True)
        return {**doc, "saved": True}

    return r
