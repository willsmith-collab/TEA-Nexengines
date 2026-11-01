"""PACT Life Pass app — resident screens (portal token): homework, pillar answers, memos, roadmap/milestones, calendar."""
from datetime import datetime, timedelta, timezone
from typing import Optional

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from .common import C, now
from .pillars import SubmitIn, submit_assignment
from .portal import resident_for_token

OPEN_HW = ("assigned", "pending_resident_response", "overdue")


class HomeworkIn(BaseModel):
    reflection_notes: str


class StsIn(BaseModel):
    selected_option_id: str
    reason: str


class ReplyIn(BaseModel):
    body: str


def build(db, get_user) -> APIRouter:
    r = APIRouter(prefix="/lp", tags=["life-pass-portal"])

    async def resident(token: Optional[str]) -> dict:
        if not token:
            raise HTTPException(status_code=401, detail="Missing portal token")
        return await resident_for_token(db, token)

    @r.get("/portal/resident/homework")
    async def homework(token: Optional[str] = None):
        res = await resident(token)
        rows = await db[C["homework_tasks"]].find({"resident_id": res["id"], "archived": {"$ne": True}, "status": {"$ne": "archived"}}, {"_id": 0}).sort("assigned_at", -1).to_list(500)
        groups = {}
        for h in rows:
            groups.setdefault(h.get("pillar_id") or "OTHER", []).append(h)
        tallies = {s: sum(1 for h in rows if h["status"] == s) for s in ("assigned", "pending_resident_response", "awaiting_verification", "verified", "overdue")}
        return {"tasks": rows, "groups": groups, "tallies": {**tallies, "open": sum(1 for h in rows if h["status"] in OPEN_HW), "total": len(rows)}}

    @r.post("/portal/resident/homework/{hid}/submit")
    async def submit_homework(hid: str, body: HomeworkIn, token: Optional[str] = None):
        res = await resident(token)
        if not body.reflection_notes.strip():
            raise HTTPException(status_code=422, detail="Please write your reflection before submitting")
        ts = now()
        out = await db[C["homework_tasks"]].find_one_and_update(
            {"id": hid, "resident_id": res["id"], "archived": {"$ne": True}, "status": {"$in": [*OPEN_HW, "awaiting_verification"]}},
            {"$set": {"status": "awaiting_verification", "reflection_notes": body.reflection_notes.strip(), "submitted_at": ts, "updated_at": ts,
                      "submitted_via": "life_pass_app"}}, projection={"_id": 0}, return_document=True)
        if not out:
            raise HTTPException(status_code=409, detail="This task is not open for submission")
        if out.get("pillar_assignment_id"):
            from .hw_ai import kick  # noqa: PLC0415
            kick(db, out["pillar_assignment_id"])
        return {"ok": True, "task": out}

    @r.get("/portal/resident/sts-assignments")
    async def sts(token: Optional[str] = None):
        res = await resident(token)
        from .portal import _gate  # noqa: PLC0415
        rows = await db[C["pillar_assignments"]].find({"resident_id": res["id"], "archived": {"$ne": True}}, {"_id": 0}).sort("assigned_at", -1).to_list(500)
        return {"rows": [_gate(x) for x in rows]}

    @r.post("/portal/resident/sts-assignments/{aid}/submit")
    async def sts_submit(aid: str, body: StsIn, token: Optional[str] = None):
        res = await resident(token)
        from .lp_common import portal_who  # noqa: PLC0415
        who = portal_who(res, {"id": res["id"], "name": res.get("preferred_name") or res.get("first_name"), "email": None, "kind": "resident"})
        return await submit_assignment(db, res["id"], aid, SubmitIn(option_id=body.selected_option_id, reason=body.reason), who)

    @r.get("/portal/resident/memos")
    async def memos(token: Optional[str] = None):
        res = await resident(token)
        rows = await db[C["memos"]].find({"resident_id": res["id"], "status": "open"}, {"_id": 0, "sms": 0, "author.email": 0}).sort("created_at", -1).to_list(100)
        return {"memos": rows, "rows": rows}

    @r.post("/portal/resident/memos/{mid}/reply")
    async def memo_reply(mid: str, body: ReplyIn, token: Optional[str] = None):
        res = await resident(token)
        m = await db[C["memos"]].find_one({"id": mid, "resident_id": res["id"]}, {"_id": 0})
        if not m:
            raise HTTPException(status_code=404, detail="Memo not found")
        if m["status"] != "open" or not body.body.strip():
            raise HTTPException(status_code=409, detail="Memo is archived" if m["status"] != "open" else "Reply is empty")
        from .memos import notify_staff_of_reply, portal_reply  # noqa: PLC0415
        rep = portal_reply(res, body.body)
        await db[C["memos"]].update_one({"id": mid}, {"$push": {"replies": rep}, "$set": {"last_reply_at": rep["at"], "last_reply_by_kind": rep["by_kind"]}})
        await notify_staff_of_reply(m, res, rep)
        return {"ok": True, "reply": rep}

    @r.get("/portal/resident/roadmap")
    async def roadmap(token: Optional[str] = None):
        res = await resident(token)
        state = await db[C["participant_state"]].find_one({"resident_id": res["id"]}, {"_id": 0})
        return {"roadmap": res.get("roadmap") or {}, "pillar_progress": (state or {}).get("pillar_progress"), "pace_status": (state or {}).get("pace_status"),
                "expected_week": (state or {}).get("expected_week"), "phase": res.get("current_phase")}

    @r.get("/portal/resident/milestones")
    async def milestones(token: Optional[str] = None):
        res = await resident(token)
        ms = ((res.get("roadmap") or {}).get("milestones")) or []
        done = sum(1 for m in ms if m.get("status") in ("completed", "done", "verified"))
        return {"milestones": ms, "counts": {"total": len(ms), "completed": done, "open": len(ms) - done}}

    async def events_for(rid: str, days_back: int = 30, days_ahead: int = 60):
        start = (datetime.now(timezone.utc) - timedelta(days=days_back)).isoformat()
        end = (datetime.now(timezone.utc) + timedelta(days=days_ahead)).isoformat()
        return await db["sch_events"].find({"assigned_resident_ids": rid, "start_time": {"$gte": start, "$lte": end}, "status": {"$ne": "cancelled"}},
                                           {"_id": 0}).sort("start_time", 1).to_list(1000)

    @r.get("/portal/resident/weekly-agenda")
    async def agenda(token: Optional[str] = None):
        res = await resident(token)
        return {"items": await events_for(res["id"], 0, 7)}

    return r
