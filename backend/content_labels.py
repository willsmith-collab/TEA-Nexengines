"""
content_labels.py — Super-Admin inline-edit backend.

Every piece of UI text on the platform is addressed by a stable `key`
(e.g. "home.hero.headline"). When a Super Admin edits a label from the
frontend, the override lands in Mongo collection `content_labels` and is
served back on every page load via GET /api/content/labels.

Reads are PUBLIC (any visitor's browser needs the overrides to render).
Writes require role == "super_admin".
"""
from datetime import datetime, timezone
from typing import Optional

from fastapi import APIRouter, HTTPException, Depends
from pydantic import BaseModel, Field


def build_content_router(db, require_role):
    """`require_role(role)` returns a FastAPI dependency that guards an
    endpoint behind that role. Provided by server.py."""

    router = APIRouter(prefix="/content", tags=["content"])

    class LabelIn(BaseModel):
        text: str = Field(..., max_length=10000)

    @router.get("/labels")
    async def list_labels():
        docs = await db.content_labels.find({}, {"_id": 0}).to_list(5000)
        return {"labels": {d["key"]: d["text"] for d in docs}}

    @router.patch("/labels/{key:path}")
    async def upsert_label(
        key: str,
        payload: LabelIn,
        user: dict = Depends(require_role("super_admin")),
    ):
        key = key.strip()
        if not key:
            raise HTTPException(status_code=400, detail="Key required")
        now = datetime.now(timezone.utc).isoformat()
        doc = {
            "key": key,
            "text": payload.text,
            "updated_at": now,
            "updated_by": user.get("email"),
        }
        await db.content_labels.update_one({"key": key}, {"$set": doc}, upsert=True)
        return {"key": key, "text": payload.text, "updated_at": now}

    @router.delete("/labels/{key:path}")
    async def reset_label(
        key: str,
        user: dict = Depends(require_role("super_admin")),  # noqa: ARG001
    ):
        await db.content_labels.delete_one({"key": key})
        return {"key": key, "deleted": True}

    return router
