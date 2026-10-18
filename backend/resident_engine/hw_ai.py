"""AI review of homework / lesson answers: relevance grade, authenticity check, and an editable ~300-word reply in one of 5 styles."""
import asyncio
import json
import logging
import os
import uuid
from datetime import datetime, timedelta, timezone
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel

log = logging.getLogger("hw_ai")
MODEL = ("openai", "gpt-6-luna")
TONES = {
    "pastoral": ("Pastoral", "Warm and scripture-anchored, gentle encouragement, closes with a short blessing."),
    "mentor": ("Mentor", "Calm, grounded and plain-spoken; affirms effort and leaves one practical next step."),
    "tough_love": ("Tough Love", "Firm, direct accountability; names what fell short, sets a clear expectation, still caring."),
    "brotherly": ("Brotherly Advice", "Candid peer-to-peer honesty, like an older brother who has been there; respectful and real."),
    "congratulatory": ("Congratulatory", "Upbeat and celebratory; spotlights the win and the progress on their journey."),
}
DEFAULT_TONE = {"PILLAR_3_SPIRIT": "pastoral", "PILLAR_2_VOCATION": "mentor", "PILLAR_4_DAILY": "tough_love", "PILLAR_1_INNER": "brotherly"}
SYSTEM = (
    "You support staff at The Exchange Alliance (TEA), a faith-based recovery and re-entry housing program. A resident answered a weekly "
    "pillar lesson question (picked an option and explained why) and may have written a homework reflection. Grade it honestly and draft "
    "the staff reply. Reply ONLY with JSON: {\"relevance\": {\"verdict\": \"on_topic\"|\"partly_on_topic\"|\"low_relevance\", \"score\": 0-100, "
    "\"reason\": \"1-2 sentences\"}, \"integrity\": {\"verdict\": \"authentic\"|\"needs_verification\", \"reason\": \"1 sentence\", "
    "\"verify_questions\": [\"up to 3 short questions staff can ask the resident to confirm real engagement\"]}, \"summary\": \"one sentence for staff\", "
    "\"draft\": \"the reply to the resident\"}. The draft: about 250-300 words, addressed to the resident by first name, in the requested style, "
    "refers to what they actually wrote and to this week's lesson, gives one concrete next step, plain words, no markdown, "
    "ends with '— Your TEA team'. Never invent facts about the resident.")


def _json(text: str) -> dict:
    return json.JSONDecoder(strict=False).raw_decode(text[text.index("{"):])[0]


