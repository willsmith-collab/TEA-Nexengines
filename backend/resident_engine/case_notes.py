from typing import Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel

from .common import C, actor, get_or_404, new_id, now

CATEGORIES = {"general", "memo", "case_session", "housing", "employment", "incident", "health", "operations", "intake"}


class NoteIn(BaseModel):
    resident_id: str
    body: str
    category: str = "general"


class ArchiveIn(BaseModel):
    reason: str


class NotePatch(BaseModel):
    body: Optional[str] = None
    category: Optional[str] = None


def _check(body: Optional[str], category: Optional[str]) -> None:
    if body is not None and not body.strip():
        raise HTTPException(status_code=422, detail="Note body is required")
    if category is not None and category not in CATEGORIES:
        raise HTTPException(status_code=422, detail=f"category must be one of {sorted(CATEGORIES)}")


def build(db, get_user) -> APIRouter:
    r = APIRouter(prefix="/re/case-notes", tags=["resident-engine"])

    @r.get("")
    async def list_notes(resident_id: str, category: Optional[str] = None, include_archived: bool = False,
                         user=Depends(get_user)):  # noqa: ARG001
        flt = {"resident_id": resident_id, **({"category": category} if category else {}),
               **({} if include_archived else {"archived": {"$ne": True}})}
        return {"notes": await db[C["case_notes"]].find(flt, {"_id": 0}).sort("created_at", -1).to_list(1000),
                "categories": sorted(CATEGORIES)}

    @r.post("", status_code=201)
    async def create_note(body: NoteIn, user=Depends(get_user)):
        _check(body.body, body.category)
        await get_or_404(db, "residents", body.resident_id, "Resident")
        doc = {"id": new_id(), "resident_id": body.resident_id, "author": actor(user), "body": body.body.strip(),
               "category": body.category, "created_at": now()}
        await db[C["case_notes"]].insert_one(dict(doc))
        return doc

    @r.patch("/{note_id}")
    async def update_note(note_id: str, body: NotePatch, user=Depends(get_user)):
        upd = body.model_dump(exclude_unset=True)
        _check(upd.get("body"), upd.get("category"))
        old = await get_or_404(db, "case_notes", note_id, "Note")
        if old.get("archived"):
            raise HTTPException(status_code=409, detail="Archived notes cannot be edited")
        changes = {k: {"from": old.get(k), "to": v} for k, v in upd.items() if old.get(k) != v}
        await db[C["case_notes"]].update_one({"id": note_id}, {
            "$set": {**upd, "edited_at": now(), "edited_by": actor(user)},
            "$push": {"history": {"at": now(), "actor": actor(user), "action": "edited", "changes": changes}}})
        return await get_or_404(db, "case_notes", note_id, "Note")

    async def _archive(note_id: str, reason: str, user: dict) -> dict:
        if not reason.strip():
            raise HTTPException(status_code=422, detail="A reason is required to archive a note")
        old = await get_or_404(db, "case_notes", note_id, "Note")
        if old.get("archived"):
            raise HTTPException(status_code=409, detail="Note is already archived")
        await db[C["case_notes"]].update_one({"id": note_id}, {
            "$set": {"archived": True, "archived_at": now(), "archived_by": actor(user), "archive_reason": reason.strip()},
            "$push": {"history": {"at": now(), "actor": actor(user), "action": "archived", "note": reason.strip()}}})
        return await get_or_404(db, "case_notes", note_id, "Note")

    @r.patch("/{note_id}/archive")
    async def archive_note(note_id: str, body: ArchiveIn, user=Depends(get_user)):
        return await _archive(note_id, body.reason, user)

    @r.delete("/{note_id}")
    async def delete_note(note_id: str, reason: str = "", user=Depends(get_user)):
        return await _archive(note_id, reason, user)

    return r
