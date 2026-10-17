"""Homework lessons: before a resident can see a pillar question, they work through a 5-part (~2 min each) narrated, animated lesson about it,
each part ending in a true/false check. 4 of 5 right unlocks the question; staff see the score and can make them redo it.
Lessons are AI-written once per pillar question (from the already-approved pillar content) and shared; narration is cached in object storage."""
import asyncio
import json
import logging
import os
import re
import uuid

from fastapi import APIRouter, Depends, Header, HTTPException
from fastapi.responses import Response
from pydantic import BaseModel

from .access import resident_for
from .common import C, actor, now
from .portal import resident_for_token

log = logging.getLogger("lessons")
L = "pillar_lessons"
PARTS, PASS = 5, 4
MODEL = ("anthropic", "claude-sonnet-5-5")
BEATS = ("headline", "point", "symbol", "compare", "quote", "list")
ICONS = ("heart", "shield", "target", "users", "key", "compass", "sprout", "scale", "home", "briefcase", "book", "sun", "anchor", "flame", "hand")
_locks: dict = {}

SYSTEM = f"""You write short, engaging recovery-program lessons for adults rebuilding their lives (reading level: grade 6, warm, direct, no jargon, no shame).
The lesson prepares the resident for one reflection question they will answer next. Teach the idea behind the question — NEVER reveal or hint which answer option is "right".
Return ONLY JSON: {{"title": str, "parts": [exactly {PARTS} items]}}. Each part:
{{"heading": str (max 6 words),
 "narration": str (220-260 words, spoken aloud, second person, one clear idea, a relatable everyday example),
 "beats": [4-6 on-screen moments that appear in order while the narration plays. Each: {{"type": one of {list(BEATS)},
   "text": str (max 14 words), "focus": str (1-3 words from text to point an arrow at, or ""), "icon": one of {list(ICONS)},
   "left": str, "right": str (only for compare: short before/after or myth/truth), "items": [str] (only for list, max 3)}}],
 "check": {{"statement": str (a true/false statement about THIS part — answerable only if they paid attention), "answer": true|false, "explain": str (1 sentence)}}}}
Mix true and false answers across parts (2-3 of each)."""


class AnswerIn(BaseModel):
    part: int
    answer: bool


def _node(a: dict) -> dict:
    return a.get("node_snapshot") or {}


def _public(lesson: dict) -> dict:
    return {"title": lesson["title"], "pillar_id": lesson["pillar_id"], "parts": [
        {"heading": p["heading"], "narration": p["narration"], "beats": p["beats"], "check": {"statement": p["check"]["statement"]}} for p in lesson["parts"]]}


def _valid(d: dict) -> bool:
    try:
        return len(d["parts"]) == PARTS and all(p["narration"] and p["check"]["statement"] and isinstance(p["check"]["answer"], bool) and p["beats"] for p in d["parts"])
    except (KeyError, TypeError):
        return False


async def _generate(db, a: dict) -> dict:
    from emergentintegrations.llm.chat import LlmChat, UserMessage  # noqa: PLC0415
    n = _node(a)
    pillar = await db[C["pillars"]].find_one({"id": a["pillar_id"]}, {"_id": 0}) or {}
    brief = json.dumps({"pillar": pillar.get("name"), "pillar_description": pillar.get("description"), "week": a.get("program_week"),
                        "teaching_prompt": n.get("educational_prompt"), "question_they_will_answer": n.get("question_text"),
                        "answer_options": [o.get("text") for o in n.get("options") or []]}, ensure_ascii=False)
    for attempt in range(2):
        chat = LlmChat(api_key=os.environ["EMERGENT_LLM_KEY"], session_id=f"lesson-{uuid.uuid4().hex}", system_message=SYSTEM).with_model(*MODEL)
        raw = await asyncio.wait_for(chat.send_message(UserMessage(text=brief)), timeout=180)
        m = re.search(r"\{.*\}", raw, re.S)
        try:
            d = json.loads(m.group(0)) if m else {}
        except json.JSONDecodeError:
            d = {}
        if _valid(d):
            for p in d["parts"]:
                p["beats"] = [{**b, "type": b.get("type") if b.get("type") in BEATS else "point", "icon": b.get("icon") if b.get("icon") in ICONS else "sun"} for b in p["beats"][:6]]
            return d
        log.warning("lesson generation attempt %s invalid", attempt + 1)
    raise HTTPException(status_code=502, detail="We couldn't prepare this lesson right now. Please try again in a minute.")


