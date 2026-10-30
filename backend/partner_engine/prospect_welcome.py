"""Prospective-resident welcome: ~6 minute narrated tour partners play for a potential resident (on their desk, or via a texted link).
Watching is recorded on the referral questionnaire."""
import asyncio
import hashlib
import secrets

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import Response

from finance_engine.common import actor, now
from resident_engine.welcome import narrate

from .questionnaire import COL, plain

VOICE, BACKUP = "openai_hd:nova", "openai:nova"
VERSION = "rw1"
S = lambda scene, kicker, title, text: {"scene": scene, "kicker": kicker, "title": title, "text": text}  # noqa: E731
STEPS = [
    S("cover", "Welcome", "Welcome to your reset",
      "Welcome. Take a deep breath. Right here, right now, you are standing at the threshold of a complete life reset. If you're watching this, it means you've taken a brave step forward. "
      "You might be coming out of a clinical program, stepping down from recovery, or navigating a transition from the justice system."),
    S("reset", "Let's be clear", "Not charity. Not a holding cell.",
      "You might be asking yourself: is this just another program? Just another room with rules? Let's clear that up right away. No. This is not charity, and this is not a temporary holding cell. "
      "This is The Exchange Alliance, a launchpad built for one purpose: taking you from where you are today to becoming a skilled, independent, financially thriving leader of your own career!"),
    S("mission", "Our mission", "The Last, the Least, and the Lost",
      "Our foundational mission is Serving the Last, the Least, and the Lost. Here's what that means for you. We see your potential long before the world recognizes it. "
      "We don't look at your past. We look at your trajectory."),
    S("network", "One roof", "Everything you need, together",
      "Instead of throwing you into an unstructured environment where life can get overwhelming, we've built one unified community network. "
      "Housing, clinical support, legal advocacy, and direct trade pathways, all under one roof."),
    S("value", "An investment in you", "A seat valued at $45,000 a year",
      "We aren't here to manage you as a case. We invest in you like an emerging entrepreneur. When you step into our Commitment to Career Initiative, C2C, "
      "you step into a seat valued at forty-five thousand dollars a year in resources, protections, and professional mentorship."),
    S("immersion", "The C2C blueprint", "The 6-to-10 Immersion Protocol",
      "So how does it work? It starts with a high-velocity daily routine we call the 6-to-10 Immersion Protocol. A full, structured day of trade training, work hours, peer recovery, and life skills. "
      "It's demanding, and it's designed to be."),
    S("certs", "Real career power", "Certifications & job placement",
      "From day one, you get access to industry-recognized certifications like NCCER Core and OSHA-10. Not just a classroom: hands-on trade training, and direct job placement with trade partners "
      "who are waiting for people just like you. Certified, disciplined, and ready to work!"),
    S("wealth", "Build real wealth", "Your money, protected and growing",
      "We don't just help you land a job. We help you build real, long-term wealth. Your weekly housing and case management fees are clear and transparent. "
      "And automated guardrails make sure that as your paychecks grow, your money goes straight into your own dedicated savings."),
    S("graduate", "Walk away with more", "Credentials. Capital. Credit. A home.",
      "When you complete your stay, you won't just walk away with a certificate. You'll walk away with trade credentials, real savings in the bank, restored credit, and your own independent living space."),
    S("sanctuary", "Culture & structure", "A clean, safe, structured sanctuary",
      "We hold a high standard here. We enforce the One-Hour Rule and a clear Non-Compliance Notice, or NCN, system, because your home should feel like a sanctuary: clean, safe, structured, and respectful. "
      "When you wake up here, you wake up with purpose, and every resident is pushing each other to win."),
    S("pmc", "You're never alone", "A whole team behind you",
      "If you hit clinical setbacks, stress, or paperwork hurdles, you don't fight those battles alone. Our Project Management Committee, from clinical and mental health leads to life skills and legal advocacy, "
      "is right behind you to clear obstacles, navigate benefits, and keep you on track."),
    S("pillars", "Long-term future", "The 8 Pillars of Stability",
      "We measure success by long-term transformation. Through our 8 Pillars of Stability, we walk with you through housing, career placement, clinical wellness, financial literacy, credit restoration, and peer mentorship. "
      "We aim for an eighty percent long-term success and retention rate, and when you graduate, you join an alumni and trade network that keeps supporting you."),
    S("expect", "What we expect from you", "Know the commitment before you say yes",
      "Before you decide, here's exactly what you're signing up for. The program fee is three hundred dollars a week: one seventy-five for housing and one twenty-five for case management. "
      "You'll need to earn at least three hundred dollars a week, and part of every paycheck, up to five hundred dollars, goes into protected savings. "
      "You'll answer staff check-ins within one hour. You'll follow the 6-to-10 daily schedule. Each NCN carries a ten dollar restitution, and repeated NCNs lead to a PMC review and possible discharge. "
      "You'll agree to unannounced drug and alcohol testing at any time. And you'll consent to sharing your records with the agencies working on your behalf. "
      "It's a real commitment. Take your time, ask your referring agent any questions, and make the choice that's right for you."),
    S("finale", "Welcome home", "Welcome to The Exchange Alliance",
      "This is your fresh start. Leave the old doubts at the door. Bring your drive, bring your focus, and get ready to put in the work. We believe in who you are becoming, "
      "and we're ready to walk this path with you every single day. Welcome to the team. Welcome to stability. Welcome to The Exchange Alliance!"),
]
_warm: dict = {}
_sha = lambda t: hashlib.sha256(t.encode()).hexdigest()  # noqa: E731


