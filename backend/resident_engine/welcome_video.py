"""Welcome tour watch tracking: counts only narration actually played (server caps each report by wall-clock time),
marks watched once at 90%, and lets staff mark it by hand with a note. Never touches the ledger or sessions."""
import asyncio
import io
import re
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from .access import is_sa, require_sa, resident_for
from .common import actor, new_id, now

THRESHOLD = 90.0
_DUR: dict = {}
EVENTS = "re_welcome_video_events"


async def durations() -> list:
    """Seconds of narration per step, read from the stored mp3s (cached per version)."""
    from mutagen.mp3 import MP3  # noqa: PLC0415

    from .welcome import STEPS, VERSION, audio  # noqa: PLC0415
    if VERSION not in _DUR:
        data = await asyncio.gather(*(audio(i) for i in range(len(STEPS))))
        _DUR[VERSION] = [round(MP3(io.BytesIO(b)).info.length, 2) for b in data]
    return _DUR[VERSION]


async def require_rewatch(db) -> bool:
    s = await db.re_settings.find_one({"key": "welcome_video"}, {"_id": 0})
    return bool((s or {}).get("require_rewatch"))


def _secs(a: str, b: str) -> float:
    return (datetime.fromisoformat(b) - datetime.fromisoformat(a)).total_seconds()


async def log(db, rid: str, event: str, progress=None, by=None, note=None) -> None:
    await db[EVENTS].insert_one({"id": new_id(), "resident_id": rid, "event": event, "progress": progress, "by": by, "note": note, "at": now()})


async def opened(db, res: dict) -> None:
    """Portal welcome load: start the wall-clock budget; archive the old version's record if the tour changed."""
    from .welcome import VERSION  # noqa: PLC0415
    st = {"welcome_video_session_at": now()}
    if res.get("welcome_video_version") and res["welcome_video_version"] != VERSION:
        old = {k: res.get(f"welcome_video_{k}") for k in ("version", "watched_at", "max_progress")}
        await db.re_residents.update_one({"id": res["id"]}, {"$push": {"welcome_video_history": old}})
        st.update(welcome_video_version=VERSION, welcome_video_watched_at=None, welcome_video_max_progress=0, welcome_video_played={}, welcome_video_position=None,
                  welcome_video_staff=None)
    await db.re_residents.update_one({"id": res["id"]}, {"$set": st})


def mine(res: dict) -> dict:
    return {"watched_at": res.get("welcome_video_watched_at"), "max_progress": res.get("welcome_video_max_progress") or 0,
            "played": res.get("welcome_video_played") or {}, "position": res.get("welcome_video_position")}


class ProgressIn(BaseModel):
    played: dict = Field(default_factory=dict)
    position: dict = Field(default_factory=dict)


async def record(db, res: dict, body: ProgressIn) -> dict:
    """Merge a device's per-step played seconds (highest wins), capped by real time elapsed since the last report."""
    from .welcome import VERSION  # noqa: PLC0415
    durs = await durations()
    ts = now()
    old = {int(k): float(v) for k, v in (res.get("welcome_video_played") or {}).items()}
    want = {}
    for k, v in (body.played or {}).items():
        try:
            i, s = int(k), float(v)
        except (TypeError, ValueError):
            continue
        if 0 <= i < len(durs) and s > old.get(i, 0):
            want[i] = min(s, durs[i]) - old.get(i, 0)
    since = max(res.get("welcome_video_last_report_at") or "", res.get("welcome_video_session_at") or "") or ts
    budget = max(0.0, _secs(since, ts)) * 1.1 + 3
    total_inc = sum(v for v in want.values() if v > 0)
    scale = min(1.0, budget / total_inc) if total_inc else 1.0
    played = {**old, **{i: round(old.get(i, 0) + max(0, v) * scale, 2) for i, v in want.items()}}
    progress = round(min(100.0, sum(played.values()) / (sum(durs) or 1) * 100), 1)
    best = max(progress, res.get("welcome_video_max_progress") or 0)
    st = {"welcome_video_played": {str(i): v for i, v in played.items()}, "welcome_video_max_progress": best, "welcome_video_version": VERSION,
          "welcome_video_last_report_at": ts}
    pos = body.position or {}
    if isinstance(pos.get("step"), int) and 0 <= pos["step"] < len(durs):
        st["welcome_video_position"] = {"step": pos["step"], "time": max(0.0, min(float(pos.get("time") or 0), durs[pos["step"]]))}
    watched = res.get("welcome_video_watched_at")
    if not watched and best >= THRESHOLD:
        watched = ts
        await log(db, res["id"], "watched", best)
    # earliest qualifying date wins across devices; never overwritten
    await db.re_residents.update_one({"id": res["id"]}, {"$set": st})
    if watched and not res.get("welcome_video_watched_at"):
        await db.re_residents.update_one({"id": res["id"], "welcome_video_watched_at": None}, {"$set": {"welcome_video_watched_at": watched}})
    return {"max_progress": best, "watched_at": watched, "counted": round(sum(max(0, v) * scale for v in want.values()), 2)}