async def lesson_for(db, a: dict) -> dict:
    nid = _node(a).get("id") or a["id"]
    doc = await db[L].find_one({"node_id": nid}, {"_id": 0})
    if doc:
        return doc
    lock = _locks.setdefault(nid, asyncio.Lock())
    async with lock:
        doc = await db[L].find_one({"node_id": nid}, {"_id": 0})
        if not doc:
            d = await _generate(db, a)
            doc = {"node_id": nid, "pillar_id": a["pillar_id"], "title": d.get("title") or "Homework lesson", "parts": d["parts"],
                   "audio": [None] * PARTS, "created_at": now()}
            await db[L].insert_one(dict(doc))
    return doc


_tasks: dict = {}
VOICE = "eleven:EXAVITQu4vr4xnSDxMaL"  # ElevenLabs "Sarah" — warm, calm, reassuring


async def _speak(text: str) -> tuple[bytes, str]:
    try:
        from elevenlabs.client import AsyncElevenLabs  # noqa: PLC0415
        client = AsyncElevenLabs(api_key=os.environ["ELEVENLABS_API_KEY"], timeout=90)
        data = b"".join([c async for c in client.text_to_speech.convert(text=text, voice_id=VOICE.split(":")[1], model_id="eleven_multilingual_v2",
                                                                       output_format="mp3_44100_128")])
        if data:
            return data, VOICE
    except Exception as e:  # noqa: BLE001
        log.warning("ElevenLabs narration failed, falling back to OpenAI: %s", e)
    from emergentintegrations.llm.openai import OpenAITextToSpeech  # noqa: PLC0415
    tts = OpenAITextToSpeech(api_key=os.environ["EMERGENT_LLM_KEY"])
    return await tts.generate_speech(text=text, model="tts-1", voice="coral"), "openai:coral"


def _cached(lesson: dict, part: int) -> str | None:
    """Stored narration path, only if it was recorded in the current voice."""
    voices = lesson.get("audio_voice") or [None] * PARTS
    return (lesson.get("audio") or [None] * PARTS)[part] if voices[part] == VOICE else None


async def _tts(db, lesson: dict, part: int) -> bytes:
    from documents import put_object  # noqa: PLC0415
    data, voice = await _speak(lesson["parts"][part]["narration"][:4000])
    path = f"nex-engines/lessons/{lesson['node_id']}/{part}-{voice.replace(':', '-')}.mp3"
    await asyncio.to_thread(put_object, path, data, "audio/mpeg")
    if not isinstance(lesson.get("audio_voice"), list):
        await db[L].update_one({"node_id": lesson["node_id"], "audio_voice": {"$not": {"$type": "array"}}}, {"$set": {"audio_voice": [None] * PARTS}})
    await db[L].update_one({"node_id": lesson["node_id"]}, {"$set": {f"audio.{part}": path, f"audio_voice.{part}": voice}})
    return data


async def _prepare(db, a: dict) -> None:
    try:
        lesson = await lesson_for(db, a)
        for i in range(PARTS):
            if not _cached(lesson, i):
                await _tts(db, lesson, i)
    except Exception as e:  # noqa: BLE001
        log.warning("lesson prepare failed for %s: %s", a.get("id"), e)


def warm(db, a: dict) -> None:
    """Start writing the lesson + narration in the background (on assignment, or first open)."""
    nid = _node(a).get("id") or a["id"]
    t = _tasks.get(nid)
    if not t or t.done():
        _tasks[nid] = asyncio.create_task(_prepare(db, a))


def progress(a: dict) -> dict:
    p = a.get("lesson") or {}
    answers = p.get("answers") or [None] * PARTS
    return {"answers": answers, "score": sum(1 for x in answers if x is True), "done": all(x is not None for x in answers),
            "passed": bool(p.get("passed")), "completed_at": p.get("completed_at"), "attempts": p.get("attempts", 0), "redo_by": p.get("redo_by")}


def locked(a: dict) -> bool:
    """Question stays hidden until the lesson is passed (only for questions still waiting on the resident)."""
    return a.get("status") == "pending" and not (a.get("lesson") or {}).get("passed")