def _path(i: int) -> str:
    return f"nex-engines/prospect-welcome/{VERSION}/{i}-{hashlib.sha1((VOICE + STEPS[i]['text']).encode()).hexdigest()[:12]}.mp3"


async def _audio_response(i: int) -> Response:
    if not 0 <= i < len(STEPS):
        raise HTTPException(status_code=404, detail="No such step")
    try:
        data = await narrate(_path(i), VOICE, BACKUP, STEPS[i]["text"])
    except Exception as e:  # noqa: BLE001
        raise HTTPException(status_code=502, detail="Couldn't load the narration. Try again.") from e
    return Response(content=data, media_type="audio/mpeg", headers={"Cache-Control": "private, max-age=86400"})


def _kick_warm():
    async def run():
        for i in range(len(STEPS)):
            try:
                await narrate(_path(i), VOICE, BACKUP, STEPS[i]["text"])
            except Exception:  # noqa: BLE001
                pass
    if not _warm.get("task"):
        _warm["task"] = asyncio.create_task(run())


def build(db, get_user, send_sms) -> APIRouter:
    r = APIRouter(tags=["prospect-welcome"])

    async def own_q(qid: str, user: dict) -> dict:
        q = await db[COL].find_one({"id": qid}, {"_id": 0})
        if not q or (user.get("role") == "partner_user" and q.get("partner_id") != user.get("partner_id")):
            raise HTTPException(status_code=404, detail="Questionnaire not found")
        return q

    @r.get("/prospect-welcome")
    async def desk(user=Depends(get_user)):
        _kick_warm()
        return {"first_name": "there", "version": VERSION, "steps": STEPS}

    @r.get("/prospect-welcome/audio/{i}")
    async def desk_audio(i: int, user=Depends(get_user)):
        return await _audio_response(i)

    @r.get("/prospect-welcome/site")
    async def site():
        """Public website: the same resident welcome, no login, nothing recorded."""
        _kick_warm()
        return {"first_name": "friend", "version": VERSION, "steps": STEPS}

    @r.get("/prospect-welcome/site/audio/{i}")
    async def site_audio(i: int):
        return await _audio_response(i)

    @r.post("/par/questionnaires/{qid}/welcome-watched")
    async def watched_in_person(qid: str, user=Depends(get_user)):
        await own_q(qid, user)
        rec = {"at": now(), "via": "in_person", "by": actor(user)}
        await db[COL].update_one({"id": qid}, {"$set": {"welcome_watched": rec}})
        return rec

    @r.post("/par/questionnaires/{qid}/welcome-link")
    async def text_link(qid: str, request: Request, user=Depends(get_user)):
        q = await own_q(qid, user)
        ref = plain(q).get("referral", {})
        if not ref.get("applicant_phone"):
            raise HTTPException(status_code=422, detail="Add the applicant's mobile phone in Section 1 first")
        token = secrets.token_urlsafe(24)
        origin = (request.headers.get("Origin") or request.headers.get("Referer") or str(request.base_url)).split("/admin")[0].rstrip("/")
        link = f"{origin}/welcome/{token}"
        res = await send_sms(ref["applicant_phone"], f"Hi {ref.get('applicant_first_name', '')}, here's your welcome video from The Exchange Alliance. "
                                                     f"Watch it before you decide: {link}", qid)
        status = res.get("status") if isinstance(res, dict) else None
        await db[COL].update_one({"id": qid}, {"$set": {"welcome_link": {"token_hash": _sha(token), "sent_at": now(), "sms_status": status}}})
        return {"link": link, "sms_status": status}

    async def by_token(token: str) -> dict:
        q = await db[COL].find_one({"welcome_link.token_hash": _sha(token)}, {"_id": 0})
        from datetime import datetime, timedelta, timezone  # noqa: PLC0415
        if q and datetime.fromisoformat(q["welcome_link"]["sent_at"]) < datetime.now(timezone.utc) - timedelta(days=30):
            q = None
        if not q:
            raise HTTPException(status_code=404, detail="This link isn't valid anymore. Ask your referring agent to resend it.")
        return q

    @r.get("/prospect-welcome/public/{token}")
    async def public(token: str):
        q = await by_token(token)
        _kick_warm()
        return {"first_name": plain(q).get("referral", {}).get("applicant_first_name") or "there", "version": VERSION, "steps": STEPS,
                "watched": bool((q.get("welcome_watched") or {}).get("at"))}

    @r.get("/prospect-welcome/public/{token}/audio/{i}")
    async def public_audio(token: str, i: int):
        await by_token(token)
        return await _audio_response(i)

    @r.post("/prospect-welcome/public/{token}/watched")
    async def public_watched(token: str):
        q = await by_token(token)
        rec = {"at": now(), "via": "own_phone"}
        await db[COL].update_one({"id": q["id"]}, {"$set": {"welcome_watched": rec}})
        return rec

    return r
