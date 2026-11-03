"""Per-video narrator voices (Platform Showcase window): the homepage commercial and the demo tour each keep their own voice.
Changing one never changes another. The commercial re-records only its voiceover and re-mixes it over the same music + sound effects."""
import asyncio
import logging
import time

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import Response

log = logging.getLogger("media_voices")
COLL = "media_voices"
VOICES = ["onyx", "echo", "ash", "coral", "sage", "alloy", "nova", "shimmer"]
DEFAULT = {"commercial": "onyx"}
LABEL = {"commercial": "Homepage commercial", "tour": "Demo tour"}
TOUR_SLUGS = ("exchange-alliance", "acme-payments")
SAMPLE = "If you fund systems, fund the one that works. The Exchange Alliance."
_jobs: dict = {}


MIX_V = 3  # bump when the commercial mix levels change: older custom-voice renders are rebuilt


def soundtrack_path(voice: str) -> str:
    return f"nex-engines/commercial/soundtrack-{voice}-m{MIX_V}.mp3"


async def voice_for(db, video: str) -> str:
    d = await db[COLL].find_one({"key": video}, {"_id": 0, "voice": 1})
    if d:
        return d["voice"]
    if video == "tour":  # keep the tour on the voice it already uses, from now on separate from the Showcase
        from resident_engine.showcase import voice_of  # noqa: PLC0415
        v = await voice_of(db)
        await db[COLL].update_one({"key": "tour"}, {"$setOnInsert": {"key": "tour", "voice": v, "at": time.time()}}, upsert=True)
        return v
    return DEFAULT[video]


async def _render_commercial(db, voice: str) -> None:
    from documents import put_object  # noqa: PLC0415
    from scripts.commercial_build import render_voice  # noqa: PLC0415
    data = await render_voice(voice)
    await asyncio.to_thread(put_object, soundtrack_path(voice), data, "audio/mpeg")
    await db[COLL].update_one({"key": "commercial"}, {"$set": {"ready": voice, "ready_mix": MIX_V, "ready_at": time.time()}})


async def remix_if_stale(db) -> None:
    """A custom commercial voice rendered with older levels is rebuilt in the background; the default mix plays meanwhile."""
    d = await db[COLL].find_one({"key": "commercial"}, {"_id": 0}) or {}
    v = d.get("ready")
    if v and v != DEFAULT["commercial"] and d.get("ready_mix") != MIX_V and not _jobs.get("commercial"):
        asyncio.get_event_loop().create_task(_run(db, "commercial", v, v))


async def _render_tour() -> None:
    import server  # noqa: PLC0415
    for slug in TOUR_SLUGS:
        demo = await server._template_demo(slug)
        server._render_jobs[slug] = {"state": "running", "done": 0, "total": len(server._tour_steps(demo)), "error": None}
        await server._render_all_job(slug, demo)
        if server._render_jobs[slug]["state"] == "error":
            raise RuntimeError(server._render_jobs[slug]["error"])


async def _run(db, video: str, voice: str, prev: str) -> None:
    _jobs[video] = {"state": "running", "voice": voice, "error": None}
    try:
        await (_render_commercial(db, voice) if video == "commercial" else _render_tour())
        _jobs[video]["state"] = "done"
    except Exception as e:  # noqa: BLE001
        log.warning("voice render %s/%s failed: %s", video, voice, e)
        await db[COLL].update_one({"key": video}, {"$set": {"voice": prev}})  # visitors keep hearing the last good voice
        _jobs[video].update(state="error", error=str(e)[:300])


def build(db, get_user) -> APIRouter:
    from resident_engine.access import require_sa  # noqa: PLC0415
    r = APIRouter(tags=["media-voices"])

    @r.get("/sa/media-voices")
    async def status(user=Depends(get_user)):
        require_sa(user, "manage video voices")
        return {"voices": VOICES, "videos": [{"key": k, "label": LABEL[k], "voice": await voice_for(db, k), "job": _jobs.get(k)} for k in LABEL]}

    @r.put("/sa/media-voices/{video}/{voice}")
    async def set_voice(video: str, voice: str, user=Depends(get_user)):
        require_sa(user, "change a video's voice")
        if video not in LABEL or voice not in VOICES:
            raise HTTPException(status_code=422, detail="Unknown video or voice")
        if (_jobs.get(video) or {}).get("state") == "running":
            raise HTTPException(status_code=409, detail="That video is still re-recording — try again in a minute")
        prev = (await db[COLL].find_one({"key": video}, {"_id": 0, "ready": 1}) or {}).get("ready") or await voice_for(db, video)
        await db[COLL].update_one({"key": video}, {"$set": {"key": video, "voice": voice, "by": user.get("email"), "at": time.time()}}, upsert=True)
        _jobs[video] = {"state": "running", "voice": voice, "error": None}
        asyncio.get_event_loop().create_task(_run(db, video, voice, prev))
        return {"video": video, "voice": voice, "job": _jobs[video]}

    @r.get("/sa/media-voices/sample/{voice}")
    async def sample(voice: str, user=Depends(get_user)):
        require_sa(user, "preview a voice")
        if voice not in VOICES:
            raise HTTPException(status_code=422, detail="Unknown voice")
        from resident_engine.welcome import narrate  # noqa: PLC0415
        return Response(await narrate(f"nex-engines/media-voices/sample-{voice}.mp3", f"openai_hd:{voice}", "openai_hd:onyx", SAMPLE), media_type="audio/mpeg")

    @r.get("/public/commercial")
    async def public_info():
        d = await db[COLL].find_one({"key": "commercial"}, {"_id": 0}) or {}
        v = d.get("ready")
        custom = bool(v and v != DEFAULT["commercial"] and d.get("ready_mix") == MIX_V)
        return {"voice": v if custom else DEFAULT["commercial"], "custom": custom, "mix": MIX_V}

    @r.get("/public/commercial/soundtrack.mp3")
    async def public_soundtrack():
        from documents import get_object  # noqa: PLC0415
        d = await db[COLL].find_one({"key": "commercial"}, {"_id": 0}) or {}
        if not d.get("ready") or d.get("ready_mix") != MIX_V:
            raise HTTPException(status_code=404, detail="Default soundtrack is served with the website")
        data, _ = await asyncio.to_thread(get_object, soundtrack_path(d["ready"]))
        return Response(data, media_type="audio/mpeg", headers={"Cache-Control": "public, max-age=300"})

    return r
