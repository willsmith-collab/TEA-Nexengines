"""Communications · Smart Dispatch note cards as living drafts (owner, Nov 2026): any member can edit the note and add or
edit entries until someone presses Generate PDF, which locks the card and stores a formatted PDF of it."""
import asyncio
import io
from datetime import datetime
from typing import Optional
from xml.sax.saxutils import escape
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import Response
from pydantic import BaseModel, Field

from .comm import CARDS, _who, can_open
from .common import TZ, new_id, now


class NotePatch(BaseModel):
    title: Optional[str] = Field(None, min_length=1, max_length=160)
    description: Optional[str] = Field(None, max_length=8000)


class EntryIn(BaseModel):
    body: str = Field(min_length=1, max_length=8000)


def _when(ts: str) -> str:
    return datetime.fromisoformat(ts).astimezone(ZoneInfo(TZ)).strftime("%b %-d, %Y %-I:%M %p ET")


def build(db, get_user, put_object, get_object) -> APIRouter:
    r = APIRouter(prefix="/sch/comm/notes", tags=["scheduler-comm"])

    async def _note(cid: str, user: dict, draft: bool = True) -> dict:
        c = await db[CARDS].find_one({"id": cid, "deleted": {"$ne": True}}, {"_id": 0})
        if not c or not can_open(user, c):  # members, Super Admins, and PMCs on every note card (quality control)
            raise HTTPException(status_code=404, detail="Card not found")
        if not c.get("dispatch_id"):
            raise HTTPException(status_code=400, detail="Only Smart Dispatch note cards are drafts")
        if draft and c.get("finalized_at"):
            raise HTTPException(status_code=409, detail="This note card was finalized as a PDF and is locked")
        return c

    @r.patch("/{cid}")
    async def edit(cid: str, body: NotePatch, user=Depends(get_user)):
        await _note(cid, user)
        patch = {k: v.strip() for k, v in body.model_dump(exclude_none=True).items()}
        patch.update(updated_at=now(), last_activity_at=now(), last_edited_by=_who(user))
        await db[CARDS].update_one({"id": cid}, {"$set": patch})
        return {"ok": True}

    @r.post("/{cid}/entries")
    async def add_entry(cid: str, body: EntryIn, user=Depends(get_user)):
        await _note(cid, user)
        e = {"id": new_id(), "body": body.body.strip(), "by": _who(user), "at": now()}
        await db[CARDS].update_one({"id": cid}, {"$push": {"entries": e}, "$set": {"updated_at": e["at"], "last_activity_at": e["at"]}})
        return e

    @r.patch("/{cid}/entries/{eid}")
    async def edit_entry(cid: str, eid: str, body: EntryIn, user=Depends(get_user)):
        c = await _note(cid, user)
        if not any(e["id"] == eid for e in c.get("entries") or []):
            raise HTTPException(status_code=404, detail="Entry not found")
        ts = now()
        await db[CARDS].update_one({"id": cid, "entries.id": eid}, {"$set": {"entries.$.body": body.body.strip(), "entries.$.edited_at": ts, "entries.$.edited_by": _who(user), "updated_at": ts}})
        return {"ok": True}

    def _pdf(c: dict, by: dict, ts: str) -> bytes:
        from reportlab.lib.pagesizes import letter  # noqa: PLC0415
        from reportlab.lib.styles import getSampleStyleSheet  # noqa: PLC0415
        from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer  # noqa: PLC0415
        st = getSampleStyleSheet()
        p = lambda t, s="BodyText": Paragraph(escape(t).replace("\n", "<br/>"), st[s])  # noqa: E731
        flow = [p(c["title"], "Title"), p(f"Staff-only note card{' · about ' + c['about_resident_name'] if c.get('about_resident_name') else ''}", "Italic"),
                p(f"Finalized {_when(ts)} by {by.get('name')} · created {_when(c['created_at'])} by {(c.get('created_by') or {}).get('name', '')}", "Italic"), Spacer(1, 12)]
        if c.get("description"):
            flow += [p("Note", "Heading3"), p(c["description"]), Spacer(1, 8)]
        if c.get("entries"):
            flow.append(p("Entries", "Heading3"))
            for e in c["entries"]:
                ed = f" · edited {_when(e['edited_at'])} by {e['edited_by'].get('name')}" if e.get("edited_at") else ""
                flow += [p(f"{_when(e['at'])} · {e['by'].get('name')}{ed}", "Italic"), p(e["body"]), Spacer(1, 6)]
        flow += [Spacer(1, 14), p(f"Card {c['id']} · Smart Dispatch {c['dispatch_id']}", "Italic")]
        buf = io.BytesIO()
        SimpleDocTemplate(buf, pagesize=letter, title=c["title"], leftMargin=54, rightMargin=54, topMargin=54, bottomMargin=54).build(flow)
        return buf.getvalue()

    @r.post("/{cid}/finalize")
    async def finalize(cid: str, user=Depends(get_user)):
        """Generate PDF: locks the note card and stores the formatted PDF."""
        c = await _note(cid, user)
        ts, by = now(), _who(user)
        path = f"sch_comm_notes/{cid}-{ts[:19].replace(':', '')}.pdf"
        await asyncio.to_thread(put_object, path, _pdf(c, by, ts), "application/pdf")
        res = await db[CARDS].update_one({"id": cid, "finalized_at": None}, {"$set": {"finalized_at": ts, "finalized_by": by, "final_pdf_path": path, "updated_at": ts}})
        if not res.modified_count:
            raise HTTPException(status_code=409, detail="This note card was already finalized")
        return {"finalized_at": ts, "finalized_by": by}

    @r.get("/{cid}/pdf")
    async def pdf(cid: str, user=Depends(get_user)):
        c = await _note(cid, user, draft=False)
        if not c.get("final_pdf_path"):
            raise HTTPException(status_code=404, detail="Not finalized yet")
        data, _ = await asyncio.to_thread(get_object, c["final_pdf_path"])
        return Response(content=data, media_type="application/pdf", headers={"Content-Disposition": f'inline; filename="note-{cid[:8]}.pdf"', "Cache-Control": "no-store"})

    return r
