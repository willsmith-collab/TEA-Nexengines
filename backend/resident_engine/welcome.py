"""Resident welcome tour: a ~4 minute narrated walk-through (Baseline + portal tabs) every resident must hear once, replayable from More."""
import asyncio
import hashlib
import logging

from fastapi import APIRouter, HTTPException, Query
from fastapi.responses import Response

from .common import now
from .lesson_voice import speak_as
from . import welcome_video as wv
from .portal import acting_staff, resident_for_token

log = logging.getLogger("welcome")
VOICE, BACKUP = "openai_hd:coral", "openai:coral"
VERSION = "w1"
S = lambda scene, focus, kicker, title, text: {"scene": scene, "focus": focus, "kicker": kicker, "title": title, "text": text}  # noqa: E731
STEPS = [
    S("cover", "", "Welcome", "Welcome to The Exchange Alliance",
      "Welcome to The Exchange Alliance. I'm so glad you're here. Over the next few minutes, I'll walk you through how your journey starts, "
      "and how to find your way around your portal. Take a breath, get comfortable, and listen in. This is your fresh start, and it begins right now."),
    S("baseline", "pillars", "Commitment to Career", "Why your Baseline matters",
      "Everything here is built around one promise: Commitment to Career. That means more than finding a job. It means building a life that can carry a career. "
      "A healthy body and mind, steady money, and a strong sense of purpose. Before we can help you build it, we need to know where you're starting from. That's what your Baseline is for."),
    S("baseline", "pillars", "Your Baseline", "30 questions, 3 parts of your life",
      "Your Baseline is thirty short questions across three parts of your life. Ten on Health, your mind and body. Ten on Wealth, your money, work and housing. "
      "And ten on Spiritual Growth, your purpose, your values and the people around you. Together, they give your team a clear, honest picture of you today."),
    S("baseline", "question", "How it works", "One area of your life at a time",
      "Each question shows you one area of your life, like sleep, savings, or the people you spend time with. Read it slowly. "
      "There are no right or wrong answers here, and nobody is grading you. The only thing that matters is that you are honest with yourself."),
    S("baseline", "now", "Step 1 · Now", "Where are you right now?",
      "First, you'll pick where you are right now, on a scale from one to ten. One means not at all. Ten means you're fully there. "
      "Don't pick the number you think we want to see. Pick the number that's true today. Starting low is not a bad thing. It just means you have room to grow."),
    S("baseline", "goal", "Step 2 · Goal", "Where do you want to be?",
      "Next, pick where you want to be. Your goal can never be lower than where you are now, so the numbers below your starting point will fade out. "
      "Dream a little here. This is the life you're working toward, and your team is going to help you get there."),
    S("baseline", "why", "Step 3 · Why", "Tell us in your own words",
      "Then, tell us why, in your own words. Write at least twenty characters, about one short sentence. What does this look like for you today? "
      "And what would getting there look like? These few words help your case manager understand your story, not just your numbers."),
    S("baseline", "progress", "Take your time", "Your answers save as you go",
      "The gold bar at the top shows how far along you are. Your answers save as you go, so if you need to stop, you can come right back to where you left off. "
      "When you finish all thirty, you'll get one last look to review and change anything before you send it."),
    S("baseline", "private", "Private & safe", "This is a safe place to tell the truth",
      "Your answers are private and safe. They're protected, and only you and The Exchange Alliance staff who support you can see them. "
      "They will never be used to judge you or held against you. This is a safe place to tell the truth."),
    S("baseline", "unlock", "Unlock your portal", "Set your starting line",
      "When all thirty questions are done, tap Set my starting line. That's the moment your portal unlocks. "
      "Let me show you what you'll find inside, so you know exactly where everything lives."),
    S("portal", "home", "Your portal · Home", "Home",
      "This is your Home tab. It greets you every day, shows your program day and how far along you are, and holds your PACT Life Pass and your room status. "
      "From here you can also book a class or session, and read memos from staff."),
    S("portal", "money", "Your portal · Money", "Money",
      "The Money tab is where you take control of your finances. Log each paycheck and decide where every dollar goes. "
      "Track your savings, ask to withdraw when you need it, and write down your expenses so you always know where your money went."),
    S("portal", "calendar", "Your portal · Calendar", "Calendar",
      "The Calendar tab keeps your life on schedule. Set your work week, and add appointments, court dates, classes, church and more. "
      "If two things overlap, the calendar will warn you, so you never double book yourself."),
    S("portal", "program", "Your portal · Program", "Program",
      "The Program tab is your growth plan. Open My Roadmap to see your three pillars, your progress and your milestones. "
      "Pillar tasks are your weekly reflection questions, and Homework holds short, narrated lessons you'll finish before each new question opens."),
    S("portal", "more", "Your portal · More", "More",
      "And the More tab holds your profile, your documents to read and sign, and the sign out button. "
      "You can also replay this welcome tour from here, any time you want a refresher."),
    S("cover", "leaders", "From TEA leadership", "We believe in you",
      "One last thing, from all of us in leadership at The Exchange Alliance. We believe in you. You didn't come this far by accident. "
      "Every honest answer and every small step counts. We're proud of you for starting, and we'll be right here beside you. Now, let's get started."),
]
_locks: dict = {}


