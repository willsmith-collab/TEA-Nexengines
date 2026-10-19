"""Resident Review (the touchpoint): AI summary of a resident's last 3/7/14/30 days. Staff generate a draft, add a note, save.
A saved review counts as that resident's weekly touchpoint on the Pillar Board."""
import asyncio
import json
import os
import uuid

from emergentintegrations.llm.chat import LlmChat, UserMessage
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel

from .common import actor, get_or_404, new_id, now
from .review_data import gather

MODEL = ("anthropic", "claude-sonnet-5-5")
WINDOWS = (3, 7, 14, 30)
REVIEWS = "re_resident_reviews"
JOBS = "re_review_jobs"
TASKS: set = set()
SYSTEM = (
    "You write staff touchpoint reviews for a residential recovery and workforce program. Be factual, specific and brief. "
    "Use ONLY the data given; never invent events or numbers. Use dates like 'Sep 29' and dollar amounts like $1,234.56. Write plain text "
    "with exactly these six sections, each starting on its own line with the label: "
    "'Overall read:' (two or three sentences covering conduct, work and money); "
    "'Work & schedule:' (employer and job, scheduled shifts, hours worked/billed, appointments, vocation readiness; if no schedule is on "
    "file for the window say so and name the latest week on file); "
    "'Money & savings:' (paychecks with gross and how each was split, money in/out per bucket, current cash in hand (the 'checking' bucket)/savings/loan/escrow "
    "balances, savings change and any savings requests; flag duplicate or flagged paychecks); "
    "'Conduct:' (each demerit with date, points, infraction, voided or not; incidents; missed check-ins); "
    "'Answer quality:' (using ANSWER SCORES: how the resident is answering pillar questions and homework — relevance, effort, real reflection vs "
    "just typing something in — and which answers need follow-up and why); "
    "'Notes highlights:' (case notes, pillar answers and staff responses, homework, memos, documents, phase changes — quote short "
    "resident phrases that matter); "
    "'Watch items:' (concrete follow-ups for staff). If a section has nothing in the window, say so in one line. "
    "No markdown: no asterisks, no headings, no bold. Inside a section you may use short lines starting with '- '."
)


SCORER = (
    "You check resident answers in a recovery and workforce program for staff. For each item judge ONLY the resident's own words. "
    "Return a JSON array, one object per item, with keys: id (copy it), relevance (integer 0-100: how well the answer actually "
    "addresses the question), effort ('real reflection' | 'short but on topic' | 'filler'), follow_up (true/false: does anything "
    "need staff follow-up, e.g. mood, depression, relapse risk, safety, housing, money or job trouble, asking for help, or a clearly "
    "off-topic/filler answer), why (one short sentence; empty if no follow-up). Output the JSON array only."
)


async def score_answers(items: list) -> list:
    if not items:
        return []
    text = "\n".join(f"- id={i['id']} | {i['kind']} {i['pillar_id']} wk {i['week']} | QUESTION: {i['question']} | ANSWER: {i['answer']}"
                     for i in items)
    chat = LlmChat(api_key=os.environ["EMERGENT_LLM_KEY"], session_id=f"score-{uuid.uuid4().hex}",
                   system_message=SCORER).with_model(*MODEL)
    try:
        raw = await asyncio.wait_for(chat.send_message(UserMessage(text=text)), timeout=60)
        got = {g["id"]: g for g in json.loads(raw[raw.index("["): raw.rindex("]") + 1]) if isinstance(g, dict) and g.get("id")}
    except (asyncio.TimeoutError, ValueError, KeyError) as e:
        raise HTTPException(status_code=502, detail=f"AI answer scoring failed: {e}") from e
    out = []
    for i in items:
        g = got.get(i["id"]) or {}
        try:
            rel = max(0, min(100, int(float(g.get("relevance") or 0))))
        except (TypeError, ValueError):
            rel = 0
        out.append({**i, "relevance": rel, "effort": g.get("effort") or "—",
                    "follow_up": bool(g.get("follow_up")), "why": g.get("why") or ""})
    return out


class GenerateIn(BaseModel):
    days: int


class SaveIn(BaseModel):
    days: int
    summary: str
    counts: dict = {}
    answer_scores: list = []
    note: str = ""


