"""C2C Baseline: the 30-question starting self-assessment (Health · Wealth · Spiritual) that opens every resident's journey.
Residents must finish it before they can use their portal. Stored in c2c_baseline_records (same shape as the legacy import)."""
from datetime import datetime, timezone
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field

from .portal import resident_for_token
from .lp_common import portal_who as _portal_who

VERSION = "c2c-v1"
REC, DRAFT = "c2c_baseline_records", "c2c_baseline_drafts"
MIN_WHY = 20
PILLARS = {"health": "Health — Mind & Body", "wealth": "Wealth — Financial & Professional", "spiritual": "Spiritual Growth — Purpose, Values & Community"}
_Q = [
    ("health", "Physical Fitness & Stamina", "How strong and fit does your body feel day to day — walking, working, climbing stairs?"),
    ("health", "Daily Nutrition & Fueling", "How well are you eating — regular meals, real food, water instead of soda or energy drinks?"),
    ("health", "Sleep & Recovery Protocols", "How steady is your sleep — a regular bedtime and enough rest to work and think clearly?"),
    ("health", "Stress Regulation & Coping Mechanisms", "When stress or conflict hits, how well do you calm yourself and respond instead of react?"),
    ("health", "Medical & Preventive Self-Care", "How on top of your health are you — doctor visits, medications, dental and follow-ups?"),
    ("health", "Substance & Habit Management", "How in control are you of alcohol, drugs, nicotine or other habits that pull you backwards?"),
    ("health", "Daily Energy & Vitality", "How much energy and drive do you have to get through a full day?"),
    ("health", "Active Recreation & Movement", "How often do you move your body for fun or health — walking, biking, sports, the gym?"),
    ("health", "Mindfulness & Emotional Reset", "How often do you pause to check in with your feelings and reset — prayer, quiet time, journaling?"),
    ("health", "Body Image & Self-Respect", "How much do you respect and take care of yourself — hygiene, appearance, how you talk about yourself?"),
    ("wealth", "Vocational Career Path & Monthly Income", "How solid is your work right now — a steady job, enough monthly income, a path to grow?"),
    ("wealth", "Emergency Savings Cushion", "If something unexpected cost $500 tomorrow, how ready would you be?"),
    ("wealth", "Debt Elimination & Resolution", "How well are you handling what you owe — fines, court costs, child support, loans, back rent?"),
    ("wealth", "Monthly Budgeting Discipline", "How well do you plan and track where your money goes each month?"),
    ("wealth", "Credit Profile & Score Target", "How healthy is your credit — do you know your score and are you building it?"),
    ("wealth", "Permanent Independent Housing", "How close are you to a place of your own that you can afford and keep?"),
    ("wealth", "Mobility & Reliable Transportation", "How reliably can you get to work and appointments — license, car, bus pass, bike?"),
    ("wealth", "Professional Trade Certification & Skill Mastery", "How far along are you in a trade, certification or skill employers pay for?"),
    ("wealth", "Long-Term Asset Building & Investments", "How much are you building for the future — savings, retirement, things that grow in value?"),
    ("wealth", "Total Financial Autonomy", "How fully can you support yourself without needing to borrow, hustle or rely on others?"),
    ("spiritual", "Higher Purpose & Core Belief Alignment", "How clear are you on what you believe and why you're here — and do you live by it?"),
    ("spiritual", "Daily Spiritual Discipline", "How consistent are you with prayer, scripture, devotion or other daily spiritual practice?"),
    ("spiritual", "Uncompromising Core Values", "How well do you hold to your values — honesty, integrity — even when no one is watching?"),
    ("spiritual", "Positive Fellowship & Community Group", "How connected are you to a positive group — church, meetings, people who build you up?"),
    ("spiritual", "Emotional Healing & Freedom from Resentments", "How free are you from old hurts, anger and resentments that weigh you down?"),
    ("spiritual", "Service & Giving Back", "How often do you serve or help others without expecting anything back?"),
    ("spiritual", "Healthy Relationships & Firm Boundaries", "How healthy are your relationships — and how well do you say no to people who pull you down?"),
    ("spiritual", "Gratitude & Internal Calm", "How often do you feel grateful and at peace inside, even on hard days?"),
    ("spiritual", "Mentorship & Ongoing Accountability", "How much do you have someone who mentors you and keeps you accountable?"),
    ("spiritual", "Character Legacy & Personal Impact", "How proud would you be of the example and legacy you're leaving for family and community?"),
]
QUESTIONS = [{"question_no": i + 1, "pillar": p, "pillar_label": PILLARS[p], "title": t, "prompt": q} for i, (p, t, q) in enumerate(_Q)]