async def video_status(db, ids: list) -> dict:
    """rid → {state: never|opened|watched, at, staff} for the Portal Access rows."""
    from .welcome import VERSION  # noqa: PLC0415
    rewatch = await require_rewatch(db)
    seen = set()
    for coll in ("re_portal_tokens", "resident_portal_tokens"):
        seen |= set(await db[coll].distinct("resident_id", {"resident_id": {"$in": ids}, "last_used_at": {"$ne": None}}))
    out = {}
    async for r in db.re_residents.find({"id": {"$in": ids}}, {"_id": 0, "id": 1, "welcome_video_watched_at": 1, "welcome_video_version": 1, "welcome_video_staff": 1,
                                                               "welcome_video_history": 1, "welcome_video_session_at": 1}):
        at, staff = r.get("welcome_video_watched_at"), r.get("welcome_video_staff")
        if at and rewatch and r.get("welcome_video_version") not in (None, VERSION):
            at, staff = None, None
        if not at and not rewatch:
            old = sorted(h["watched_at"] for h in r.get("welcome_video_history") or [] if h.get("watched_at"))
            at = old[0] if old else None
        state = "watched" if at else "opened" if (r["id"] in seen or r.get("welcome_video_session_at")) else "never"
        out[r["id"]] = {"state": state, "at": at, "staff": bool(staff and at == staff.get("at"))}
    return out


class MarkIn(BaseModel):
    note: str


class SettingsIn(BaseModel):
    require_rewatch: bool


def build(db, get_user) -> APIRouter:
    r = APIRouter(prefix="/re/welcome-video", tags=["welcome-video"])

    @r.post("/{rid}/mark")
    async def mark(rid: str, body: MarkIn, user=Depends(get_user)):
        from .welcome import VERSION  # noqa: PLC0415
        if user.get("role") == "partner_user":
            raise HTTPException(status_code=403, detail="Partners can't change this")
        res = await resident_for(db, user, rid)
        note = body.note.strip()
        if len(re.findall(r"[A-Za-z]", note)) < 5:
            raise HTTPException(status_code=422, detail="Write a note of at least 5 letters")
        if res.get("welcome_video_watched_at"):
            raise HTTPException(status_code=409, detail="Already marked watched")
        ts, who = now(), actor(user)
        await db.re_residents.update_one({"id": rid}, {"$set": {"welcome_video_watched_at": ts, "welcome_video_version": VERSION,
                                                                 "welcome_video_staff": {"by": who, "at": ts, "note": note}}})
        await log(db, rid, "staff_marked", res.get("welcome_video_max_progress"), who, note)
        return {"ok": True, "watched_at": ts}

    @r.get("/settings")
    async def settings(user=Depends(get_user)):
        return {"require_rewatch": await require_rewatch(db), "can_edit": is_sa(user)}

    @r.put("/settings")
    async def put_settings(body: SettingsIn, user=Depends(get_user)):
        require_sa(user, "change the welcome tour settings")
        await db.re_settings.update_one({"key": "welcome_video"}, {"$set": {"key": "welcome_video", "require_rewatch": body.require_rewatch, "by": actor(user), "at": now()}}, upsert=True)
        return {"ok": True}

    return r
