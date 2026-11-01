"""GED Pathway (PACT Life Pass module, per-resident opt-in by a super admin): Launchpad orientation, diagnostic baseline scores,
5-step study roadmap with AI-made 15-minute 5+5+5 lessons, soft male narration, and a coach / case manager overview."""
import asyncio
import hashlib
import json
import logging
import os
import uuid
from datetime import date
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import Response
from pydantic import BaseModel, Field

from .access import history_entry, is_sa, resident_for
from .common import C, actor, now
from .portal import resident_for_token
from .welcome import narrate

log = logging.getLogger("ged")
P, L = "ged_progress", "ged_lessons"
MODEL = ("openai", "gpt-6-luna")
VOICE, BACKUP = "openai_hd:echo", "openai:echo"
SUBJECTS = {"math": "Mathematical Reasoning", "rla": "Reasoning Through Language Arts", "science": "Science", "social": "Social Studies"}
ORDER = list(SUBJECTS)
LAUNCHPAD = ["how_test", "calculator", "charts"]
TOPICS = {
    "math": ["Fractions, decimals and percents", "Ratios, rates and proportions", "Solving one-variable equations"],
    "rla": ["Finding the main idea and details", "Author's argument and evidence", "Grammar and sentence fixes"],
    "science": ["Reading science charts and tables", "The scientific method and experiments", "Cells and human body systems"],
    "social": ["The three branches of government", "Reading historical documents", "Supply, demand and the economy"],
}
STEPS = ["Complete Launchpad", "Take baseline test in first focus subject", "Complete targeted lesson modules", "Retake practice test (145+)", "Ready for official exam scheduling"]
SCRIPTS = {
    "welcome": "Welcome to your GED Pathway. I'm here with you every step. We'll start with the Launchpad, three short parts that show you how the test works. Take your time. You've got this.",
    "how_test": "The GED is taken on a computer. Let's practice the five kinds of questions you'll see. There's no grade here, just practice. Tap through each one at your own pace.",
    "calculator": "On the math test you get an on-screen calculator. Let's learn the keys that matter most: fractions, the fraction to decimal key, negative numbers, square roots, and exponents.",
    "charts": "Many questions give you a chart or a short paragraph. Let's practice reading a bar graph, a line chart, and finding the main idea. Look first, then answer.",
    "baseline": "Enter your GED Ready practice scores here. We'll start you with your strongest subject first, so you get a quick win and build momentum.",
    "right": "That's right. Nice work.",
    "wrong": "Not quite, and that's okay. Read the explanation, then keep going.",
    "learn_done": "Great job. Now let's try a few together.",
    "try_done": "You're doing great. Now it's time to prove it. No hints this time. Trust yourself.",
    "lesson_done": "Lesson complete. You earned your green check. I'm proud of you. Every lesson gets you closer.",
    "launchpad_done": "You finished the Launchpad. That's a real step. Next, enter your baseline scores.",
}
GEN_SYSTEM = (
    "You write GED prep micro-lessons for adults in a recovery and re-entry housing program, studying on a phone in the evening. "
    "Use warm, plain words at about a 7th-grade reading level. No LaTeX, no markdown, write math as plain text like 3/4, x^2, sqrt(16). "
    "Reply ONLY with JSON in this exact shape: {\"learn\": {\"headline\": str (max 8 words), \"big_idea\": str (max 2 short sentences), "
    "\"steps\": [{\"label\": str (2-4 words), \"text\": str (max 20 words)}] (3 or 4 items), \"example\": {\"problem\": str, \"steps\": [str] (2-4 short), \"answer\": str}, "
    "\"narration\": str (70-100 words, encouraging, explains the idea out loud)}, "
    "\"try\": [{\"q\": str, \"choices\": [4 str], \"answer\": int 0-3, \"hint\": str, \"explain\": str (why the answer is right, max 30 words)}] (exactly 3), "
    "\"prove\": [{\"q\": str, \"choices\": [4 str], \"answer\": int 0-3}] (exactly 5)}. Questions must match real GED style and difficulty, each with exactly one correct choice.")
_locks: dict = {}


def lessons_for(subject: str) -> list:
    return [{"id": f"{subject}-{i + 1}", "subject": subject, "order": i + 1, "title": t} for i, t in enumerate(TOPICS[subject])]


def band(score: Optional[int]) -> Optional[str]:
    return None if score is None else "red" if score <= 133 else "yellow" if score <= 144 else "green"


