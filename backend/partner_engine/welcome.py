"""Partner welcome: a ~3 minute narrated, sales-style intro every partner must watch once on the TEA desktop; replayable."""
import asyncio
import hashlib

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import Response

from finance_engine.common import now
from resident_engine.welcome import narrate

VOICE, BACKUP = "openai_hd:nova", "openai:nova"
VERSION = "pw1"
S = lambda scene, kicker, title, text: {"scene": scene, "kicker": kicker, "title": title, "text": text}  # noqa: E731
STEPS = [
    S("cover", "Welcome, partner", "Welcome to The Exchange Alliance",
      "Welcome to The Exchange Alliance! Whether you're a clinical provider, a referring agent, a judicial representative, a local business, or a government partner, "
      "we are thrilled, truly thrilled, to have you here. You've just joined something special."),
    S("mission", "Our calling", "The Last, the Least, and the Lost",
      "Our motto and our calling is simple, yet powerful: Serving the Last, the Least, and the Lost. "
      "But real service takes more than a temporary hand-out. It takes real, sustainable infrastructure. And that's exactly what we've built."),
    S("journey", "One ecosystem", "From acute crisis to skilled professional",
      "The Exchange Alliance replaces fragmented social services with one single, high-accountability ecosystem. "
      "We take vulnerable, underemployed and justice-involved individuals from acute crisis, all the way to independent, tax-paying, skilled trade professionals."),
    S("c2c", "Commitment to Career", "The C2C Initiative",
      "At the heart of it all is our Commitment to Career Initiative, C2C. It's a step-down transition program that brings together supportive housing, "
      "peer accountability, clinical oversight, and real technical trade mastery. Community integration, workforce redevelopment, and long-term stability, all in one."),
    S("community", "Community & non-profit partners", "You build the foundation",
      "To our community and non-profit partners: you provide the vital clinical stabilization, the recovery foundations, and the community care. "
      "Everything else is built on what you do."),
    S("judicial", "Government & judicial partners", "You open the pathway",
      "To our government and judicial partners: you provide the legal pathways and the public trust. With strict daily structure and high-accountability tools like our "
      "Non-Compliance Notice, or NCN, system, we keep every individual compliant, gainfully employed, and equipped to break the cycle of recidivism for good."),
    S("business", "Trade & business partners", "You are the destination",
      "And to our local trade and business partners: you are the destination! You fill critical workforce shortages with disciplined, certified, "
      "and motivated professionals who are ready to build a better future, and ready to build it with you."),
    S("alliance", "Full visibility", "See the whole alliance",
      "We built this platform for one reason: to give you full visibility into our shared impact. Inside, you can explore who we are, "
      "see how we're organized, and connect with the referring agents and partner entities that make up our alliance."),
    S("kpi", "Complete transparency", "Real numbers, in real time",
      "And we believe in complete transparency. Your partner dashboard shows our core key performance indicators, live. "
      "Program retention, employment placement rates, and long-term stability. No guesswork, just results you can see."),
    S("residents", "Line of sight", "Follow every journey you start",
      "If you refer someone to us, you get a direct line of sight to that person. Follow their journey, track their milestones, "
      "and celebrate their financial and vocational wins. You'll see, step by step, exactly how your support is changing a life."),
    S("unity", "Better together", "No one can do this alone",
      "No single organization can solve complex community challenges alone. But when clinical care, judicial pathways, business opportunity "
      "and supportive housing come together under one unified framework, that's when true transformation happens."),
    S("finale", "Let's go", "Welcome to the Alliance",
      "So jump in! Explore the platform, engage with the data, and track the progress of the people you've entrusted to us. "
      "Thank you for your partnership, your trust, and your commitment to rebuilding lives, from the streets to stability. Welcome to The Exchange Alliance!"),
]
_warm: dict = {}


def _path(i: int) -> str:
    return f"nex-engines/partner-welcome/{VERSION}/{i}-{hashlib.sha1((VOICE + STEPS[i]['text']).encode()).hexdigest()[:12]}.mp3"


async def audio(i: int) -> bytes:
    return await narrate(_path(i), VOICE, BACKUP, STEPS[i]["text"])


async def _warm_all() -> None:
    for i in range(len(STEPS)):
        try:
            await audio(i)
        except Exception:  # noqa: BLE001
            pass


def build(db, get_user) -> APIRouter:
    r = APIRouter(prefix="/partner-welcome", tags=["partner-welcome"])

    async def _partner(user: dict):
        if user.get("role") != "partner_user":
            return None
        return await db.par_partners.find_one({"id": user.get("partner_id")}, {"_id": 0, "id": 1, "first_name": 1, "welcome_seen_at": 1})

    @r.get("")
    async def mine(user=Depends(get_user)):
        p = await _partner(user)
        if p is None and user.get("role") != "super_admin":
            raise HTTPException(status_code=403, detail="Partners only")
        if not _warm.get("task"):
            _warm["task"] = asyncio.create_task(_warm_all())
        return {"seen": not p or bool(p.get("welcome_seen_at")), "seen_at": (p or {}).get("welcome_seen_at"),
                "first_name": (p or {}).get("first_name") or (user.get("name") or "Partner").split(" ")[0], "version": VERSION, "steps": STEPS}

    @r.get("/audio/{i}")
    async def step_audio(i: int, user=Depends(get_user)):
        if user.get("role") not in ("partner_user", "super_admin"):
            raise HTTPException(status_code=403, detail="Partners only")
        if not 0 <= i < len(STEPS):
            raise HTTPException(status_code=404, detail="No such step")
        try:
            data = await audio(i)
        except Exception as e:  # noqa: BLE001
            raise HTTPException(status_code=502, detail="Couldn't load the narration. Try again.") from e
        return Response(content=data, media_type="audio/mpeg", headers={"Cache-Control": "private, max-age=86400"})

    @r.post("/seen")
    async def seen(user=Depends(get_user)):
        p = await _partner(user)
        if not p:
            raise HTTPException(status_code=403, detail="Partners only")
        ts = p.get("welcome_seen_at") or now()
        await db.par_partners.update_one({"id": p["id"]}, {"$set": {"welcome_seen_at": ts}})
        return {"ok": True, "seen_at": ts}

    return r
