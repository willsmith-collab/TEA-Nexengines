"""Resident Review (the touchpoint): AI summary of a resident's last 3/7/14/30 days. Staff generate a draft, add a note, save.
A saved review counts as that resident's weekly touchpoint on the Pillar Board."""
import asyncio
import os
import uuid
from datetime import datetime, timedelta, timezone

from emergentintegrations.llm.chat import LlmChat, UserMessage
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel

from .common import C, actor, get_or_404, new_id, now

MODEL = ("anthropic", "claude-sonnet-5-5")
WINDOWS = (3, 7, 14, 30)
REVIEWS = "re_resident_reviews"
SYSTEM = (
    "You write staff touchpoint reviews for a residential recovery and workforce program. Be factual, specific and brief. "
    "Use ONLY the data given; never invent events. Use dates like 'Sep 29'. Write plain text with exactly these four sections, each "
    "starting on its own line with the label: 'Overall read:' (one or two sentences), 'Conduct:' (each demerit with date, points, "
    "infraction, and whether voided; incidents), 'Notes highlights:' (case notes, pillar answers and staff responses, homework, memos — "
    "quote short resident phrases that matter), 'Watch items:' (concrete follow-ups for staff). If a section has nothing, say so in one line."
)


class GenerateIn(BaseModel):
    days: int


class SaveIn(BaseModel):
    days: int
    summary: str
    counts: dict = {}
    note: str = ""


def _clip(s, n=400):
    s = (s or "").strip().replace("\n", " ")
    return s if len(s) <= n else s[:n] + "…"


async def gather(db, rid: str, days: int) -> tuple[dict, str]:
    since = (datetime.now(timezone.utc) - timedelta(days=days)).isoformat()
    day = since[:10]
    q = lambda f: {"resident_id": rid, f: {"$gte": since}}  # noqa: E731
    notes = await db[C["case_notes"]].find({**q("created_at"), "category": {"$ne": "memo"}}, {"_id": 0}).sort("created_at", 1).to_list(300)
    conduct = await db[C["conduct_ledger"]].find(q("incident_at"), {"_id": 0}).sort("incident_at", 1).to_list(200)
    incidents = await db[C["incidents"]].find({"resident_ids": rid, "incident_date": {"$gte": day}}, {"_id": 0}).sort("incident_date", 1).to_list(200)
    answers = await db[C["pillar_assignments"]].find({"resident_id": rid, "$or": [{"submitted_at": {"$gte": since}},
                                                     {"staff_response_at": {"$gte": since}}]}, {"_id": 0}).to_list(200)
    homework = await db[C["homework_tasks"]].find({"resident_id": rid, "$or": [{"verified_at": {"$gte": since}}, {"status": "overdue"}]},
                                                  {"_id": 0}).to_list(200)
    memos = await db[C["memos"]].find(q("created_at"), {"_id": 0}).to_list(100)
    by_cat = {}
    for n in notes:
        by_cat[n.get("category") or "general"] = by_cat.get(n.get("category") or "general", 0) + 1
    live = [c for c in conduct if not c.get("voided")]
    counts = {"notes": len(notes), "notes_by_category": by_cat, "demerits": len(live), "demerit_points": sum(c.get("points") or 0 for c in live),
              "voided_demerits": len(conduct) - len(live), "incidents": len(incidents), "pillar_answers": len(answers),
              "homework_verified": sum(1 for h in homework if h.get("verified_at", "") >= since),
              "homework_overdue": sum(1 for h in homework if h.get("status") == "overdue"), "memos": len(memos)}
    lines = [f"WINDOW: last {days} days (since {day})"]
    lines += ["CASE NOTES:"] + [f"- {n['created_at'][:10]} [{n.get('category')}] {(n.get('author') or {}).get('name', '')}: {_clip(n.get('body'))}" for n in notes] or []
    lines += ["DEMERITS:"] + [f"- {c['incident_at'][:10]} {c.get('infraction_label')} · {c.get('points')} pts · {c.get('tier_label', '')}"
                              f"{' · VOIDED' if c.get('voided') else ''} · {_clip(c.get('notes'), 200)}" for c in conduct]
    lines += ["INCIDENTS:"] + [f"- {i['incident_date']} {i.get('incident_type')} ({i.get('severity') or 'n/a'}): {_clip(i.get('summary') or i.get('description'))}"
                               for i in incidents]
    lines += ["PILLAR ANSWERS:"] + [f"- {a['pillar_id']} wk {a['program_week']} · {a['status']} · Q: {_clip(a['node_snapshot'].get('question_text'), 160)} · "
                                    f"answer {(a.get('selected_option') or {}).get('letter', '-')}: {_clip(a.get('resident_reason'), 300)} · staff: {_clip(a.get('staff_response'), 200)}"
                                    for a in answers]
    lines += ["HOMEWORK:"] + [f"- {h.get('pillar_id')} wk {h.get('program_week')} · {h.get('status')} · {_clip(h.get('title'), 120)}" for h in homework]
    lines += ["MEMOS:"] + [f"- {m['created_at'][:10]} {m.get('subject')}: {_clip(m.get('body'), 200)} ({len(m.get('replies') or [])} replies)" for m in memos]
    return counts, "\n".join(lines)