async def run_review(db, aid: str, tone: Optional[str] = None, by: Optional[dict] = None) -> dict:
    from emergentintegrations.llm.chat import LlmChat, UserMessage  # noqa: PLC0415
    col = db.re_pillar_assignments
    a = await col.find_one({"id": aid}, {"_id": 0})
    if not a or not a.get("resident_reason"):
        return {}
    tone = tone if tone in TONES else (a.get("ai_review") or {}).get("tone") or DEFAULT_TONE.get(a.get("pillar_id"), "mentor")
    await col.update_one({"id": aid}, {"$set": {"ai_review.status": "pending", "ai_review.tone": tone, "ai_review.started_at": datetime.now(timezone.utc).isoformat()}})
    hw = await db.re_homework_tasks.find_one({"id": a.get("homework_task_id")}, {"_id": 0}) or {}
    res = await db.re_residents.find_one({"id": a["resident_id"]}, {"_id": 0, "first_name": 1, "preferred_name": 1}) or {}
    node = a.get("node_snapshot") or {}
    opt = a.get("selected_option") or {}
    label, desc = TONES[tone]
    options = " | ".join(f"{o.get('letter')}. {o.get('text')}" for o in node.get("options") or [])
    text = (f"Resident first name: {res.get('preferred_name') or res.get('first_name') or 'friend'}\nPillar: {a.get('pillar_id')} · Week {a.get('program_week')}\n"
            f"This week's lesson: {node.get('educational_prompt', '')[:1500]}\nQuestion: {node.get('question_text', '')}\n"
            f"Options: {options}\n"
            f"They picked: {opt.get('letter', '')}. {opt.get('text', '')}\nTheir reason: {a.get('resident_reason', '')}\n"
            f"Homework task: {hw.get('title', '')} — {hw.get('description', '')}\nHomework reflection: {hw.get('reflection_notes') or '(none yet)'}\n"
            f"Reply style: {label} — {desc}")
    try:
        for attempt in range(2):
            try:
                chat = LlmChat(api_key=os.environ["EMERGENT_LLM_KEY"], session_id=f"hwai-{aid}-{uuid.uuid4().hex[:6]}", system_message=SYSTEM).with_model(*MODEL)
                out = _json(await asyncio.wait_for(chat.send_message(UserMessage(text=text)), timeout=90))
                break
            except (ValueError, json.JSONDecodeError):
                if attempt:
                    raise
        draft = str(out.get("draft") or "").strip()
        if not draft:
            raise ValueError("empty draft")
        ts = datetime.now(timezone.utc).isoformat()
        review = {"status": "ready", "tone": tone, "tone_label": label, "relevance": out.get("relevance") or {}, "integrity": out.get("integrity") or {},
                  "summary": out.get("summary") or "", "draft": {"text": draft, "tone": tone, "tone_label": label, "word_count": len(draft.split()), "generated_at": ts},
                  "model": MODEL[1], "analyzed_at": ts, "error": None, **({"requested_by": by} if by else {})}
        await col.update_one({"id": aid}, {"$set": {"ai_review": {**review, "draft_history": [*((a.get("ai_review") or {}).get("draft_history") or [])[-9:],
                                                                                              {"tone": tone, "word_count": len(draft.split()), "generated_at": ts}]}}})
    except Exception as e:  # noqa: BLE001
        log.warning("hw ai review failed for %s: %s", aid, e)
        await col.update_one({"id": aid}, {"$set": {"ai_review.status": "failed", "ai_review.error": "The AI couldn't finish this review. Press Redraft to try again."}})
    return (await col.find_one({"id": aid}, {"_id": 0, "ai_review": 1}) or {}).get("ai_review") or {}


_TASKS: set = set()


def kick(db, aid: str) -> None:
    """Fire-and-forget review right after a resident submits."""
    t = asyncio.get_running_loop().create_task(run_review(db, aid))
    _TASKS.add(t)
    t.add_done_callback(_TASKS.discard)


class RedraftIn(BaseModel):
    tone: str


def build(db, get_user) -> APIRouter:
    r = APIRouter(prefix="/re", tags=["homework-ai"])

    @r.get("/ai-review/tones")
    async def tones(user=Depends(get_user)):  # noqa: ARG001
        return {"tones": [{"key": k, "label": v[0], "description": v[1]} for k, v in TONES.items()], "default_by_pillar": DEFAULT_TONE}

    @r.get("/pillar-assignments/{aid}/ai-review")
    async def get_review(aid: str, user=Depends(get_user)):  # noqa: ARG001
        a = await db.re_pillar_assignments.find_one({"id": aid}, {"_id": 0, "ai_review": 1, "status": 1, "resident_reason": 1})
        if not a:
            raise HTTPException(status_code=404, detail="Assignment not found")
        rv = a.get("ai_review") or {}
        stale = rv.get("status") == "pending" and (rv.get("started_at") or "") < (datetime.now(timezone.utc) - timedelta(minutes=2)).isoformat()
        if a.get("resident_reason") and a.get("status") == "resident_submitted" and (not rv or stale):
            kick(db, aid)
            return {"ai_review": {"status": "pending"}}
        return {"ai_review": a.get("ai_review")}

    @r.post("/pillar-assignments/{aid}/ai-review")
    async def redraft(aid: str, body: RedraftIn, user=Depends(get_user)):
        if body.tone not in TONES:
            raise HTTPException(status_code=422, detail="Pick one of the 5 styles")
        a = await db.re_pillar_assignments.find_one({"id": aid}, {"_id": 0, "status": 1, "resident_reason": 1})
        if not a or not a.get("resident_reason"):
            raise HTTPException(status_code=404, detail="Nothing submitted to review yet")
        review = await run_review(db, aid, body.tone, {"id": user.get("id"), "name": user.get("name")})
        return {"ai_review": review}

    return r