class AnswerIn(BaseModel):
    question_no: int = Field(ge=1, le=30)
    current: Optional[int] = Field(None, ge=1, le=10)
    target: Optional[int] = Field(None, ge=1, le=10)
    narrative: str = Field("", max_length=2000)


class AnswersIn(BaseModel):
    answers: list[AnswerIn] = Field(max_length=30)


def summarize(answers: list) -> dict:
    out = {}
    for p, label in PILLARS.items():
        rows = [a for a in answers if a["pillar"] == p]
        avg = lambda k: round(sum(a[k] for a in rows) / len(rows), 1) if rows else 0  # noqa: E731
        out[p] = {"label": label, "avg_current": avg("current"), "avg_target": avg("target"), "avg_gap": avg("gap"), "questions": len(rows)}
    return out


async def current(db, rid: str) -> Optional[dict]:
    return await db[REC].find_one({"resident_id": rid, "superseded_at": None}, {"_id": 0}, sort=[("completed_at", -1)])


def build(db, get_user) -> APIRouter:
    r = APIRouter(prefix="/re", tags=["baseline"])

    async def me(token: str):
        return await resident_for_token(db, token)

    @r.get("/baseline/questions")
    async def questions():
        return {"version": VERSION, "pillars": PILLARS, "questions": QUESTIONS, "min_why": MIN_WHY}

    @r.get("/portal/resident/baseline")
    async def mine(token: str = Query(...)):
        res = await me(token)
        rec = await current(db, res["id"])
        draft = await db[DRAFT].find_one({"resident_id": res["id"]}, {"_id": 0}) or {}
        return {"required": rec is None, "record": rec, "draft": draft.get("answers") or [], "questions": QUESTIONS, "pillars": PILLARS,
                "min_why": MIN_WHY, "first_name": res.get("preferred_name") or res.get("first_name")}

    @r.put("/portal/resident/baseline/draft")
    async def save_draft(body: AnswersIn, token: str = Query(...)):
        res = await me(token)
        if await current(db, res["id"]):
            raise HTTPException(status_code=409, detail="Your baseline is already done")
        ts = datetime.now(timezone.utc).isoformat()
        await db[DRAFT].update_one({"resident_id": res["id"]}, {"$set": {"answers": [a.model_dump() for a in body.answers], "updated_at": ts}}, upsert=True)
        return {"ok": True, "saved_at": ts}

    @r.post("/portal/resident/baseline")
    async def submit(body: AnswersIn, token: str = Query(...)):
        res = await me(token)
        if await current(db, res["id"]):
            raise HTTPException(status_code=409, detail="Your baseline is already done")
        got = {a.question_no: a for a in body.answers}
        missing = [q["question_no"] for q in QUESTIONS if not (got.get(q["question_no"]) and got[q["question_no"]].current and got[q["question_no"]].target
                                                               and len(got[q["question_no"]].narrative.strip()) >= MIN_WHY)]
        if missing:
            raise HTTPException(status_code=422, detail=f"Finish question{'s' if len(missing) > 1 else ''} {', '.join(map(str, missing[:8]))}{'…' if len(missing) > 8 else ''}: "
                                                        f"pick both numbers and write at least {MIN_WHY} characters about why.")
        bad = [n for n, a in got.items() if a.target < a.current]
        if bad:
            raise HTTPException(status_code=422, detail=f"Your goal can't be lower than where you are now (question {bad[0]}).")
        ts = datetime.now(timezone.utc)
        answers = [{"question_no": q["question_no"], "pillar": q["pillar"], "title": q["title"], "current": got[q["question_no"]].current,
                    "target": got[q["question_no"]].target, "gap": got[q["question_no"]].target - got[q["question_no"]].current,
                    "narrative": " ".join(got[q["question_no"]].narrative.split())} for q in QUESTIONS]
        rec = {"id": __import__("uuid").uuid4().hex, "version": VERSION, "resident_id": res["id"], "completed_at": ts.isoformat(), "completion_date": ts.date().isoformat(),
               "completed_by": _portal_who(res, {"kind": "resident", "id": res["id"], "email": res.get("email")}), "answers": answers, "pillar_summary": summarize(answers),
               "data_points": 90, "superseded_at": None}
        await db[REC].insert_one(dict(rec))
        await db[DRAFT].delete_one({"resident_id": res["id"]})
        snap = {"version": VERSION, "completed_at": rec["completed_at"], "completed_by": "resident", "pillar_summary": rec["pillar_summary"], "answers": answers}
        await db.re_residents.update_one({"id": res["id"]}, {"$set": {"baseline_completed_at": rec["completed_at"], "roadmap.baseline": snap,
                                                                     "roadmap.source": (res.get("roadmap") or {}).get("source") or "tea"}})
        return {"ok": True, "record": rec}

    class StaffAnswer(BaseModel):
        question_no: int = Field(ge=1, le=30)
        current: int = Field(ge=1, le=10)
        target: int = Field(ge=1, le=10)

    class StaffAnswersIn(BaseModel):
        answers: list[StaffAnswer] = Field(max_length=30)

    @r.patch("/residents/{rid}/baseline/answers")
    async def staff_edit(rid: str, body: StaffAnswersIn, user=Depends(get_user)):
        rec = await current(db, rid)
        legacy = None
        if not rec:
            legacy = ((await db.re_residents.find_one({"id": rid}, {"_id": 0, "roadmap.baseline": 1})) or {}).get("roadmap", {}).get("baseline")
            if not legacy:
                raise HTTPException(status_code=404, detail="This resident hasn't completed the baseline yet")
            rec = legacy
        by_no = {a.question_no: a for a in body.answers}
        who = {"id": user.get("id"), "name": user.get("name") or user.get("email"), "email": user.get("email"), "kind": "staff"}
        changes, answers = [], []
        for a in rec["answers"]:
            e = by_no.get(a["question_no"])
            if e and (e.current != a["current"] or e.target != a["target"]):
                changes.append({"question_no": a["question_no"], "from": {"current": a["current"], "target": a["target"]}, "to": {"current": e.current, "target": e.target}})
                a = {**a, "current": e.current, "target": e.target, "gap": e.target - e.current}
            answers.append(a)
        if changes and legacy:
            ts = datetime.now(timezone.utc).isoformat()
            await db.re_residents.update_one({"id": rid}, {"$set": {"roadmap.baseline.answers": answers, "roadmap.baseline.pillar_summary": summarize(answers) if all("pillar" in x for x in answers) else legacy.get("pillar_summary"),
                                                                    "roadmap.baseline.edited_at": ts, "roadmap.baseline.edited_by": who},
                                                           "$push": {"roadmap.baseline.edits": {"at": ts, "by": who, "changes": changes}}})
            return {"ok": True, "changed": len(changes), "record": None}
        if changes:
            ts = datetime.now(timezone.utc).isoformat()
            await db[REC].update_one({"id": rec["id"]} if rec.get("id") else {"resident_id": rid, "completed_at": rec["completed_at"]},
                                     {"$set": {"answers": answers, "pillar_summary": summarize(answers), "edited_at": ts, "edited_by": who},
                                      "$push": {"edits": {"at": ts, "by": who, "changes": changes}}})
            await db.re_residents.update_one({"id": rid, "roadmap.baseline.completed_at": rec["completed_at"]},
                                             {"$set": {"roadmap.baseline.answers": [{k: v for k, v in a.items() if not k.startswith("narrative")} for a in answers], "roadmap.baseline.pillar_summary": summarize(answers),
                                                       "roadmap.baseline.edited_at": ts, "roadmap.baseline.edited_by": who}})
        return {"ok": True, "changed": len(changes), "record": await current(db, rid)}

    @r.get("/residents/{rid}/baseline")
    async def staff_view(rid: str, user=Depends(get_user)):  # noqa: ARG001
        if not await db.re_residents.find_one({"id": rid}, {"_id": 1}):
            raise HTTPException(status_code=404, detail="Resident not found")
        rows = await db[REC].find({"resident_id": rid}, {"_id": 0}).sort("completed_at", -1).to_list(20)
        draft = await db[DRAFT].find_one({"resident_id": rid}, {"_id": 0, "answers": 1, "updated_at": 1})
        done = sum(1 for a in (draft or {}).get("answers", []) if a.get("current") and a.get("target") and len((a.get("narrative") or "").strip()) >= MIN_WHY)
        return {"current": next((x for x in rows if not x.get("superseded_at")), None), "history": rows, "in_progress": {"answered": done, "of": 30, "updated_at": (draft or {}).get("updated_at")} if draft else None}

    return r