class ScoreIn(BaseModel):
    subject: str
    score: int = Field(ge=100, le=200)
    taken_on: Optional[str] = None


class SegmentIn(BaseModel):
    segment: str
    answers: Optional[list] = None


class FlagIn(BaseModel):
    done: bool


async def generate(db, lid: str) -> dict:
    hit = await db[L].find_one({"id": lid}, {"_id": 0})
    if hit:
        return hit
    subject, _, n = lid.rpartition("-")
    if subject not in TOPICS or not n.isdigit() or not 1 <= int(n) <= len(TOPICS[subject]):
        raise HTTPException(status_code=404, detail="Lesson not found")
    async with _locks.setdefault(lid, asyncio.Lock()):
        hit = await db[L].find_one({"id": lid}, {"_id": 0})
        if hit:
            return hit
        from emergentintegrations.llm.chat import LlmChat, UserMessage  # noqa: PLC0415
        title = TOPICS[subject][int(n) - 1]
        for attempt in range(2):
            try:
                chat = LlmChat(api_key=os.environ["EMERGENT_LLM_KEY"], session_id=f"ged-{uuid.uuid4().hex[:10]}", system_message=GEN_SYSTEM).with_model(*MODEL)
                out = await asyncio.wait_for(chat.send_message(UserMessage(text=f"GED subject: {SUBJECTS[subject]}\nLesson: {title}")), timeout=120)
                c = json.JSONDecoder(strict=False).raw_decode(out[out.index("{"):])[0]
                assert len(c["try"]) >= 2 and len(c["prove"]) >= 3 and all(0 <= q["answer"] < len(q["choices"]) for q in c["try"] + c["prove"])
                doc = {"id": lid, "subject": subject, "order": int(n), "title": title, "content": c, "model": "/".join(MODEL), "created_at": now()}
                await db[L].insert_one(dict(doc))
                return doc
            except Exception as e:  # noqa: BLE001
                log.warning("ged lesson %s generation attempt %s failed: %s", lid, attempt + 1, e)
        raise HTTPException(status_code=503, detail="This lesson is still being prepared. Please try again in a minute.")


async def warm(db) -> None:
    """Prepare all 12 lessons in the background so residents rarely wait on the first open."""
    for k in ORDER:
        for x in lessons_for(k):
            try:
                await generate(db, x["id"])
            except Exception as e:  # noqa: BLE001
                log.warning("ged warm %s failed: %s", x["id"], e)


async def progress(db, rid: str) -> dict:
    return await db[P].find_one({"resident_id": rid}, {"_id": 0}) or {"resident_id": rid, "launchpad": {}, "scores": [], "lessons": {}, "milestones": {}, "ready": None}


def summary(p: dict) -> dict:
    latest = {}
    for s in sorted(p.get("scores") or [], key=lambda x: (x.get("taken_on") or "", x.get("at") or "")):
        latest[s["subject"]] = s
    ordered = sorted(ORDER, key=lambda k: (k not in latest, -(latest[k]["score"] if k in latest else 0), ORDER.index(k)))
    focus = next((k for k in ordered if k in latest and latest[k]["score"] < 145), next((k for k in ordered if k in latest), None))
    subs = [{"key": k, "name": SUBJECTS[k], "score": latest.get(k, {}).get("score"), "band": band(latest.get(k, {}).get("score")),
             "taken_on": latest.get(k, {}).get("taken_on"), "attempts": sum(1 for s in p.get("scores") or [] if s["subject"] == k)} for k in ordered]
    lp_done = all(p.get("launchpad", {}).get(k) for k in LAUNCHPAD)
    ls = p.get("lessons") or {}
    lessons = {k: [{**x, "segments": {s: bool((ls.get(x["id"]) or {}).get(f"{s}_at")) for s in ("learn", "try", "prove")},
                    "done": bool((ls.get(x["id"]) or {}).get("completed_at")), "prove_score": (ls.get(x["id"]) or {}).get("prove_score")} for x in lessons_for(k)] for k in ORDER}
    fs = sorted([s for s in p.get("scores") or [] if s["subject"] == focus], key=lambda x: (x.get("taken_on") or "", x.get("at") or ""))
    auto = [lp_done, bool(focus), bool(focus) and all(x["done"] for x in lessons[focus]),
            len(fs) >= 2 and any(s["score"] >= 145 for s in fs[1:]), bool(p.get("ready"))]
    ms = p.get("milestones") or {}
    steps = [{"n": i + 1, "label": lbl, "done": auto[i] or bool(ms.get(str(i + 1))), "auto": auto[i], "marked": ms.get(str(i + 1))} for i, lbl in enumerate(STEPS)]
    return {"launchpad": {k: p.get("launchpad", {}).get(k) for k in LAUNCHPAD}, "launchpad_done": lp_done, "subjects": subs, "focus": focus,
            "focus_name": SUBJECTS.get(focus), "lessons": lessons, "steps": steps, "current_step": next((s["n"] for s in steps if not s["done"]), 6),
            "ready": p.get("ready"), "ready_eligible": any((s["score"] or 0) >= 145 for s in subs), "scores": p.get("scores") or []}


