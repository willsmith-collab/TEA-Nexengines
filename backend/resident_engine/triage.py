"""Triage Review (Impact Flow step 02): each of the 3 PMCs sits down with a referred person and fills the triage questionnaire.
Once all 3 are in, the referral is ready to admit and place (step 03)."""
from typing import List, Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from .common import actor, now

PMC_EMAILS = ("will.s@theexchangealliance.com", "andrew.m@theexchangealliance.com", "heather@theexchangealliance.com")
COL = "re_triage_assessments"
O = lambda *t: [{"id": c, "text": x, "score": 4 - i} for i, (c, x) in enumerate(zip("abcd", t))]  # noqa: E731
QUESTIONS = [
    {"no": 1, "short": "Housing", "prompt": "Where are they staying right now?",
     "options": O("Safe, short-term place to stay", "With friends or family, unstable", "Shelter or car", "Street, jail release or no place at all")},
    {"no": 2, "short": "Recovery", "prompt": "Where are they with drugs or alcohol?",
     "options": O("Clean 90+ days or never an issue", "Clean 30–90 days", "Clean less than 30 days", "Still using / needs detox first")},
    {"no": 3, "short": "Structure", "prompt": "How willing are they to live by house rules, curfew and drug tests?",
     "options": O("Fully willing — asked good questions", "Willing, with a few concerns", "Hesitant", "Not willing")},
    {"no": 4, "short": "Work", "prompt": "How ready are they to work?",
     "options": O("Has work history and can start now", "Can work, needs help finding a job", "Limited work history or skills", "Not able to work right now")},
    {"no": 5, "short": "Legal", "prompt": "What is their legal situation?",
     "options": O("Nothing open", "Probation or parole, in good standing", "Open case or court dates coming", "Warrant or unresolved charges")},
    {"no": 6, "short": "Health", "prompt": "How stable is their physical and mental health?",
     "options": O("Stable — no concerns", "Stable with treatment or meds", "Needs care we can connect them to", "Needs more care than we can give")},
    {"no": 7, "short": "Motivation", "prompt": "How motivated are they to change their life?",
     "options": O("Very — clear goals and a reason why", "Motivated, still finding their goals", "Mostly here for a bed", "Pressured to come by someone else")},
    {"no": 8, "short": "Support", "prompt": "Who is in their corner?",
     "options": O("Healthy family, church or mentor support", "Some support", "Very little support", "Support people are a risk to them")},
]
BY_NO = {q["no"]: q for q in QUESTIONS}
RECS = {"accept": "Accept", "conditions": "Accept with conditions", "hold": "Hold — talk again", "decline": "Decline"}


class Answer(BaseModel):
    no: int
    option: str


class TriageIn(BaseModel):
    answers: List[Answer] = Field(min_length=len(QUESTIONS), max_length=len(QUESTIONS))
    recommendation: str
    notes: Optional[str] = Field(default="", max_length=4000)


def is_pmc(user: dict) -> bool:
    return (user.get("email") or "").lower() in PMC_EMAILS


async def pmcs(db) -> list:
    return await db.users.find({"email": {"$in": list(PMC_EMAILS)}}, {"_id": 0, "id": 1, "name": 1, "email": 1}).to_list(10)


async def done_by(db, referral_ids: list) -> dict:
    out: dict = {}
    async for a in db[COL].find({"referral_id": {"$in": referral_ids}}, {"_id": 0, "referral_id": 1, "pmc": 1, "recommendation": 1}):
        out.setdefault(a["referral_id"], []).append(a)
    return out


def build(db, get_user) -> APIRouter:
    r = APIRouter(prefix="/re/triage", tags=["triage"])

    @r.get("/questions")
    async def questions(user=Depends(get_user)):
        return {"questions": QUESTIONS, "recommendations": RECS, "pmcs": await pmcs(db), "me_pmc": is_pmc(user), "me_email": (user.get("email") or "").lower()}

    @r.get("/{referral_id}")
    async def get_triage(referral_id: str, user=Depends(get_user)):  # noqa: ARG001
        ref = await db.par_referrals.find_one({"id": referral_id}, {"_id": 0, "id": 1, "first_name": 1, "last_name": 1, "situation_summary": 1, "status": 1})
        if not ref:
            raise HTTPException(status_code=404, detail="Referral not found")
        rows = await db[COL].find({"referral_id": referral_id}, {"_id": 0}).sort("updated_at", 1).to_list(10)
        return {"referral": ref, "assessments": rows, "pmcs": await pmcs(db), "complete": len({a["pmc"]["email"] for a in rows}) >= len(PMC_EMAILS)}

    @r.put("/{referral_id}")
    async def save(referral_id: str, body: TriageIn, user=Depends(get_user)):
        if not is_pmc(user):
            raise HTTPException(status_code=403, detail="Only the 3 PMCs (Will Smith, Andrew McDonald, Heather Alexander) fill in the triage assessment")
        ref = await db.par_referrals.find_one({"id": referral_id}, {"_id": 0, "status": 1})
        if not ref or ref["status"] not in ("submitted", "reviewing", "accepted"):
            raise HTTPException(status_code=404, detail="Open referral not found")
        if body.recommendation not in RECS:
            raise HTTPException(status_code=422, detail="Pick a recommendation")
        got = {}
        for a in body.answers:
            q = BY_NO.get(a.no)
            opt = q and next((o for o in q["options"] if o["id"] == a.option), None)
            if not opt:
                raise HTTPException(status_code=422, detail="Pick one answer for every triage question")
            got[q["no"]] = {"no": q["no"], "option": opt["id"], "text": opt["text"], "score": opt["score"]}
        if len(got) != len(QUESTIONS):
            raise HTTPException(status_code=422, detail="Answer every triage question")
        rows = [got[n] for n in sorted(got)]
        me = actor(user)
        doc = {"referral_id": referral_id, "pmc": {"id": me.get("id"), "name": me.get("name"), "email": (user.get("email") or "").lower()}, "answers": rows,
               "score": round((sum(a["score"] for a in rows) - len(rows)) / (3 * len(rows)) * 100), "recommendation": body.recommendation,
               "notes": (body.notes or "").strip(), "updated_at": now()}
        await db[COL].update_one({"referral_id": referral_id, "pmc.email": doc["pmc"]["email"]}, {"$set": doc}, upsert=True)
        if ref["status"] == "submitted":
            await db.par_referrals.update_one({"id": referral_id, "status": "submitted"}, {"$set": {"status": "reviewing"}})
        return await get_triage(referral_id, user)

    return r