def build(db, get_user) -> APIRouter:
    r = APIRouter(prefix="/re", tags=["resident-reviews"])

    @r.post("/residents/{rid}/reviews/generate")
    async def generate(rid: str, body: GenerateIn, user=Depends(get_user)):  # noqa: ARG001
        if body.days not in WINDOWS:
            raise HTTPException(status_code=422, detail=f"days must be one of {list(WINDOWS)}")
        res = await get_or_404(db, "residents", rid, "Resident")
        counts, data = await gather(db, rid, body.days)
        name = f"{res.get('first_name', '')} {res.get('last_name', '')}".strip()
        chat = LlmChat(api_key=os.environ["EMERGENT_LLM_KEY"], session_id=f"review-{uuid.uuid4().hex}",
                       system_message=SYSTEM).with_model(*MODEL)
        try:
            text = (await asyncio.wait_for(chat.send_message(UserMessage(text=f"RESIDENT: {name}\n{data}")), timeout=90)).strip()
        except asyncio.TimeoutError as e:
            raise HTTPException(status_code=504, detail="The AI review took too long — try again") from e
        except Exception as e:  # noqa: BLE001
            raise HTTPException(status_code=502, detail=f"AI review failed: {e}") from e
        if not text:
            raise HTTPException(status_code=502, detail="AI returned an empty review")
        return {"resident_id": rid, "days": body.days, "summary": text, "counts": counts}

    @r.post("/residents/{rid}/reviews")
    async def save(rid: str, body: SaveIn, user=Depends(get_user)):
        if body.days not in WINDOWS or not body.summary.strip():
            raise HTTPException(status_code=422, detail="A review needs a window (3/7/14/30) and a summary")
        res = await get_or_404(db, "residents", rid, "Resident")
        counts, _ = await gather(db, rid, body.days)
        doc = {"id": new_id(), "resident_id": rid, "resident_name": f"{res.get('first_name', '')} {res.get('last_name', '')}".strip(),
               "days": body.days, "summary": body.summary.strip(), "counts": counts, "note": body.note.strip() or None,
               "reviewed_by": actor(user), "reviewed_at": now(), "model": MODEL[1]}
        await db[REVIEWS].insert_one(dict(doc))
        return doc

    @r.get("/residents/{rid}/reviews")
    async def history(rid: str, user=Depends(get_user)):  # noqa: ARG001
        await get_or_404(db, "residents", rid, "Resident")
        return {"reviews": await db[REVIEWS].find({"resident_id": rid}, {"_id": 0}).sort("reviewed_at", -1).to_list(500)}

    return r
