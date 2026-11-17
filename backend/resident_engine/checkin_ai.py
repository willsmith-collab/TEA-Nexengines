"""AI-written weekly check-in questions: 10 follow-ups (2 per group) drawn from the resident's last weekly review, or their C2C baseline in week 1."""
import asyncio
import json
import os
import uuid
from datetime import datetime, timedelta, timezone

from emergentintegrations.llm.chat import LlmChat, UserMessage

from .checkin_board import GROUPS, QUESTIONS
from .common import now

MODEL = ("anthropic", "claude-sonnet-5-5")
ORDER = [g for g, _ in GROUPS for _ in (0, 1)]
TASKS: set = set()
SYSTEM = (
    "You write a resident's weekly check-in questions for a residential recovery and workforce program. A staff member reads each question "
    "aloud and taps the answer the resident gives. Use the SOURCE given (last week's staff review, or the resident's intake baseline) to write "
    "specific follow-up questions about what was raised there: watch items, money or job trouble, conduct, mood, goals, faith, housemates. "
    "Speak to the resident as 'you', plain warm words, one short sentence per question, no names of staff, never invent facts not in the SOURCE. "
    "Return ONLY a JSON array of exactly 10 objects in this group order: inner, inner, vocation, vocation, spiritual, spiritual, touchpoint, "
    "touchpoint, trajectory, trajectory (inner = Inner Strength, vocation = Vocation & Life Skills, spiritual = Spiritual, touchpoint = Daily "
    "Touchpoint: house, rules, housemates, trajectory = how life and hope are going). Each object: {\"group\": ..., \"short\": 1-2 word label of at most 12 characters, "
    "\"prompt\": the question, \"options\": [4 short first-person answers ordered best to worst]}."
)


async def _source(db, rid: str) -> tuple:
    rev = await db.re_resident_reviews.find_one({"resident_id": rid, "archived": {"$ne": True}}, {"_id": 0, "id": 1, "summary": 1, "note": 1, "reviewed_at": 1}, sort=[("reviewed_at", -1)])
    if rev and rev.get("summary"):
        return "last_review", {"id": rev["id"], "at": rev.get("reviewed_at")}, f"LAST WEEK'S REVIEW ({(rev.get('reviewed_at') or '')[:10]}):\n{rev['summary']}\nSTAFF NOTE: {rev.get('note') or '—'}"
    base = await db.c2c_baseline_records.find_one({"resident_id": rid}, {"_id": 0}, sort=[("completed_at", -1)])
    if base and base.get("answers"):
        rows = "\n".join(f"- {a.get('title') or a.get('question_no')}: now {a.get('current')} / goal {a.get('target')} · {a.get('narrative') or ''}" for a in base["answers"])
        return "baseline", {"at": base.get("completed_at")}, f"INTAKE BASELINE (current vs goal, 1-10, with the resident's own words):\n{rows}"
    return "standard", None, ""


def _valid(raw: str) -> list | None:
    try:
        arr = json.loads(raw[raw.index("["): raw.rindex("]") + 1])
    except ValueError:
        return None
    if not isinstance(arr, list) or len(arr) != 10:
        return None
    out = []
    for no, (q, g) in enumerate(zip(arr, ORDER), 1):
        opts = q.get("options") if isinstance(q, dict) else None
        if not (isinstance(opts, list) and len(opts) == 4 and all(isinstance(x, str) and x.strip() for x in opts) and str(q.get("prompt") or "").strip()):
            return None
        out.append({"no": no, "group": g, "short": str(q.get("short") or g).strip()[:24], "prompt": q["prompt"].strip()[:300],
                    "options": [{"id": c, "text": x.strip()[:160], "score": 4 - i} for i, (c, x) in enumerate(zip("abcd", opts))]})
    return out


async def write(db, cid: str, rid: str, name: str) -> None:
    kind, basis, text = await _source(db, rid)
    qs, err = None, None
    if text:
        try:
            chat = LlmChat(api_key=os.environ["EMERGENT_LLM_KEY"], session_id=f"ckq-{uuid.uuid4().hex}", system_message=SYSTEM).with_model(*MODEL)
            qs = _valid(await asyncio.wait_for(chat.send_message(UserMessage(text=f"RESIDENT: {name}\n{text}")), timeout=120))
            err = None if qs else "AI answer could not be read"
        except Exception as e:  # noqa: BLE001
            err = f"AI questions failed: {e}"
    if not qs:  # no source, or the AI failed: the standard questions are used (staff can retry from the form)
        await db.re_checkins.update_one({"id": cid}, {"$set": {"question_job": {"status": "failed", "error": err or "No review or baseline yet", "at": now()}}})
        return
    await db.re_checkins.update_one({"id": cid}, {"$set": {"question_set": qs, "question_source": kind, "question_basis": basis,
                                                           "question_job": {"status": "done", "at": now()}}})


async def for_checkin(db, rec: dict, res: dict) -> dict:
    """The check-in's question set; starts the AI writer the first time a draft check-in is opened."""
    base = {"groups": dict(GROUPS)}
    if rec.get("question_set"):
        return {**base, "status": "ready", "questions": rec["question_set"], "source": rec.get("question_source"), "basis": rec.get("question_basis")}
    if rec.get("status") != "draft" or rec.get("answers"):
        return {**base, "status": "ready", "questions": QUESTIONS, "source": "standard", "basis": None}
    job = rec.get("question_job") or {}
    if job.get("status") == "failed":
        return {**base, "status": "ready", "questions": QUESTIONS, "source": "standard", "basis": None, "error": job.get("error")}
    stale = job.get("status") == "running" and job.get("at", "") < (datetime.now(timezone.utc) - timedelta(minutes=4)).isoformat()
    if job.get("status") != "running" or stale:
        hit = await db.re_checkins.update_one({"id": rec["id"], "question_set": {"$exists": False}, "question_job.at": job.get("at")} if job else
                                              {"id": rec["id"], "question_set": {"$exists": False}, "question_job": {"$exists": False}},
                                              {"$set": {"question_job": {"status": "running", "at": now()}}})
        if hit.modified_count:
            name = f"{res.get('preferred_name') or res.get('first_name', '')} {res.get('last_name', '')}".strip()
            TASKS.add(t := asyncio.create_task(write(db, rec["id"], rec["resident_id"], name)))
            t.add_done_callback(TASKS.discard)
    return {**base, "status": "generating"}