def build(db, get_user) -> APIRouter:
    r = APIRouter(tags=["ged-pathway"])

    async def me(token: Optional[str]) -> dict:
        if not token:
            raise HTTPException(status_code=401, detail="Missing portal token")
        res = await resident_for_token(db, token)
        if not res.get("ged_enabled"):
            raise HTTPException(status_code=404, detail="GED Pathway isn't turned on for you")
        return res

    async def save(rid: str, upd: dict, push: Optional[dict] = None):
        await db[P].update_one({"resident_id": rid}, {"$set": {**upd, "updated_at": now()}, **({"$push": push} if push else {}),
                                                      "$setOnInsert": {"resident_id": rid, "created_at": now()}}, upsert=True)

    async def add_score(rid: str, body: ScoreIn, who: dict):
        if body.subject not in SUBJECTS:
            raise HTTPException(status_code=422, detail="Unknown subject")
        when = body.taken_on or date.today().isoformat()
        try:
            if date.fromisoformat(when[:10]) > date.today():
                raise HTTPException(status_code=422, detail="The test date can't be in the future")
        except ValueError:
            raise HTTPException(status_code=422, detail="Use a real test date") from None
        await save(rid, {}, {"scores": {"id": uuid.uuid4().hex, "subject": body.subject, "score": body.score, "taken_on": when[:10], "entered_by": who, "at": now()}})

    @r.get("/lp/portal/resident/ged")
    async def state(token: Optional[str] = None):
        if not token:
            raise HTTPException(status_code=401, detail="Missing portal token")
        res = await resident_for_token(db, token)
        if not res.get("ged_enabled"):
            return {"enabled": False}
        if not _locks.get("warm"):
            _locks["warm"] = True
            asyncio.get_event_loop().create_task(warm(db))
        return {"enabled": True, **summary(await progress(db, res["id"]))}

    @r.post("/lp/portal/resident/ged/launchpad/{part}")
    async def launch(part: str, token: Optional[str] = None):
        res = await me(token)
        if part not in LAUNCHPAD:
            raise HTTPException(status_code=404, detail="Unknown Launchpad part")
        await save(res["id"], {f"launchpad.{part}": now()})
        return summary(await progress(db, res["id"]))

    @r.post("/lp/portal/resident/ged/scores")
    async def my_score(body: ScoreIn, token: Optional[str] = None):
        res = await me(token)
        await add_score(res["id"], body, {"kind": "resident", "name": f"{res.get('first_name', '')} {res.get('last_name', '')}".strip()})
        return summary(await progress(db, res["id"]))

    @r.get("/lp/portal/resident/ged/lessons/{lid}")
    async def lesson(lid: str, token: Optional[str] = None):
        res = await me(token)
        d = await generate(db, lid)
        c = d["content"]
        p = ((await progress(db, res["id"])).get("lessons") or {}).get(lid) or {}
        return {"id": lid, "title": d["title"], "subject": d["subject"], "subject_name": SUBJECTS[d["subject"]], "learn": c["learn"], "try": c["try"],
                "prove": [{"q": q["q"], "choices": q["choices"]} for q in c["prove"]], "progress": {s: bool(p.get(f"{s}_at")) for s in ("learn", "try", "prove")},
                "prove_score": p.get("prove_score")}

    @r.post("/lp/portal/resident/ged/lessons/{lid}/segment")
    async def segment(lid: str, body: SegmentIn, token: Optional[str] = None):
        res = await me(token)
        if body.segment not in ("learn", "try", "prove"):
            raise HTTPException(status_code=422, detail="Unknown segment")
        d = await generate(db, lid)
        k = f"lessons.{lid}"
        upd, out = {f"{k}.{body.segment}_at": now()}, {}
        if body.segment == "prove":
            key = [q["answer"] for q in d["content"]["prove"]]
            got = list(body.answers or [])
            right = [i < len(got) and got[i] == a for i, a in enumerate(key)]
            out = {"right": right, "correct": key, "score": sum(right), "of": len(key)}
            upd.update({f"{k}.prove_score": f"{sum(right)}/{len(key)}", f"{k}.prove_answers": got})
        if body.segment == "try":
            upd[f"{k}.try_results"] = body.answers or []
        await save(res["id"], upd)
        p = ((await progress(db, res["id"])).get("lessons") or {}).get(lid) or {}
        if all(p.get(f"{s}_at") for s in ("learn", "try", "prove")) and not p.get("completed_at"):
            await save(res["id"], {f"{k}.completed_at": now()})
        return {**out, "summary": summary(await progress(db, res["id"]))}

    @r.get("/lp/portal/resident/ged/audio/{key}")
    async def audio(key: str, token: Optional[str] = None):
        await me(token)
        if key in SCRIPTS:
            text = SCRIPTS[key]
        elif key.startswith("lesson-"):
            text = (await generate(db, key[7:]))["content"]["learn"].get("narration") or ""
        else:
            raise HTTPException(status_code=404, detail="Unknown audio")
        path = f"nex-engines/ged/{hashlib.sha1((VOICE + text).encode()).hexdigest()[:16]}.mp3"
        return Response(await narrate(path, VOICE, BACKUP, text[:4000]), media_type="audio/mpeg", headers={"Cache-Control": "private, max-age=86400"})

    # Staff: coach & case manager overview (anyone who can open the resident's file); the on/off switch is super admin only.
    @r.get("/re/residents/{rid}/ged")
    async def overview(rid: str, user=Depends(get_user)):
        res = await resident_for(db, user, rid)
        return {"enabled": bool(res.get("ged_enabled")), "enabled_at": res.get("ged_enabled_at"), "enabled_by": res.get("ged_enabled_by"),
                **summary(await progress(db, rid))}

    @r.put("/re/residents/{rid}/ged/enabled")
    async def toggle(rid: str, body: FlagIn, user=Depends(get_user)):
        res = await resident_for(db, user, rid)
        if not is_sa(user):
            raise HTTPException(status_code=403, detail="Only a Super Admin can turn the GED Pathway on or off")
        await db[C["residents"]].update_one({"id": rid}, {"$set": {"ged_enabled": body.done, "ged_enabled_at": now(), "ged_enabled_by": actor(user)},
                                                          "$push": {"history": history_entry(user, "ged_pathway", bool(res.get("ged_enabled")), body.done,
                                                                                             f"GED Pathway {'enabled' if body.done else 'disabled'}")}})
        return await overview(rid, user)

    @r.post("/re/residents/{rid}/ged/scores")
    async def staff_score(rid: str, body: ScoreIn, user=Depends(get_user)):
        await resident_for(db, user, rid)
        await add_score(rid, body, {"kind": "staff", **actor(user)})
        return await overview(rid, user)

    @r.put("/re/residents/{rid}/ged/milestones/{step}")
    async def milestone(rid: str, step: int, body: FlagIn, user=Depends(get_user)):
        await resident_for(db, user, rid)
        if not 1 <= step <= len(STEPS):
            raise HTTPException(status_code=404, detail="Unknown step")
        await save(rid, {f"milestones.{step}": {"at": now(), "by": actor(user)} if body.done else None})
        return await overview(rid, user)

    @r.put("/re/residents/{rid}/ged/ready")
    async def ready(rid: str, body: FlagIn, user=Depends(get_user)):
        res = await resident_for(db, user, rid)
        if body.done and not summary(await progress(db, rid))["ready_eligible"]:
            raise HTTPException(status_code=409, detail="A 145+ practice score is needed before flagging ready for the official exam")
        await save(rid, {"ready": {"at": now(), "by": actor(user)} if body.done else None})
        await db[C["residents"]].update_one({"id": rid}, {"$push": {"history": history_entry(user, "ged_ready", None, body.done,
                                                                                               "Ready for the official GED exam" if body.done else "GED ready flag removed")}})
        return await overview(res["id"], user)

    return r
