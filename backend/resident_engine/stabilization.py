"""30/60-Day Stabilization Roadmap: open stages show as PACT Life Pass homework (any portal token, PIN included); answers are AI-checked and
written to re_residents.roadmap.stabilization (the record the staff Roadmap card reads), mirrored to the old intake_flows doc."""
import asyncio
import json
import logging
import os
import uuid
from datetime import datetime, timedelta, timezone
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel

from .access import history_entry, log_resident
from .answer_rule import MIN_ANSWER_CHARS, answer_len
from .common import C, actor, now
from .portal import issue_token, resident_for_token, staff_stamp

log = logging.getLogger("stabilization")
MODEL = ("openai", "gpt-6-luna")
DONE = ("complete", "completed")
SYSTEM = (
    "You review a resident's written reflection for a faith-based recovery and re-entry housing program's 30-Day Stabilization Roadmap. "
    "Accept it if it honestly answers the question with a real, specific example from their week (spelling and grammar don't matter). "
    "Ask for more if it is off-topic, vague, copied filler, or doesn't answer what was asked. Reply ONLY with JSON: "
    "{\"verdict\": \"accepted\"|\"needs_more\", \"feedback\": \"if needs_more: one or two kind, plain sentences telling them what to add; else empty\"}")


def ans_text(a) -> str:
    """Saved answers are {value, accepted, ...} (old platform) — older rows may be plain text or {text}."""
    if a is None:
        return ""
    if isinstance(a, dict):
        return str(a.get("value") or a.get("text") or a.get("answer") or "")
    return str(a)


class AnswerIn(BaseModel):
    index: int
    text: str


class ReviewIn(BaseModel):
    decision: str
    note: str = ""


def waiting_reviews(res: dict) -> list:
    """Life Pass roadmap answers a resident sent that staff haven't reviewed yet."""
    out = []
    for s in (res.get("roadmap") or {}).get("stabilization") or []:
        for i, q in enumerate(s.get("questions") or []):
            a = q.get("answer")
            if isinstance(a, dict) and a.get("needs_review") and a.get("accepted"):
                out.append({"stage": s.get("stage"), "title": s.get("title") or "Stabilization Roadmap", "index": i, "label": q.get("label"), "prompt": q.get("prompt"),
                            "answer": ans_text(a), "answered_at": a.get("answered_at"), "ai": a.get("ai") if (a.get("ai") or {}).get("verdict") != "pending" else None})
    return out


async def ai_check(label: str, prompt: str, help_: str, text: str) -> dict:
    from emergentintegrations.llm.chat import LlmChat, UserMessage  # noqa: PLC0415
    try:
        chat = LlmChat(api_key=os.environ["EMERGENT_LLM_KEY"], session_id=f"stab-{uuid.uuid4().hex[:10]}", system_message=SYSTEM).with_model(*MODEL)
        out = await asyncio.wait_for(chat.send_message(UserMessage(text=f"Skill: {label}\nQuestion: {prompt}\nGuidance: {help_}\nTheir answer: {text}")), timeout=60)
        d = json.JSONDecoder(strict=False).raw_decode(out[out.index("{"):])[0]
        ok = d.get("verdict") == "accepted"
        return {"verdict": "accepted" if ok else "needs_more", "feedback": "" if ok else str(d.get("feedback") or "Please add a little more about what happened."),
                "source": "ai", "at": now(), "forced": False}
    except Exception as e:  # noqa: BLE001
        log.warning("stabilization ai check failed: %s", e)
        return {"verdict": "accepted", "feedback": "", "source": "ai_unavailable", "at": now(), "forced": True}


def _open(res: dict) -> list:
    out = []
    for s in (res.get("roadmap") or {}).get("stabilization") or []:
        if s.get("status") in DONE:
            continue
        qs = [{"index": i, "label": q.get("label"), "prompt": q.get("prompt"), "help": q.get("help"), "min_chars": MIN_ANSWER_CHARS,
               "answer": ans_text(q.get("answer")), "accepted": bool((q.get("answer") or {}).get("accepted")) if isinstance(q.get("answer"), dict) else bool(q.get("answer")),
               "feedback": (q.get("answer") or {}).get("staff_feedback") or "" if isinstance(q.get("answer"), dict) and (q.get("answer") or {}).get("status") == "needs_more" else ""}
              for i, q in enumerate(s.get("questions") or [])]  # the AI's suggestion is for staff only; a staff 'ask for more' note is shown
        out.append({"stage": s["stage"], "title": s.get("title") or "Stabilization Roadmap", "sent_at": s.get("sent_at"), "questions": qs,
                    "answered": sum(1 for q in qs if q["accepted"]), "of": len(qs)})
    return out


