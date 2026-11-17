"""Check-In Board: residents answer 10 weekly multiple-choice reflection questions (2 per pillar + 2 on their trajectory);
staff see every active resident's latest answers, score and check-in status in one board."""
from datetime import date, datetime, timedelta, timezone
from typing import List

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field

from .access import resident_scope
from .common import new_id, now
from .portal import acting_staff, resident_for_token, staff_stamp

ANS = "re_checkin_answers"
GROUPS = [("inner", "Inner Strength"), ("vocation", "Vocation & Life Skills"), ("spiritual", "Spiritual"), ("touchpoint", "Daily Touchpoint"), ("trajectory", "Trajectory")]
O = lambda *t: [{"id": c, "text": x, "score": 4 - i} for i, (c, x) in enumerate(zip("abcd", t))]  # noqa: E731
QUESTIONS = [
    {"no": 1, "group": "inner", "short": "Stress", "prompt": "This week, how well did you handle stress or hard moments?",
     "options": O("I stayed calm and worked through it", "Mostly okay, with a few rough spots", "I struggled a lot", "I felt overwhelmed most of the week")},
    {"no": 2, "group": "inner", "short": "Goals", "prompt": "How do you feel about the goals you're working on with your case manager?",
     "options": O("I made real progress this week", "I made a little progress", "I didn't move forward", "I feel stuck or lost")},
    {"no": 3, "group": "vocation", "short": "Work", "prompt": "How did work or your job search go this week?",
     "options": O("Great — I showed up and did my best", "Okay — I got through it", "Hard — I missed time or fell behind", "Not good — I'm worried about my job")},
    {"no": 4, "group": "vocation", "short": "Money", "prompt": "How confident do you feel handling your money right now?",
     "options": O("Very — I'm sticking to my plan and saving", "Somewhat — mostly on track", "Not very — money is tight and stressful", "Not at all — I'm falling behind")},
    {"no": 5, "group": "spiritual", "short": "Faith", "prompt": "How connected did you feel to your faith or purpose this week?",
     "options": O("Very connected — I prayed, read or served", "Somewhat connected", "A little distant", "Disconnected")},
    {"no": 6, "group": "spiritual", "short": "Peace", "prompt": "How at peace do you feel inside right now?",
     "options": O("At peace and grateful", "Mostly calm", "Restless or carrying some hurt", "Angry, hurt or empty")},
    {"no": 7, "group": "touchpoint", "short": "House", "prompt": "How did you do with house rules and your responsibilities this week?",
     "options": O("I kept every rule and did my part", "I mostly kept up", "I slipped on a few things", "I had real trouble with the rules")},
    {"no": 8, "group": "touchpoint", "short": "Housemates", "prompt": "How do you feel about the people you live with?",
     "options": O("Supported — we get along well", "Mostly fine", "Some tension or conflict", "I don't feel safe or welcome")},
    {"no": 9, "group": "trajectory", "short": "This week", "prompt": "Compared to last week, how is your life going?",
     "options": O("Better — I can see the change", "About the same, and that's okay", "About the same, and it's hard", "Worse than last week")},
    {"no": 10, "group": "trajectory", "short": "Hope", "prompt": "How hopeful are you about finishing the program and reaching your goals?",
     "options": O("Very hopeful — I know I'll make it", "Hopeful most days", "Unsure", "I'm thinking about giving up")},
]
BY_NO = {q["no"]: q for q in QUESTIONS}


class AnswersIn(BaseModel):
    answers: List[dict] = Field(min_length=10, max_length=10)


def normalize(answers: list, qs: list | None = None) -> list:
    by = {q["no"]: q for q in qs} if qs else BY_NO
    got = {}
    for a in answers:
        q = by.get(a.get("no"))
        opt = q and next((o for o in q["options"] if o["id"] == a.get("option")), None)
        if not opt:
            raise HTTPException(status_code=422, detail="Pick one answer for every question")
        got[q["no"]] = {"no": q["no"], "group": q["group"], "option": opt["id"], "text": opt["text"], "score": opt["score"],
                         "short": q.get("short"), "prompt": q.get("prompt")}
    if len(got) != 10:
        raise HTTPException(status_code=422, detail="Answer all 10 questions")
    return [got[n] for n in sorted(got)]


async def save_staff_answers(db, rid: str, checkin_id: str, rows: list, who: dict) -> None:
    """Answers a specialist recorded with the resident during a check-in count as that week's answers."""
    await db[ANS].update_one({"checkin_id": checkin_id}, {"$set": {"resident_id": rid, "answers": rows, "score": score(rows), "source": "staff", "recorded_by": who},
                                                         "$setOnInsert": {"id": new_id(), "submitted_at": now()}}, upsert=True)


def score(answers: list) -> int:
    return round((sum(a["score"] for a in answers) - 10) / 30 * 100)


def _ago(ts) -> int | None:
    return (datetime.now(timezone.utc) - datetime.fromisoformat(ts.replace("Z", "+00:00"))).days if ts else None


