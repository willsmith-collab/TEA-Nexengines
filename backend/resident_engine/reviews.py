"""Resident Review (the touchpoint): AI summary of a resident's last 3/7/14/30 days. Staff generate a draft, add a note, save.
A saved review counts as that resident's weekly touchpoint on the Pillar Board."""
import asyncio
import os
import uuid

from emergentintegrations.llm.chat import LlmChat, UserMessage
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel

from .common import actor, get_or_404, new_id, now
from .review_data import gather

MODEL = ("anthropic", "claude-sonnet-5-5")
WINDOWS = (3, 7, 14, 30)
REVIEWS = "re_resident_reviews"
SYSTEM = (
    "You write staff touchpoint reviews for a residential recovery and workforce program. Be factual, specific and brief. "
    "Use ONLY the data given; never invent events or numbers. Use dates like 'Sep 29' and dollar amounts like $1,234.56. Write plain text "
    "with exactly these six sections, each starting on its own line with the label: "
    "'Overall read:' (two or three sentences covering conduct, work and money); "
    "'Work & schedule:' (employer and job, scheduled shifts, hours worked/billed, appointments, vocation readiness; if no schedule is on "
    "file for the window say so and name the latest week on file); "
    "'Money & savings:' (paychecks with gross and how each was split, money in/out per bucket, current checking/savings/loan/escrow "
    "balances, savings change and any savings requests; flag duplicate or flagged paychecks); "
    "'Conduct:' (each demerit with date, points, infraction, voided or not; incidents; missed check-ins); "
    "'Notes highlights:' (case notes, pillar answers and staff responses, homework, memos, documents, phase changes — quote short "
    "resident phrases that matter); "
    "'Watch items:' (concrete follow-ups for staff). If a section has nothing in the window, say so in one line. "
    "No markdown: no asterisks, no headings, no bold. Inside a section you may use short lines starting with '- '."
)


class GenerateIn(BaseModel):
    days: int


class SaveIn(BaseModel):
    days: int
    summary: str
    counts: dict = {}
    note: str = ""


def build(db, get_user) -> APIRouter:
    r = APIRouter(prefix="/re", tags=["resident-reviews"])

    @r.post("/residents/{rid}/reviews/generate")
    async def generate(rid: str, body: GenerateIn, user=Depends(get_user)):  # noqa: ARG001
        if body.days not in WINDOWS:
            raise HTTPException(status_code=422, detail=f"days must be one of {list(WINDOWS)}")
        res = await get_or_404(db, "residents", rid, "Resident")
        counts, data = await gather(db, rid, body.days)
        name = f"{res.get('first_name', '')} {res.get('last_name', '')}".strip()
        chat = LlmChat(api_key=os.environ["EMERGENT_LLM_KEY"], session_id=f"review-{uuid.uuid4().hex}",
                       system_message=SYSTEM).with_model(*MODEL)
        try:
            text = (await asyncio.wait_for(chat.send_message(UserMessage(text=f"RESIDENT: {name}\n{data}")), timeout=90)).strip()
        except asyncio.TimeoutError as e:
            raise HTTPException(status_code=504, detail="The AI review took too long — try again") from e
        except Exception as e:  # noqa: BLE001
            raise HTTPException(status_code=502, detail=f"AI review failed: {e}") from e
        if not text:
            raise HTTPException(status_code=502, detail="AI returned an empty review")
        return {"resident_id": rid, "days": body.days, "summary": text, "counts": counts}

    @r.post("/residents/{rid}/reviews")
    async def save(rid: str, body: SaveIn, user=Depends(get_user)):
        if body.days not in WINDOWS or not body.summary.strip():
            raise HTTPException(status_code=422, detail="A review needs a window (3/7/14/30) and a summary")
        res = await get_or_404(db, "residents", rid, "Resident")
        counts, _ = await gather(db, rid, body.days)
        doc = {"id": new_id(), "resident_id": rid, "resident_name": f"{res.get('first_name', '')} {res.get('last_name', '')}".strip(),
               "days": body.days, "summary": body.summary.strip(), "counts": counts, "note": body.note.strip() or None,
               "reviewed_by": actor(user), "reviewed_at": now(), "model": MODEL[1]}
        await db[REVIEWS].insert_one(dict(doc))
        return doc

    @r.get("/residents/{rid}/reviews")
    async def history(rid: str, user=Depends(get_user)):  # noqa: ARG001
        await get_or_404(db, "residents", rid, "Resident")
        return {"reviews": await db[REVIEWS].find({"resident_id": rid}, {"_id": 0}).sort("reviewed_at", -1).to_list(500)}

    return r