def build(db, get_user) -> APIRouter:
    r = APIRouter(prefix="/re", tags=["resident-reviews"])

    async def draft(rid: str, res: dict, days: int) -> dict:
        counts, data, items = await gather(db, rid, days)
        scores = await score_answers(items)
        if scores:
            data += "\nANSWER SCORES (AI-checked):\n" + "\n".join(
                f"- {x['kind']} {x['pillar_id']} wk {x['week']}: relevance {x['relevance']}% · {x['effort']} · "
                f"follow-up {'YES — ' + x['why'] if x['follow_up'] else 'no'}" for x in scores)
        counts = {**counts, "answers_scored": len(scores), "answers_follow_up": sum(1 for x in scores if x["follow_up"])}
        name = f"{res.get('first_name', '')} {res.get('last_name', '')}".strip()
        chat = LlmChat(api_key=os.environ["EMERGENT_LLM_KEY"], session_id=f"review-{uuid.uuid4().hex}",
                       system_message=SYSTEM).with_model(*MODEL)
        try:
            text = (await asyncio.wait_for(chat.send_message(UserMessage(text=f"RESIDENT: {name}\n{data}")), timeout=120)).strip()
        except asyncio.TimeoutError as e:
            raise HTTPException(status_code=504, detail="The AI review took too long — try again") from e
        except Exception as e:  # noqa: BLE001
            raise HTTPException(status_code=502, detail=f"AI review failed: {e}") from e
        if not text:
            raise HTTPException(status_code=502, detail="AI returned an empty review")
        return {"resident_id": rid, "days": days, "summary": text, "counts": counts, "answer_scores": scores}

    async def run_job(job_id: str, rid: str, res: dict, days: int) -> None:
        try:
            out = {"status": "done", "result": await draft(rid, res, days)}
        except HTTPException as e:
            out = {"status": "error", "error": e.detail}
        except Exception as e:  # noqa: BLE001
            out = {"status": "error", "error": f"Review failed: {e}"}
        await db[JOBS].update_one({"id": job_id}, {"$set": {**out, "finished_at": now()}})

    @r.post("/residents/{rid}/reviews/generate")
    async def generate(rid: str, body: GenerateIn, user=Depends(get_user)):
        """Starts the AI review in the background (it can take a minute); poll GET /re/review-jobs/{job_id}."""
        if body.days not in WINDOWS:
            raise HTTPException(status_code=422, detail=f"days must be one of {list(WINDOWS)}")
        res = await get_or_404(db, "residents", rid, "Resident")
        job = {"id": new_id(), "resident_id": rid, "days": body.days, "status": "running", "started_by": actor(user), "started_at": now()}
        await db[JOBS].insert_one(dict(job))
        TASKS.add(t := asyncio.create_task(run_job(job["id"], rid, res, body.days)))
        t.add_done_callback(TASKS.discard)
        return {"job_id": job["id"], "status": "running"}

    @r.get("/review-jobs/{job_id}")
    async def job_status(job_id: str, user=Depends(get_user)):  # noqa: ARG001
        job = await db[JOBS].find_one({"id": job_id}, {"_id": 0})
        if not job:
            raise HTTPException(status_code=404, detail="Review job not found")
        return job

    @r.post("/residents/{rid}/reviews")
    async def save(rid: str, body: SaveIn, user=Depends(get_user)):
        if body.days not in WINDOWS or not body.summary.strip():
            raise HTTPException(status_code=422, detail="A review needs a window (3/7/14/30) and a summary")
        res = await get_or_404(db, "residents", rid, "Resident")
        counts, _, _ = await gather(db, rid, body.days)
        scores = [x for x in body.answer_scores if isinstance(x, dict)][:200]
        counts = {**counts, "answers_scored": len(scores), "answers_follow_up": sum(1 for x in scores if x.get("follow_up"))}
        doc = {"id": new_id(), "resident_id": rid, "resident_name": f"{res.get('first_name', '')} {res.get('last_name', '')}".strip(),
               "days": body.days, "summary": body.summary.strip(), "counts": counts, "answer_scores": scores, "note": body.note.strip() or None,
               "reviewed_by": actor(user), "reviewed_at": now(), "model": MODEL[1]}
        await db[REVIEWS].insert_one(dict(doc))
        return doc

    class ReviewEdit(BaseModel):
        summary: Optional[str] = None
        note: Optional[str] = None

    @r.patch("/residents/{rid}/reviews/{review_id}")
    async def edit(rid: str, review_id: str, body: ReviewEdit, user=Depends(get_user)):
        doc = await db[REVIEWS].find_one({"id": review_id, "resident_id": rid}, {"_id": 0})
        if not doc:
            raise HTTPException(status_code=404, detail="Review not found")
        upd = {k: v.strip() for k, v in body.model_dump().items() if v is not None}
        if "summary" in upd and not upd["summary"]:
            raise HTTPException(status_code=422, detail="The summary can't be empty")
        changes = {k: {"from": doc.get(k), "to": v} for k, v in upd.items() if doc.get(k) != v}
        if changes:
            await db[REVIEWS].update_one({"id": review_id}, {"$set": {**upd, "edited_at": now(), "edited_by": actor(user)},
                                                             "$push": {"history": {"at": now(), "actor": actor(user), "action": "edited", "changes": changes}}})
        return await db[REVIEWS].find_one({"id": review_id}, {"_id": 0})

    @r.get("/residents/{rid}/reviews")
    async def history(rid: str, user=Depends(get_user)):  # noqa: ARG001
        await get_or_404(db, "residents", rid, "Resident")
        return {"reviews": await db[REVIEWS].find({"resident_id": rid, "archived": {"$ne": True}}, {"_id": 0}).sort("reviewed_at", -1).to_list(500)}

    return r
