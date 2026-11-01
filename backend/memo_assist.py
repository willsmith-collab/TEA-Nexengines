"""Memo assist: talk a memo into text (Whisper) and get a grammar-and-wording fix (Claude) the writer approves before using.
Open to anyone signed in to write memos: staff/partners (desk JWT), contract vendors (cv_ token) and residents (rp_ token)."""
import asyncio
import io
import os
import uuid
from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, File, Header, HTTPException, Request, UploadFile
from pydantic import BaseModel, Field

COLL = "sys_memo_assist"
DAILY = 200
MAX_AUDIO = 24 * 1024 * 1024
SILENCE = {"you", "thank you", "thanks", "thanks for watching", "thank you for watching", "bye", "okay", "so", "uh", "um"}  # what Whisper "hears" in silence
SYSTEM = (
    "You fix the grammar, spelling, punctuation and wording of a short memo written by someone at The Exchange Alliance, a recovery-housing "
    "and workforce program. Keep the writer's meaning, tone, voice and every fact exactly: names, dates, times, amounts and numbers stay as written. "
    "Do not add new information, greetings, sign-offs or advice, and do not make it formal or longer. If it was spoken aloud, remove filler words "
    "(um, uh, like, you know) and false starts. Return ONLY the corrected memo text, nothing else.")


class PolishIn(BaseModel):
    text: str = Field(max_length=4000)


def build(db, get_user) -> APIRouter:
    r = APIRouter(prefix="/memo-assist", tags=["memo-assist"])

    async def who(authorization: str, request: Request) -> str:
        from presence import identify  # noqa: PLC0415
        if not authorization:
            raise HTTPException(status_code=401, detail="Not signed in")
        key = await identify(db, get_user, authorization, request, staff_view_ok=True)
        since = (datetime.now(timezone.utc) - timedelta(days=1)).isoformat()
        if await db[COLL].count_documents({"who": key, "at": {"$gte": since}}) >= DAILY:
            raise HTTPException(status_code=429, detail="Daily limit reached for memo help. Try again tomorrow.")
        return key

    async def log(key: str, kind: str, chars: int) -> None:
        await db[COLL].insert_one({"who": key, "kind": kind, "chars": chars, "at": datetime.now(timezone.utc).isoformat()})

    @r.post("/transcribe")
    async def transcribe(request: Request, audio: UploadFile = File(...), authorization: str = Header("")):
        from emergentintegrations.llm.openai import OpenAISpeechToText  # noqa: PLC0415
        key = await who(authorization, request)
        data = await audio.read()
        if not data:
            raise HTTPException(status_code=422, detail="No audio came through — try again")
        if len(data) > MAX_AUDIO:
            raise HTTPException(status_code=413, detail="That recording is too long — keep it under a few minutes")
        f = io.BytesIO(data)
        ext = (audio.filename or "memo.webm").rsplit(".", 1)[-1].lower()
        f.name = f"memo.{ext if ext in ('webm', 'mp4', 'm4a', 'mp3', 'wav', 'ogg', 'mpeg') else 'webm'}"
        try:
            res = await asyncio.wait_for(OpenAISpeechToText(api_key=os.environ["EMERGENT_LLM_KEY"]).transcribe(
                file=f, model="whisper-1", response_format="json", language="en"), timeout=90)
        except Exception as e:  # noqa: BLE001
            raise HTTPException(status_code=502, detail="Couldn't turn that into text right now. Try again in a minute.") from e
        text = (getattr(res, "text", "") or "").strip()
        if text.lower().strip(" .!") in SILENCE:
            text = ""
        await log(key, "transcribe", len(text))
        return {"text": text}

    @r.post("/polish")
    async def polish(body: PolishIn, request: Request, authorization: str = Header("")):
        from emergentintegrations.llm.chat import LlmChat, UserMessage  # noqa: PLC0415
        from resident_engine.reviews import MODEL  # noqa: PLC0415
        text = body.text.strip()
        if not text:
            raise HTTPException(status_code=422, detail="Write or say something first")
        key = await who(authorization, request)
        chat = LlmChat(api_key=os.environ["EMERGENT_LLM_KEY"], session_id=f"memofix-{uuid.uuid4().hex}", system_message=SYSTEM).with_model(*MODEL)
        try:
            fixed = (await asyncio.wait_for(chat.send_message(UserMessage(text=text)), timeout=45)).strip().strip('"').strip()
        except Exception as e:  # noqa: BLE001
            raise HTTPException(status_code=502, detail="Couldn't fix the wording right now. Try again in a minute.") from e
        await log(key, "polish", len(text))
        return {"text": fixed or text, "changed": bool(fixed) and fixed != text}

    return r