def build(db, get_user) -> APIRouter:
    r = APIRouter(prefix="/re", tags=["homework-lessons"])
    A = db[C["pillar_assignments"]]

    async def _mine(aid: str, token):
        res = await resident_for_token(db, token)
        a = await A.find_one({"id": aid, "resident_id": res["id"]}, {"_id": 0})
        if not a:
            raise HTTPException(status_code=404, detail="Lesson not found")
        return a

    @r.get("/portal/lessons/{aid}")
    async def get_lesson(aid: str, token: str = ""):
        a = await _mine(aid, token)
        lesson = await db[L].find_one({"node_id": _node(a).get("id") or a["id"]}, {"_id": 0})
        if not lesson:
            warm(db, a)
            return {"preparing": True}
        if not (a.get("lesson") or {}).get("started_at"):
            await A.update_one({"id": aid}, {"$set": {"lesson.started_at": now(), "lesson.answers": [None] * PARTS}})
            a = await A.find_one({"id": aid}, {"_id": 0})
        return {**_public(lesson), "progress": progress(a), "pass_mark": PASS}

    @r.get("/portal/lessons/{aid}/audio/{part}")
    async def lesson_audio(aid: str, part: int, token: str = "", range_: str | None = Header(None, alias="range")):
        from documents import get_object  # noqa: PLC0415
        a = await _mine(aid, token)
        if not 0 <= part < PARTS:
            raise HTTPException(status_code=404, detail="No such part")
        lesson = await lesson_for(db, a)
        path = _cached(lesson, part)
        data = (await asyncio.to_thread(get_object, path))[0] if path else await _tts(db, lesson, part)
        size, head = len(data), {"Accept-Ranges": "bytes", "Cache-Control": "private, max-age=86400"}
        m = re.match(r"bytes=(\d*)-(\d*)", range_ or "")
        if m and (m.group(1) or m.group(2)):
            start = int(m.group(1)) if m.group(1) else max(0, size - int(m.group(2)))
            end = min(int(m.group(2)), size - 1) if m.group(1) and m.group(2) else size - 1
            if start >= size or end < start:
                return Response(status_code=416, headers={"Content-Range": f"bytes */{size}"})
            return Response(content=data[start:end + 1], status_code=206, media_type="audio/mpeg",
                            headers={**head, "Content-Range": f"bytes {start}-{end}/{size}"})
        return Response(content=data, media_type="audio/mpeg", headers=head)

    @r.post("/portal/lessons/{aid}/answer")
    async def answer(aid: str, body: AnswerIn, token: str = ""):
        a = await _mine(aid, token)
        if not 0 <= body.part < PARTS:
            raise HTTPException(status_code=422, detail="No such part")
        p = progress(a)
        if p["passed"] or (p["done"] and not p["redo_by"]):
            raise HTTPException(status_code=409, detail="This lesson is already finished")
        if p["answers"][body.part] is not None:
            raise HTTPException(status_code=409, detail="You already answered this part")
        lesson = await lesson_for(db, a)
        chk = lesson["parts"][body.part]["check"]
        correct = body.answer == chk["answer"]
        if not isinstance((a.get("lesson") or {}).get("answers"), list):
            await A.update_one({"id": aid}, {"$set": {"lesson.answers": [None] * PARTS, "lesson.started_at": now()}})
        out = await A.update_one({"id": aid, f"lesson.answers.{body.part}": None}, {"$set": {f"lesson.answers.{body.part}": correct}})
        if not out.modified_count:
            raise HTTPException(status_code=409, detail="You already answered this part")
        a = await A.find_one({"id": aid}, {"_id": 0})
        p = progress(a)
        if p["done"] and not (a.get("lesson") or {}).get("completed_at"):
            passed = p["score"] >= PASS
            await A.update_one({"id": aid, "lesson.completed_at": None}, {"$set": {"lesson.passed": passed, "lesson.completed_at": now(), "lesson.score": p["score"], "lesson.redo_by": None},
                                             "$inc": {"lesson.attempts": 1}})
            a = await A.find_one({"id": aid}, {"_id": 0})
        return {"correct": correct, "answer": chk["answer"], "explain": chk.get("explain"), "progress": progress(a)}

    # ── Staff: results + redo ──
    @r.get("/residents/{rid}/lesson-results")
    async def results(rid: str, user=Depends(get_user)):
        await resident_for(db, user, rid)
        rows = await A.find({"resident_id": rid, "lesson.started_at": {"$exists": True}}, {"_id": 0, "id": 1, "pillar_id": 1, "program_week": 1, "status": 1,
                                                                                         "lesson": 1, "node_snapshot.question_text": 1}).sort("assigned_at", -1).to_list(100)
        return {"results": [{"id": x["id"], "pillar_id": x["pillar_id"], "program_week": x.get("program_week"), "status": x["status"],
                             "question": _node(x).get("question_text"), **progress(x)} for x in rows], "pass_mark": PASS}

    @r.post("/residents/{rid}/pillar-assignments/{aid}/lesson-redo")
    async def redo(rid: str, aid: str, user=Depends(get_user)):
        await resident_for(db, user, rid)
        a = await A.find_one({"id": aid, "resident_id": rid}, {"_id": 0})
        if not a:
            raise HTTPException(status_code=404, detail="Assignment not found")
        if a["status"] != "pending":
            raise HTTPException(status_code=409, detail="They already answered the question — a redo only applies before that")
        await A.update_one({"id": aid}, {"$set": {"lesson.answers": [None] * PARTS, "lesson.passed": False, "lesson.completed_at": None, "lesson.score": None,
                                                  "lesson.redo_by": actor(user), "lesson.redo_at": now()}})
        return {"ok": True}

    return r