def _path(i: int) -> str:
    return f"nex-engines/welcome/{VERSION}/{i}-{hashlib.sha1((VOICE + STEPS[i]['text']).encode()).hexdigest()[:12]}.mp3"


async def narrate(path: str, voice: str, backup: str, text: str) -> bytes:
    """Narration mp3 from object storage, recorded (and cached) on first use."""
    from documents import get_object, put_object  # noqa: PLC0415
    async with _locks.setdefault(path, asyncio.Lock()):
        try:
            return (await asyncio.to_thread(get_object, path))[0]
        except Exception:  # noqa: BLE001
            pass
        try:
            data = await speak_as(voice, text)
        except Exception as e:  # noqa: BLE001
            log.warning("narration %s in %s failed, using backup: %s", path, voice, e)
            return await speak_as(backup, text)
        await asyncio.to_thread(put_object, path, data, "audio/mpeg")
        return data


async def audio(i: int) -> bytes:
    return await narrate(_path(i), VOICE, BACKUP, STEPS[i]["text"])


async def warm() -> None:
    for i in range(len(STEPS)):
        try:
            await audio(i)
        except Exception as e:  # noqa: BLE001
            log.warning("welcome warm-up step %s failed: %s", i, e)


def build(db, get_user) -> APIRouter:  # noqa: ARG001
    r = APIRouter(prefix="/re/portal/resident/welcome", tags=["welcome"])

    @r.get("")
    async def mine(token: str = Query(...)):
        res = await resident_for_token(db, token)
        if not _locks.get("warming"):
            _locks["warming"] = asyncio.create_task(warm())
        if not acting_staff():
            await wv.opened(db, res)
            res = await db.re_residents.find_one({"id": res["id"]}, {"_id": 0})
        return {"seen": bool(res.get("welcome_seen_at")) or bool(acting_staff()), "seen_at": res.get("welcome_seen_at"), "first_name": res.get("preferred_name") or res.get("first_name"),
                "version": VERSION, "steps": STEPS, "video": wv.mine(res), "tracking": not acting_staff()}

    @r.post("/progress")
    async def progress(body: wv.ProgressIn, token: str = Query(...)):
        res = await resident_for_token(db, token)
        if acting_staff():
            return {"ok": True, "tracked": False}
        return {"ok": True, "tracked": True, **await wv.record(db, res, body)}

    @r.get("/audio/{i}")
    async def step_audio(i: int, token: str = Query(...)):
        await resident_for_token(db, token)
        if not 0 <= i < len(STEPS):
            raise HTTPException(status_code=404, detail="No such step")
        try:
            data = await audio(i)
        except Exception as e:  # noqa: BLE001
            raise HTTPException(status_code=502, detail="Couldn't load the narration. Try again.") from e
        return Response(content=data, media_type="audio/mpeg", headers={"Cache-Control": "private, max-age=86400"})

    @r.post("/seen")
    async def seen(token: str = Query(...)):
        res = await resident_for_token(db, token)
        ts = res.get("welcome_seen_at") or now()
        if not acting_staff():
            await db.re_residents.update_one({"id": res["id"]}, {"$set": {"welcome_seen_at": ts}})
        return {"ok": True, "seen_at": ts}

    return r
