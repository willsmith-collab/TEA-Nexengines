"""PACT Life Pass app — house screens: room-ready taps + staff results, weekly ambassador & spiritual check-ins (question sets from the old site)."""
from datetime import datetime
from typing import List, Optional
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel

from .common import C, actor, get_or_404, new_id, now
from .portal import acting_staff, resident_for_token, staff_stamp

ROOM = "re_room_ready"
WEEKLY = "re_weekly_checkins"
TZ = ZoneInfo("America/New_York")
KINDS = {"ambassador": "ambassador", "spiritual": "spiritual"}


class ResultIn(BaseModel):
    result: str
    note: Optional[str] = None


class Answer(BaseModel):
    q_id: str
    response: str
    notes: Optional[str] = None


class CheckinIn(BaseModel):
    answers: List[Answer]


def _today():
    return datetime.now(TZ).date().isoformat()


def build(db, get_user) -> APIRouter:
    r = APIRouter(prefix="/lp", tags=["life-pass-house"])

    @r.get("/portal/resident/room-ready")
    async def room_status(token: Optional[str] = None):
        res = await resident_for_token(db, token or "")
        row = await db[ROOM].find_one({"resident_id": res["id"], "date_et": _today()}, {"_id": 0})
        return {"date_et": _today(), "tapped": bool(row), "checkin": row}

    @r.post("/portal/resident/room-ready")
    async def room_tap(token: Optional[str] = None):
        res = await resident_for_token(db, token or "")
        if await db[ROOM].find_one({"resident_id": res["id"], "date_et": _today()}, {"_id": 1}):
            raise HTTPException(status_code=409, detail="Room ready already sent today")
        row = {"id": new_id(), "resident_id": res["id"], "resident_name": f"{res.get('first_name', '')} {res.get('last_name', '')}".strip(),
               "date_et": _today(), "property_id": (res.get("housing") or {}).get("property_id"), "created_at": now(), "missed": False,
               "result": None, "result_at": None, "result_by_name": None, "result_note": None, "source": "life_pass_app", **staff_stamp()}
        await db[ROOM].insert_one(dict(row))
        return {"ok": True, "checkin": row}

    @r.post("/sanctuary/room-ready/{rid}/result")
    async def room_result(rid: str, body: ResultIn, user=Depends(get_user)):
        if body.result not in ("pass", "fail", "missed"):
            raise HTTPException(status_code=422, detail="result must be pass, fail or missed")
        await get_or_404(db, "residents", rid, "Resident")
        who = actor(user)
        upd = {"result": body.result, "result_note": body.note, "result_at": now(), "result_by_id": who["id"], "result_by_name": who["name"],
               "missed": body.result == "missed"}
        row = await db[ROOM].find_one_and_update({"resident_id": rid, "date_et": _today()}, {"$set": upd}, projection={"_id": 0}, return_document=True)
        if not row:
            row = {"id": new_id(), "resident_id": rid, "date_et": _today(), "created_at": now(), **upd, "source": "staff"}
            await db[ROOM].insert_one(dict(row))
            row.pop("_id", None)
        return {"ok": True, "checkin": row}

    async def questions(kind: str, week: int):
        q = await db["re_weekly_checkin_questions"].find_one({"kind": kind, "week": week}, {"_id": 0}) or \
            await db["re_weekly_checkin_questions"].find_one({"kind": kind}, {"_id": 0}, sort=[("week", 1)])
        if not q:
            raise HTTPException(status_code=404, detail="No question set on file")
        return {**q, "week": week}

    @r.get("/checkin-questions/{week}")
    async def amb_q(week: int, user=Depends(get_user)):  # noqa: ARG001
        return await questions("ambassador", week)

    @r.get("/spiritual-questions/{week}")
    async def spi_q(week: int, user=Depends(get_user)):  # noqa: ARG001
        return await questions("spiritual", week)

    async def submit(kind: str, rid: str, body: CheckinIn, user):
        res = await get_or_404(db, "residents", rid, "Resident")
        if not body.answers or any(a.response not in ("yes", "no") for a in body.answers):
            raise HTTPException(status_code=422, detail="Each answer needs response yes or no")
        state = await db[C["participant_state"]].find_one({"resident_id": rid}, {"_id": 0, "expected_week": 1}) or {}
        q = await questions(kind, state.get("expected_week") or 1)
        text = {x["q_id"]: x.get("q_text") for x in q.get("questions", [])}
        who = actor(user)
        row = {"id": new_id(), "kind": kind, "resident_id": rid, "resident_name": f"{res.get('first_name', '')} {res.get('last_name', '')}".strip(),
               "program_week": state.get("expected_week") or 1, "submitted_at": now(), "submitted_by": who,
               "answers": [{"q_id": a.q_id, "q_text": text.get(a.q_id), "response": a.response, "notes": a.notes} for a in body.answers]}
        await db[WEEKLY].insert_one(dict(row))
        return {"ok": True, "checkin": row}

    @r.post("/residents/{rid}/ambassador-checkin")
    async def amb_submit(rid: str, body: CheckinIn, user=Depends(get_user)):
        return await submit("ambassador", rid, body, user)

    @r.post("/residents/{rid}/spiritual-checkin")
    async def spi_submit(rid: str, body: CheckinIn, user=Depends(get_user)):
        return await submit("spiritual", rid, body, user)

    @r.get("/residents/{rid}/ambassador-checkins")
    async def amb_hist(rid: str, user=Depends(get_user)):  # noqa: ARG001
        return {"rows": await db[WEEKLY].find({"resident_id": rid, "kind": "ambassador", "archived": {"$ne": True}}, {"_id": 0}).sort("submitted_at", -1).to_list(200)}

    @r.get("/residents/{rid}/spiritual-checkins")
    async def spi_hist(rid: str, user=Depends(get_user)):  # noqa: ARG001
        return {"rows": await db[WEEKLY].find({"resident_id": rid, "kind": "spiritual", "archived": {"$ne": True}}, {"_id": 0}).sort("submitted_at", -1).to_list(200)}

    return r