def build(db, get_user) -> APIRouter:
    r = APIRouter(prefix="/re", tags=["checkin-board"])

    async def _latest(rid: str, n: int = 1) -> list:
        return await db[ANS].find({"resident_id": rid}, {"_id": 0}).sort("submitted_at", -1).to_list(n)

    @r.get("/portal/resident/weekly-questions")
    async def mine(token: str = Query(...)):
        res = await resident_for_token(db, token)
        last = (await _latest(res["id"]) or [None])[0]
        nxt = last and (date.fromisoformat(last["submitted_at"][:10]) + timedelta(days=7)).isoformat()
        return {"questions": QUESTIONS, "groups": dict(GROUPS), "due": last is None or date.today().isoformat() >= nxt, "last": last, "next_on": nxt}

    @r.post("/portal/resident/weekly-questions")
    async def answer(body: AnswersIn, token: str = Query(...)):
        res = await resident_for_token(db, token)
        if not staff_stamp():
            raise HTTPException(status_code=403, detail="Your staff member records these answers with you during your check-in.")
        last = (await _latest(res["id"]) or [None])[0]
        if last and date.today() < date.fromisoformat(last["submitted_at"][:10]) + timedelta(days=7):
            raise HTTPException(status_code=409, detail="You've already answered this week's questions. New ones open 7 days after your last answers.")
        rows = normalize(body.answers)
        doc = {"id": new_id(), "resident_id": res["id"], "answers": rows, "score": score(rows), "submitted_at": now(), **staff_stamp()}
        await db[ANS].insert_one(dict(doc))
        doc.pop("_id", None)
        return doc

    @r.get("/checkin-questions")
    async def questions(user=Depends(get_user)):  # noqa: ARG001
        return {"questions": QUESTIONS, "groups": dict(GROUPS)}

    @r.get("/checkin-board")
    async def board(user=Depends(get_user)):
        res = await db.re_residents.find({"status": "active", **resident_scope(user)}, {"_id": 0, "id": 1, "first_name": 1, "last_name": 1, "preferred_name": 1, "intake_date": 1}).to_list(2000)
        ids = [x["id"] for x in res]
        cks, answers = {}, {}
        async for c in db.re_checkins.find({"resident_id": {"$in": ids}}, {"_id": 0, "id": 1, "resident_id": 1, "checkin_date": 1, "status": 1, "counted": 1,
                                                                           "completed_by": 1, "not_counted_reason": 1}).sort("checkin_date", -1):
            cks.setdefault(c["resident_id"], []).append(c)
        async for g in db[ANS].aggregate([{"$match": {"resident_id": {"$in": ids}}}, {"$sort": {"submitted_at": -1}},
                                          {"$group": {"_id": "$resident_id", "last": {"$push": {"answers": "$answers", "score": "$score", "submitted_at": "$submitted_at"}}}},
                                          {"$project": {"last": {"$slice": ["$last", 2]}}}]):
            answers[g["_id"]] = g["last"]
        today = date.today()
        rows = []
        for x in res:
            c = cks.get(x["id"], [])
            counted = next((k for k in c if k.get("counted")), None)
            since = counted and (today - date.fromisoformat(counted["checkin_date"])).days
            a = answers.get(x["id"], [])
            prev = {p["no"]: p["score"] for p in (a[1]["answers"] if len(a) > 1 else [])}
            start = (x.get("intake_date") or "")[:10]
            rows.append({"resident_id": x["id"], "name": f"{x.get('preferred_name') or x.get('first_name', '')} {x.get('last_name', '')}".strip(),
                         "program_day": (today - date.fromisoformat(start)).days + 1 if start else None, "last_checkin": c[0] if c else None,
                         "days_since_counted": since, "due": since is None or since >= 7, "never": not c,
                         "draft": next((k["id"] for k in c if k["status"] == "draft"), None),
                         "awaiting_review": any(k["status"] == "submitted" for k in c),
                         "too_soon": any(k["status"] != "draft" and k.get("counted") is False for k in c[:1]),
                         "answers": [{**p, "prev": prev.get(p["no"])} for p in a[0]["answers"]] if a else [],
                         "score": a[0]["score"] if a else None, "prev_score": a[1]["score"] if len(a) > 1 else None,
                         "answered_at": a[0]["submitted_at"] if a else None, "answers_due": not a or date.today() >= date.fromisoformat(a[0]["submitted_at"][:10]) + timedelta(days=7)})
        rows.sort(key=lambda z: (not z["due"], -(9999 if z["days_since_counted"] is None else z["days_since_counted"])))
        payouts = await db.fin_session_payouts.count_documents({"source": "weekly_checkin", "status": "draft"})
        tiles = {"never": sum(z["never"] for z in rows), "due": sum(z["due"] for z in rows), "draft": sum(bool(z["draft"]) for z in rows),
                 "awaiting_review": sum(z["awaiting_review"] for z in rows), "too_soon": sum(z["too_soon"] for z in rows),
                 "answers_due": sum(z["answers_due"] for z in rows), "payouts": payouts}
        return {"tiles": tiles, "rows": rows, "questions": [{k: q[k] for k in ("no", "group", "short", "prompt")} for q in QUESTIONS], "groups": GROUPS}

    return r
