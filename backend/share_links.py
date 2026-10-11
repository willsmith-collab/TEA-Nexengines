"""Personal shareable demo links — skip the access code and open straight into the auto tour."""
import secrets
import uuid
from datetime import datetime, timezone
from typing import Literal, Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field


class ShareLinkCreate(BaseModel):
    slug: str = Field(min_length=1, max_length=120)
    director_name: str = Field(min_length=1, max_length=120)
    organization: Optional[str] = Field(default="", max_length=160)


class ShareLinkUpdate(BaseModel):
    active: bool


class ShareEvent(BaseModel):
    kind: Literal["finished"]


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def build_share_router(*, db, get_current_user):
    router = APIRouter(tags=["share-links"])

    @router.post("/admin/share-links")
    async def create_link(payload: ShareLinkCreate, _=Depends(get_current_user)):
        demo = await db.demo_directory.find_one({"slug": payload.slug}, {"_id": 0, "business_name": 1})
        if not demo:
            raise HTTPException(status_code=404, detail="Demo not found")
        doc = {
            "id": str(uuid.uuid4()), "token": secrets.token_urlsafe(6).replace("-", "x").replace("_", "z"),
            "slug": payload.slug, "business_name": demo["business_name"],
            "director_name": payload.director_name.strip(), "organization": (payload.organization or "").strip(),
            "active": True, "created_at": _now(), "open_count": 0,
            "first_opened_at": None, "last_opened_at": None, "finished_at": None, "pilot_booked_at": None,
        }
        await db.demo_share_links.insert_one(doc)
        doc.pop("_id", None)
        return doc

    @router.get("/admin/share-links")
    async def list_links(slug: Optional[str] = None, _=Depends(get_current_user)):
        q = {"slug": slug} if slug else {}
        items = await db.demo_share_links.find(q, {"_id": 0}).sort("created_at", -1).to_list(1000)
        return {"items": items}

    @router.patch("/admin/share-links/{link_id}")
    async def update_link(link_id: str, payload: ShareLinkUpdate, _=Depends(get_current_user)):
        res = await db.demo_share_links.update_one({"id": link_id}, {"$set": {"active": payload.active}})
        if not res.matched_count:
            raise HTTPException(status_code=404, detail="Link not found")
        return {"id": link_id, "active": payload.active}

    @router.delete("/admin/share-links/{link_id}")
    async def delete_link(link_id: str, _=Depends(get_current_user)):
        res = await db.demo_share_links.delete_one({"id": link_id})
        if not res.deleted_count:
            raise HTTPException(status_code=404, detail="Link not found")
        return {"success": True}

    async def _active(token: str) -> dict:
        link = await db.demo_share_links.find_one({"token": token, "active": True}, {"_id": 0})
        if not link:
            raise HTTPException(status_code=404, detail="This link is no longer active")
        return link

    @router.post("/share/{token}/open")
    async def open_link(token: str):
        link = await _active(token)
        now = _now()
        upd = {"$inc": {"open_count": 1}, "$set": {"last_opened_at": now}}
        if not link.get("first_opened_at"):
            upd["$set"]["first_opened_at"] = now
        await db.demo_share_links.update_one({"token": token}, upd)
        return {k: link[k] for k in ("slug", "business_name", "director_name", "organization")}

    @router.post("/share/{token}/event")
    async def link_event(token: str, payload: ShareEvent):
        await _active(token)
        await db.demo_share_links.update_one({"token": token}, {"$set": {"finished_at": _now()}})
        return {"success": True}

    return router


async def mark_pilot_booked(db, token: Optional[str]) -> Optional[dict]:
    if not token:
        return None
    link = await db.demo_share_links.find_one({"token": token}, {"_id": 0})
    if link:
        await db.demo_share_links.update_one({"token": token}, {"$set": {"pilot_booked_at": _now()}})
    return link
