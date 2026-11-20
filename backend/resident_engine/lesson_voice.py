"""Lesson narration voice: which voice reads homework lessons (super-admin switch), side-by-side samples, and ElevenLabs credit status."""
import asyncio
import logging
import os
import time

import requests
from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import Response
from pydantic import BaseModel

from .common import actor, is_super_admin, now

log = logging.getLogger("lesson_voice")
SARAH = "EXAVITQu4vr4xnSDxMaL"
VOICES = {
    "eleven:EXAVITQu4vr4xnSDxMaL": {"label": "Sarah · ElevenLabs (current quality)", "note": "Most natural · full credits", "credit_rate": 1.0},
    "eleven_flash:EXAVITQu4vr4xnSDxMaL": {"label": "Sarah · ElevenLabs Flash", "note": "Same voice · about half the credits", "credit_rate": 0.5},
    "openai_hd:coral": {"label": "OpenAI HD · Coral", "note": "No ElevenLabs credits · paid from Emergent balance", "credit_rate": 0.0},
}
DEFAULT = "eleven:EXAVITQu4vr4xnSDxMaL"
FALLBACK = "openai:coral"
LOW_PCT = 20
SAMPLE_TEXT = ("Hi, I'm here to walk you through today's lesson. Small promises, kept every single day, are how trust gets rebuilt. "
               "You don't have to be perfect. You just have to keep showing up, one honest step at a time.")
_cache: dict = {}


async def current_voice(db) -> str:
    hit = _cache.get("voice")
    if hit and hit[1] > time.time():
        return hit[0]
    doc = await db.app_settings.find_one({"key": "lesson_voice"}, {"_id": 0})
    v = (doc or {}).get("voice") if (doc or {}).get("voice") in VOICES else DEFAULT
    _cache["voice"] = (v, time.time() + 30)
    return v


async def speak_as(voice: str, text: str) -> bytes:
    """Record text in exactly this voice (raises on failure)."""
    kind, vid = voice.split(":")
    if kind.startswith("eleven"):
        from elevenlabs.client import AsyncElevenLabs  # noqa: PLC0415
        client = AsyncElevenLabs(api_key=os.environ["ELEVENLABS_API_KEY"], timeout=90)
        model = "eleven_flash_v2_5" if kind == "eleven_flash" else "eleven_multilingual_v2"
        data = b"".join([c async for c in client.text_to_speech.convert(text=text, voice_id=vid, model_id=model, output_format="mp3_44100_128")])
        if not data:
            raise RuntimeError("ElevenLabs returned no audio")
        return data
    from emergentintegrations.llm.openai import OpenAITextToSpeech  # noqa: PLC0415
    return await OpenAITextToSpeech(api_key=os.environ["EMERGENT_LLM_KEY"]).generate_speech(
        text=text, model="tts-1-hd" if kind == "openai_hd" else "tts-1", voice=vid)


def in_cooloff() -> bool:
    """After a failure, use the backup voice for 30 min instead of retrying the chosen one on every play."""
    return _cache.get("cooloff", 0) > time.time()


async def speak(db, text: str) -> tuple[bytes, str]:
    """Record in the chosen voice; if that fails, fall back to the basic OpenAI voice."""
    voice = await current_voice(db)
    if in_cooloff():
        return await speak_as(FALLBACK, text), FALLBACK
    try:
        return await speak_as(voice, text), voice
    except Exception as e:  # noqa: BLE001
        log.warning("narration in %s failed, falling back to OpenAI: %s", voice, e)
        _cache["cooloff"] = time.time() + 1800
        await db.app_settings.update_one({"key": "lesson_voice"}, {"$set": {"last_fallback_at": now(), "last_fallback_error": str(e)[:300]}}, upsert=True)
        return await speak_as(FALLBACK, text), FALLBACK


def _credits() -> dict:
    hit = _cache.get("credits")
    if hit and hit[1] > time.time():
        return hit[0]
    try:
        r = requests.get("https://api.elevenlabs.io/v1/user/subscription", headers={"xi-api-key": os.environ["ELEVENLABS_API_KEY"]}, timeout=15)
        r.raise_for_status()
        j = r.json()
        used, limit = j.get("character_count", 0), j.get("character_limit", 0) or 1
        left = max(limit - used, 0)
        out = {"ok": True, "tier": j.get("tier"), "used": used, "limit": limit, "left": left, "pct_left": round(left * 100 / limit, 1),
               "resets_at": j.get("next_character_count_reset_unix"), "low": left * 100 / limit < LOW_PCT, "low_pct": LOW_PCT}
    except Exception as e:  # noqa: BLE001
        log.warning("ElevenLabs credit check failed: %s", e)
        out = {"ok": False, "low": True, "low_pct": LOW_PCT, "error": "Couldn't reach ElevenLabs to check credits"}
    _cache["credits"] = (out, time.time() + (600 if out["ok"] else 60))
    return out


class VoiceIn(BaseModel):
    voice: str


def build(db, get_user) -> APIRouter:
    r = APIRouter(prefix="/re/lesson-voice", tags=["lesson-voice"])

    def require_sa(user=Depends(get_user)):
        if not is_super_admin(user) and not user.get("card_grant"):
            raise HTTPException(status_code=403, detail="Super admin only")
        return user

    @r.get("")
    async def status(user=Depends(require_sa)):  # noqa: ARG001
        doc = await db.app_settings.find_one({"key": "lesson_voice"}, {"_id": 0}) or {}
        return {"current": await current_voice(db), "voices": [{"key": k, **v} for k, v in VOICES.items()],
                "credits": await asyncio.to_thread(_credits), "last_fallback_at": doc.get("last_fallback_at"), "updated_by": doc.get("updated_by")}

    @r.get("/credits")
    async def credits(user=Depends(require_sa)):  # noqa: ARG001
        return await asyncio.to_thread(_credits)

    @r.get("/sample/{key}")
    async def sample(key: str, user=Depends(require_sa)):  # noqa: ARG001
        from documents import get_object, put_object  # noqa: PLC0415
        if key not in VOICES:
            raise HTTPException(status_code=404, detail="Unknown voice")
        path = f"nex-engines/lessons/samples/{key.replace(':', '-')}.mp3"
        try:
            data = (await asyncio.to_thread(get_object, path))[0]
        except Exception:  # noqa: BLE001
            try:
                lesson = await db.pillar_lessons.find_one({}, {"_id": 0, "parts.narration": 1}, sort=[("created_at", 1)])
                text = (lesson or {}).get("parts", [{}])[0].get("narration") or SAMPLE_TEXT
                data = await speak_as(key, text[:4000])
            except Exception as e:  # noqa: BLE001
                raise HTTPException(status_code=502, detail=f"Couldn't record this sample: {str(e)[:160]}") from e
            await asyncio.to_thread(put_object, path, data, "audio/mpeg")
        return Response(content=data, media_type="audio/mpeg", headers={"Cache-Control": "private, max-age=3600"})

    @r.put("")
    async def choose(body: VoiceIn, user=Depends(require_sa)):
        if body.voice not in VOICES:
            raise HTTPException(status_code=422, detail="Unknown voice")
        await db.app_settings.update_one({"key": "lesson_voice"}, {"$set": {"voice": body.voice, "updated_at": now(), "updated_by": actor(user)}}, upsert=True)
        _cache.pop("voice", None)
        return {"current": body.voice}

    return r
