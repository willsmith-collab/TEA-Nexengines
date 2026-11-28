"""Scheduler · Smart Dispatch: a PDF transcript or live dictation → AI picks the document type → after the user confirms,
AI cleans it up and proposes calendar events + note cards → staging review → Approve and Dispatch writes events to the
Scheduling Engine and note cards to Communications (members-only, never residents). A timestamped PDF of the cleaned
document is stored as the audit record, linked both ways with the note cards."""
import asyncio
import io
import json
import os
import re
import uuid
from datetime import date, datetime, timedelta
from typing import List, Literal, Optional
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Depends, File, HTTPException, Request, UploadFile
from fastapi.responses import Response
from pydantic import BaseModel, Field

from .common import TZ, new_id, now

COL = "sch_dispatch"
MODEL = ("openai", "gpt-5.4")
DOC_TYPES = {"case_note": "Case note", "business_meeting": "Business meeting", "agenda": "Agenda", "basic_notes": "Basic notes"}
SHAPE = {
    "case_note": "a professional case note: Resident, Date, Summary, Observations, Actions Taken, Plan / Next Steps",
    "business_meeting": "meeting minutes: Meeting, Date, Attendees, Discussion (by topic), Decisions, Action Items (owner + due date)",
    "agenda": "an agenda: Title, Date / Time, Attendees, numbered Agenda Items with presenter and time, Notes",
    "basic_notes": "clean organised notes: Title, Date, short sections with headings and bullet points",
}
MAX_AUDIO, MAX_PDF = 25 * 1024 * 1024, 20 * 1024 * 1024


def _key() -> str:
    k = os.environ.get("OPENAI_API_KEY")
    if not k:
        raise HTTPException(status_code=503, detail="The OpenAI key isn't set up yet")
    return k


def _json(raw: str) -> dict:
    m = re.search(r"\{.*\}", raw or "", re.S)
    try:
        return json.loads(m.group(0)) if m else {}
    except json.JSONDecodeError:
        return {}


async def _ask(system: str, text: str, timeout: int = 150) -> dict:
    from emergentintegrations.llm.chat import LlmChat, UserMessage  # noqa: PLC0415
    chat = LlmChat(api_key=_key(), session_id=f"dispatch-{uuid.uuid4().hex}", system_message=system).with_model(*MODEL)
    try:
        out = await asyncio.wait_for(chat.send_message(UserMessage(text=text)), timeout=timeout)
    except asyncio.TimeoutError as e:
        raise HTTPException(status_code=504, detail="The AI took too long. Try again.") from e
    except Exception as e:  # noqa: BLE001
        raise HTTPException(status_code=502, detail=f"The AI couldn't read this right now: {str(e)[:160]}") from e
    d = _json(out)
    if not d:
        raise HTTPException(status_code=502, detail="The AI answer couldn't be read. Try again.")
    return d


class StartIn(BaseModel):
    text: str = Field(min_length=20, max_length=120_000)
    source: Literal["pdf", "voice", "typed"] = "typed"
    file_name: str = Field("", max_length=200)


class ConfirmIn(BaseModel):
    doc_type: Literal[tuple(DOC_TYPES)]


class EventP(BaseModel):
    title: str = Field(min_length=1, max_length=160)
    date: str = Field(pattern=r"^\d{4}-\d{2}-\d{2}$")
    start_time: str = Field(pattern=r"^\d{2}:\d{2}$")
    duration_minutes: int = Field(ge=5, le=24 * 60)
    staff_ids: List[str] = []
    resident_ids: List[str] = []
    notes: str = Field("", max_length=4000)


class NoteP(BaseModel):
    title: str = Field(min_length=1, max_length=160)
    content: str = Field(min_length=1, max_length=8000)
    resident_id: Optional[str] = None
    member_ids: List[str] = []


class ApproveIn(BaseModel):
    events: List[EventP] = []
    notes: List[NoteP] = []