def build(db, get_user) -> APIRouter:
    r = APIRouter(tags=["stabilization-roadmap"])
    R = db[C["residents"]]

    def _stage(res: dict, stage: str) -> tuple:
        st = (res.get("roadmap") or {}).get("stabilization") or []
        si = next((i for i, s in enumerate(st) if s.get("stage") == stage), None)
        if si is None:
            raise HTTPException(status_code=404, detail="That roadmap wasn't found")
        return si, st[si]

    @r.get("/lp/portal/resident/roadmap-tasks")
    async def tasks(token: Optional[str] = None):
        if not token:
            raise HTTPException(status_code=401, detail="Missing portal token")
        return {"tasks": _open(await resident_for_token(db, token))}

    @r.post("/lp/portal/resident/roadmap-tasks/{stage}/answer")
    async def answer(stage: str, body: AnswerIn, token: Optional[str] = None):
        if not token:
            raise HTTPException(status_code=401, detail="Missing portal token")
        res = await resident_for_token(db, token)
        si, s = _stage(res, stage)
        if s.get("status") in DONE:
            raise HTTPException(status_code=409, detail="This roadmap is already complete")
        qs = s.get("questions") or []
        if not 0 <= body.index < len(qs):
            raise HTTPException(status_code=404, detail="Question not found")
        q, text = qs[body.index], body.text.strip()
        n = answer_len(text)
        if n < MIN_ANSWER_CHARS:
            log.warning("roadmap answer rejected: resident=%s stage=%s q=%s counted=%s min=%s", res["id"], stage, body.index, n, MIN_ANSWER_CHARS)
            raise HTTPException(status_code=422, detail=f"Add {MIN_ANSWER_CHARS - n} more character{'s' if MIN_ANSWER_CHARS - n != 1 else ''} to send this answer")
        prev = q.get("answer") if isinstance(q.get("answer"), dict) else {}
        if prev.get("accepted") and prev.get("value") == text and (prev.get("answered_at") or "") >= (datetime.now(timezone.utc) - timedelta(seconds=30)).isoformat():
            return {"accepted": True, "feedback": "", "completed": False, "tasks": _open(res)}  # double tap: one submission
        ts = now()
        ans = {"value": text, "accepted": True, "status": "submitted", "needs_review": True, "attempts": (prev.get("attempts") or 0) + 1, "answered_at": ts,
               "ai": {"verdict": "pending", "source": "ai", "advisory": True}, "source": "lifepass", **staff_stamp()}
        ok = True
        qs[body.index] = {**q, "answer": ans}
        done = all(isinstance(x.get("answer"), dict) and x["answer"].get("accepted") for x in qs)
        upd = {f"roadmap.stabilization.{si}.questions.{body.index}.answer": ans, f"roadmap.stabilization.{si}.activity_at": now()}
        if done:
            upd.update({f"roadmap.stabilization.{si}.status": "completed", f"roadmap.stabilization.{si}.flow_status": "completed", f"roadmap.stabilization.{si}.completed_at": now()})
        won = await R.update_one({"id": res["id"], f"roadmap.stabilization.{si}.questions.{body.index}.answer.answered_at": prev.get("answered_at")}, {"$set": upd})
        if not won.modified_count:  # a second tap landed at the same moment: the first one already saved it
            return {"accepted": True, "feedback": "", "completed": False, "tasks": _open(await R.find_one({"id": res["id"]}, {"_id": 0}))}
        kind = f"roadmap_{stage.replace('day', '')}"
        flow = await db.intake_flows.find_one({"resident_id": res["id"], "kind": kind}, {"_id": 0, "id": 1, "steps": 1})
        if flow and body.index < len(flow.get("steps") or []):
            fu = {f"steps.{body.index}.answer": ans, "activity_at": now(), "updated_at": now()}
            if done:
                fu.update({"status": "completed", "completed_at": now()})
            await db.intake_flows.update_one({"id": flow["id"]}, {"$set": fu})
        if done:
            await log_resident(db, res["id"], history_entry(None, "roadmap_completed", "in_progress", "completed", f"{s.get('title') or stage} finished in the PACT Life Pass"))

        async def advise() -> None:  # the AI reads it afterwards and leaves a note for staff; it never blocks the resident
            ai = {**await ai_check(q.get("label", ""), q.get("prompt", ""), q.get("help", ""), text), "advisory": True}
            await R.update_one({"id": res["id"], f"roadmap.stabilization.{si}.questions.{body.index}.answer.answered_at": ts},
                               {"$set": {f"roadmap.stabilization.{si}.questions.{body.index}.answer.ai": ai}})
        asyncio.create_task(advise())
        return {"accepted": ok, "feedback": "", "completed": done, "tasks": _open(await R.find_one({"id": res["id"]}, {"_id": 0}))}

    @r.post("/re/residents/{rid}/roadmap/{stage}/questions/{index}/review")
    async def review(rid: str, stage: str, index: int, body: ReviewIn, user=Depends(get_user)):
        """Staff: approve a Life Pass roadmap answer, or send it back to the resident's Life Pass with a note."""
        if user.get("role") in ("partner_user", "resident"):
            raise HTTPException(status_code=403, detail="Staff only")
        if body.decision not in ("approve", "more"):
            raise HTTPException(status_code=422, detail="Pick Approve or Ask for more")
        note = body.note.strip()
        if body.decision == "more" and len(note) < 5:
            raise HTTPException(status_code=422, detail="Tell the resident what to add (at least 5 characters)")
        res = await R.find_one({"id": rid}, {"_id": 0})
        if not res:
            raise HTTPException(status_code=404, detail="Resident not found")
        si, s = _stage(res, stage)
        qs = s.get("questions") or []
        if not 0 <= index < len(qs):
            raise HTTPException(status_code=404, detail="Question not found")
        a = qs[index].get("answer")
        if not (isinstance(a, dict) and a.get("needs_review")):
            raise HTTPException(status_code=409, detail="This answer isn't waiting for review")
        ts, who, base = now(), actor(user), f"roadmap.stabilization.{si}"
        ans = {**a, "needs_review": False, "reviewed_at": ts, "reviewed_by": who, "staff_note": note}
        upd = {f"{base}.questions.{index}.answer": ans, f"{base}.activity_at": ts}
        if body.decision == "approve":
            ans["status"] = "approved"
            msg = f"{s.get('title') or stage} · \"{qs[index].get('label')}\" approved"
        else:
            ans.update({"status": "needs_more", "accepted": False, "staff_feedback": note})
            msg = f"{s.get('title') or stage} · \"{qs[index].get('label')}\" sent back for more: {note}"
            if s.get("status") in DONE:
                upd.update({f"{base}.status": "in_progress", f"{base}.flow_status": "in_progress", f"{base}.completed_at": None})
        won = await R.update_one({"id": rid, f"{base}.questions.{index}.answer.needs_review": True},
                                 {"$set": upd, "$push": {"history": history_entry(user, f"roadmap_answer_{ans['status']}", "submitted", ans["status"], msg)}})
        if not won.modified_count:
            raise HTTPException(status_code=409, detail="Someone already reviewed this answer")
        flow = await db.intake_flows.find_one({"resident_id": rid, "kind": f"roadmap_{stage.replace('day', '')}"}, {"_id": 0, "id": 1, "steps": 1})
        if flow and index < len(flow.get("steps") or []):
            fu = {f"steps.{index}.answer": ans, "updated_at": ts}
            if body.decision == "more":
                fu["status"] = "in_progress"
            await db.intake_flows.update_one({"id": flow["id"]}, {"$set": fu})
        return {"ok": True, "status": ans["status"]}

    @r.post("/re/residents/{rid}/roadmap/{stage}/resend")
    async def resend(rid: str, stage: str, user=Depends(get_user)):
        res = await R.find_one({"id": rid}, {"_id": 0})
        if not res or res.get("status") != "active":
            raise HTTPException(status_code=404, detail="Only active residents can get a roadmap")
        si, s = _stage(res, stage)
        if s.get("status") in DONE:
            raise HTTPException(status_code=409, detail="This roadmap is already complete")
        link = await issue_token(db, rid, actor(user))
        ts = now()
        await R.update_one({"id": rid}, {"$set": {f"roadmap.stabilization.{si}.status": "in_progress", f"roadmap.stabilization.{si}.reminder_last_at": ts},
                                         "$inc": {f"roadmap.stabilization.{si}.reminder_count": 1},
                                         "$push": {f"roadmap.stabilization.{si}.resends": {"at": ts, "by": actor(user), "channel": "life_pass_task"},
                                                   "history": history_entry(user, "roadmap_resent", s.get("status"), "in_progress",
                                                                            f"{s.get('title') or stage} resent — fresh link + PACT Life Pass homework task")}})
        return {"ok": True, "path": link["path"], "tasks": _open(await R.find_one({"id": rid}, {"_id": 0}))}

    return r