def build(db, get_user, put_object, get_object) -> APIRouter:
    r = APIRouter(prefix="/sch/dispatch", tags=["scheduler-dispatch"])

    async def _people() -> dict:
        from roles import leader_desk_user  # noqa: PLC0415
        async for x in db.re_residents.find({"resident_leader": True, "status": "active"}, {"_id": 0}):
            await leader_desk_user(db, x)  # a Resident Leader's desk account, so they can be put on a note card
        us = await db.users.find({"active": {"$ne": False}, "status": {"$nin": ["disabled", "archived"]}}, {"_id": 0, "id": 1, "name": 1, "email": 1, "role": 1, "resident_leader_id": 1}).sort("name", 1).to_list(2000)
        staff = [{"id": u["id"], "name": u.get("name") or u["email"], "kind": "resident_leader" if u.get("resident_leader_id") else ("partner" if u.get("role") == "partner_user" else "staff")} for u in us]
        res = [{"id": x["id"], "name": f"{x.get('preferred_name') or x.get('first_name', '')} {x.get('last_name', '')}".strip()}
               async for x in db.re_residents.find({"status": "active", "is_test": {"$ne": True}}, {"_id": 0, "id": 1, "first_name": 1, "last_name": 1, "preferred_name": 1}).sort("first_name", 1)]
        return {"people": staff, "residents": res}

    async def _get(sid: str, user: dict) -> dict:
        d = await db[COL].find_one({"id": sid}, {"_id": 0})
        if not d or (d["created_by"]["id"] != user.get("id") and user.get("role") != "super_admin"):
            raise HTTPException(status_code=404, detail="Dispatch not found")
        return d

    @r.get("/people")
    async def people(user=Depends(get_user)):  # noqa: ARG001
        return await _people()

    @r.post("/transcribe")
    async def transcribe(file: UploadFile = File(...), user=Depends(get_user)):  # noqa: ARG001
        data = await file.read()
        if not data or len(data) > MAX_AUDIO:
            raise HTTPException(status_code=413, detail="The recording is empty or over 25 MB. Record shorter parts.")
        from emergentintegrations.llm.openai import OpenAISpeechToText  # noqa: PLC0415
        f = io.BytesIO(data)
        f.name = file.filename or "dictation.webm"
        try:
            out = await OpenAISpeechToText(api_key=_key()).transcribe(file=f, model="whisper-1", response_format="json", language="en")
        except Exception as e:  # noqa: BLE001
            raise HTTPException(status_code=502, detail=f"Voice-to-text didn't work: {str(e)[:160]}") from e
        return {"text": (out.text or "").strip()}

    @r.post("/pdf")
    async def pdf_text(file: UploadFile = File(...), user=Depends(get_user)):  # noqa: ARG001
        data = await file.read()
        if not data or len(data) > MAX_PDF or not data[:5].startswith(b"%PDF"):
            raise HTTPException(status_code=400, detail="Upload a PDF under 20 MB")
        from pypdf import PdfReader  # noqa: PLC0415
        try:
            rd = PdfReader(io.BytesIO(data))
            text = "\n".join((p.extract_text() or "") for p in rd.pages).strip()
        except Exception as e:  # noqa: BLE001
            raise HTTPException(status_code=400, detail="This PDF couldn't be read") from e
        if len(text) < 20:
            raise HTTPException(status_code=422, detail="No readable text in this PDF (it may be a scanned image)")
        return {"text": text[:120_000], "pages": len(rd.pages)}

    @r.post("/sessions")
    async def start(body: StartIn, user=Depends(get_user)):
        """Step 1: the AI's best guess at the document type."""
        g = await _ask("You classify a transcript for a recovery housing nonprofit. Answer JSON only: "
                       '{"doc_type": one of ["case_note","business_meeting","agenda","basic_notes"], "confidence": 0-100, "reason": "one short sentence"}. '
                       "case_note = about one resident's progress/situation; business_meeting = minutes/discussion of a meeting; agenda = a plan of items for an upcoming meeting; basic_notes = anything else.",
                       body.text[:30_000], timeout=60)
        guess = g.get("doc_type") if g.get("doc_type") in DOC_TYPES else "basic_notes"
        d = {"id": new_id(), "status": "typing", "source": body.source, "file_name": body.file_name, "text": body.text,
             "guess": {"doc_type": guess, "confidence": int(g.get("confidence") or 0), "reason": str(g.get("reason") or "")[:300]},
             "created_by": {"id": user.get("id"), "name": user.get("name") or user.get("email")}, "created_at": now()}
        await db[COL].insert_one({**d})
        return {k: v for k, v in d.items() if k != "text"}

    @r.post("/sessions/{sid}/confirm")
    async def confirm(sid: str, body: ConfirmIn, user=Depends(get_user)):
        """Step 2: clean up + structure for the confirmed type, then propose events and note cards."""
        d = await _get(sid, user)
        if d["status"] == "dispatched":
            raise HTTPException(status_code=409, detail="Already dispatched")
        ppl = await _people()
        today = datetime.now(ZoneInfo(TZ)).date()
        system = (
            f"You are the Smart Dispatch assistant for The Exchange Alliance (recovery housing, Eastern time). Today is {today.isoformat()} ({today.strftime('%A')}). "
            f"The document is a {DOC_TYPES[body.doc_type]}. Clean up the transcript (fix grammar, remove filler and false starts, keep every fact, invent nothing) "
            f"and structure it as {SHAPE[body.doc_type]}. Then extract: (a) calendar events that were scheduled or agreed (future dates; resolve words like 'next Tuesday' from today; "
            "skip anything without a clear date), and (b) note cards worth tracking (follow-ups, concerns, decisions), factual. ONE note card per distinct topic or subject: "
            "everything about the same subject (e.g. the same resident's job news and the follow-up about it) goes into ONE card with all the points together; never split one subject across cards. "
            "Match people ONLY to the ids in the directories given; if unsure leave them out. Staff note cards are internal: never write anything meant for a resident to read. "
            'Answer JSON only: {"title": str, "sections": [{"heading": str, "body": str}], '
            '"events": [{"title": str, "date": "YYYY-MM-DD", "start_time": "HH:MM" (24h), "duration_minutes": int, "staff_ids": [ids], "resident_ids": [ids], "notes": str}], '
            '"notes": [{"title": str, "content": str, "resident_id": id or null, "member_ids": [staff ids who should see it]}]}'
        )
        directory = {"staff_and_partners": [{"id": p["id"], "name": p["name"], "kind": p["kind"]} for p in ppl["people"]], "residents": ppl["residents"]}
        out = await _ask(system, json.dumps({"directory": directory, "transcript": d["text"][:60_000]}))
        sids = {p["id"] for p in ppl["people"]}
        rids = {p["id"] for p in ppl["residents"]}
        events = [{"title": str(e.get("title") or "Event")[:160], "date": str(e.get("date") or ""), "start_time": str(e.get("start_time") or "09:00")[:5],
                   "duration_minutes": max(5, min(int(e.get("duration_minutes") or 60), 1440)),
                   "staff_ids": [x for x in e.get("staff_ids") or [] if x in sids], "resident_ids": [x for x in e.get("resident_ids") or [] if x in rids],
                   "notes": str(e.get("notes") or "")[:4000]} for e in out.get("events") or [] if isinstance(e, dict)]
        notes = [{"title": str(n.get("title") or "Note")[:160], "content": str(n.get("content") or "")[:8000],
                  "resident_id": n.get("resident_id") if n.get("resident_id") in rids else None,
                  "member_ids": [x for x in n.get("member_ids") or [] if x in sids and x != user.get("id")]} for n in out.get("notes") or [] if isinstance(n, dict)]
        if len(notes) > 1:
            notes = await _consolidate(notes, rids, sids, user)
        doc = {"title": str(out.get("title") or DOC_TYPES[body.doc_type])[:200],
               "sections": [{"heading": str(s.get("heading") or "")[:200], "body": str(s.get("body") or "")} for s in out.get("sections") or [] if isinstance(s, dict)]}
        await db[COL].update_one({"id": sid}, {"$set": {"status": "staging", "doc_type": body.doc_type, "document": doc, "events": events, "notes": notes, "confirmed_at": now()}})
        return {"id": sid, "doc_type": body.doc_type, "document": doc, "events": events, "notes": notes}

    async def _consolidate(notes: list, rids: set, sids: set, user: dict) -> list:
        """Second pass: merge note cards about the same topic/subject into one before the staging review."""
        out = await _ask("You merge duplicate or overlapping note cards. Cards about the same topic or subject (same resident and same matter, or the same issue) "
                         "become ONE card: a clear title, content combining every distinct fact once (no repetition), resident_id kept, member_ids = union. "
                         "Cards about genuinely different subjects stay separate. Never invent facts. "
                         'Answer JSON only: {"notes": [{"title": str, "content": str, "resident_id": id or null, "member_ids": [ids]}]}',
                         json.dumps({"notes": notes}), timeout=90)
        merged = [{"title": str(n.get("title") or "Note")[:160], "content": str(n.get("content") or "")[:8000],
                   "resident_id": n.get("resident_id") if n.get("resident_id") in rids else None,
                   "member_ids": [x for x in dict.fromkeys(n.get("member_ids") or []) if x in sids and x != user.get("id")]}
                  for n in out.get("notes") or [] if isinstance(n, dict) and str(n.get("content") or "").strip()]
        return merged if 0 < len(merged) <= len(notes) else notes

    def _pdf(d: dict, at: str) -> bytes:
        from reportlab.lib.pagesizes import letter  # noqa: PLC0415
        from reportlab.lib.styles import getSampleStyleSheet  # noqa: PLC0415
        from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer  # noqa: PLC0415
        from xml.sax.saxutils import escape  # noqa: PLC0415
        st = getSampleStyleSheet()
        buf = io.BytesIO()
        when = datetime.fromisoformat(at).astimezone(ZoneInfo(TZ)).strftime("%B %-d, %Y at %-I:%M %p ET")
        flow = [Paragraph(escape(d["document"]["title"]), st["Title"]),
                Paragraph(escape(f"{DOC_TYPES[d['doc_type']]} · Smart Dispatch · dispatched {when} by {d['created_by']['name']}"), st["Italic"]), Spacer(1, 14)]
        for s in d["document"]["sections"]:
            if s["heading"]:
                flow.append(Paragraph(escape(s["heading"]), st["Heading3"]))
            for para in (s["body"] or "").split("\n"):
                if para.strip():
                    flow.append(Paragraph(escape(para.strip()), st["BodyText"]))
            flow.append(Spacer(1, 8))
        flow += [Spacer(1, 16), Paragraph(escape(f"Audit record {d['id']} · generated {when}"), st["Italic"])]
        SimpleDocTemplate(buf, pagesize=letter, title=d["document"]["title"], leftMargin=54, rightMargin=54, topMargin=54, bottomMargin=54).build(flow)
        return buf.getvalue()

    @r.post("/sessions/{sid}/approve")
    async def approve(sid: str, body: ApproveIn, request: Request, user=Depends(get_user)):
        """Approve and Dispatch: events → Scheduling Engine, note cards → Communications, PDF audit record linked to the cards."""
        from .comm import CARDS, _who  # noqa: PLC0415
        from .events import EventIn  # noqa: PLC0415
        d = await _get(sid, user)
        if d["status"] not in ("staging", "partial"):
            raise HTTPException(status_code=409, detail="Already dispatched" if d["status"] in ("dispatched", "dispatching") else "Confirm the document type first")
        users = set(await db.users.distinct("id", {"status": {"$nin": ["disabled", "archived"]}}))
        for n in body.notes:
            if set(n.member_ids) - users:
                raise HTTPException(status_code=400, detail=f"Someone picked on '{n.title}' wasn't found")
        if not await db[COL].find_one_and_update({"id": sid, "status": d["status"]}, {"$set": {"status": "dispatching"}}):  # one approve at a time (two tabs)
            raise HTTPException(status_code=409, detail="Already dispatched")
        ts = now()
        pdf_path = d.get("pdf_path")
        if not pdf_path:  # saved first, so nothing is sent without its audit record; a retry of failed events keeps this PDF
            pdf_path = f"sch_dispatch/{sid}-{ts[:19].replace(':', '')}.pdf"
            try:
                await asyncio.to_thread(put_object, pdf_path, _pdf(d, ts), "application/pdf")
            except Exception as x:  # noqa: BLE001
                await db[COL].update_one({"id": sid}, {"$set": {"status": d["status"]}})
                raise HTTPException(status_code=502, detail="The audit PDF couldn't be saved, so nothing was sent. Try Approve again.") from x
            await db[COL].update_one({"id": sid}, {"$set": {"pdf_path": pdf_path}})
        create_ev = next(rt.endpoint for rt in request.app.routes if getattr(rt, "path", "") == "/api/sch/events" and "POST" in getattr(rt, "methods", set()))
        tz = ZoneInfo(TZ)
        made_ev, failed = [], []
        for e in body.events:
            start = datetime.fromisoformat(f"{e.date}T{e.start_time}").replace(tzinfo=tz)
            end = start + timedelta(minutes=e.duration_minutes)
            try:
                res = await create_ev(EventIn(title=e.title, event_type="meeting", start_time=start.isoformat(), end_time=end.isoformat(), assigned_staff_ids=e.staff_ids,
                                              assigned_resident_ids=e.resident_ids, notes=e.notes, confirm_warnings=True), user)
                made_ev.append({"id": (res.get("events") or [res])[0].get("id") if isinstance(res, dict) else None, "title": e.title})
            except HTTPException as x:
                failed.append({"title": e.title, "error": x.detail if isinstance(x.detail, str) else json.dumps(x.detail)[:300]})
            except Exception as x:  # noqa: BLE001
                failed.append({"title": e.title, "error": str(x)[:300] or "Couldn't add this event"})
        today = datetime.now(tz).date()
        rnames = {x["id"]: f"{x.get('first_name', '')} {x.get('last_name', '')}".strip()
                  async for x in db.re_residents.find({"id": {"$in": [n.resident_id for n in body.notes if n.resident_id]}}, {"_id": 0, "id": 1, "first_name": 1, "last_name": 1})}
        cards = []
        for n in body.notes:
            members = list(dict.fromkeys([user["id"], *n.member_ids]))
            c = {"id": new_id(), "title": n.title.strip(), "description": n.content.strip(), "member_ids": members, "start_date": today.isoformat(),
                 "resolve_by": (today + timedelta(days=7)).isoformat(), "resolve_history": [], "resolver_id": user["id"], "created_by": _who(user),
                 "created_at": ts, "updated_at": ts, "last_activity_at": ts, "archived": False, "source": "smart_dispatch", "dispatch_id": sid,
                 "about_resident_id": n.resident_id, "about_resident_name": rnames.get(n.resident_id), "staff_only": True,
                 "draft": True, "entries": [], "finalized_at": None}
            await db[CARDS].insert_one({**c})
            cards.append({"id": c["id"], "title": c["title"]})
        retry = [e.model_dump() for e in body.events if e.title in {f["title"] for f in failed}]
        await db[COL].update_one({"id": sid}, {"$set": {"status": "partial" if failed else "dispatched", "dispatched_at": ts, "pdf_path": pdf_path, "failed_events": failed, "events": retry, "notes": []},
                                              "$push": {"approvals": body.model_dump()}, "$addToSet": {"event_ids": {"$each": [x["id"] for x in made_ev]}, "card_ids": {"$each": [c["id"] for c in cards]}}})
        return {"events": made_ev, "failed_events": failed, "retry_events": retry, "cards": cards, "pdf": f"/api/sch/dispatch/sessions/{sid}/pdf"}

    @r.get("/sessions")
    async def history(user=Depends(get_user)):
        f = {} if user.get("role") == "super_admin" else {"created_by.id": user.get("id")}
        rows = await db[COL].find(f, {"_id": 0, "text": 0, "document": 0, "approved": 0}).sort("created_at", -1).to_list(30)
        return {"sessions": rows}

    @r.get("/sessions/{sid}/pdf")
    async def pdf(sid: str, user=Depends(get_user)):
        d = await db[COL].find_one({"id": sid}, {"_id": 0})
        if not d or not d.get("pdf_path"):
            raise HTTPException(status_code=404, detail="No audit PDF for this dispatch")
        from .comm import is_pmc  # noqa: PLC0415
        ok = user.get("role") == "super_admin" or is_pmc(user) or d["created_by"]["id"] == user.get("id") or await db.sch_comm_cards.find_one({"dispatch_id": sid, "member_ids": user.get("id")}, {"_id": 1})
        if not ok:
            raise HTTPException(status_code=404, detail="No audit PDF for this dispatch")
        data, _ = await asyncio.to_thread(get_object, d["pdf_path"])
        return Response(content=data, media_type="application/pdf", headers={"Content-Disposition": f'inline; filename="smart-dispatch-{sid[:8]}.pdf"', "Cache-Control": "no-store"})

    return r
