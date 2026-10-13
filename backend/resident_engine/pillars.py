from datetime import datetime, timedelta, timezone
from typing import Optional

from fastapi import APIRouter, Depends, Header, HTTPException, Query
from pydantic import BaseModel

from .common import C, actor, get_or_404, is_super_admin, new_id, now
from .pillar_llm import DEFAULT_CAP, get_cap, get_node, month_key
from .pillar_logic import maybe_advance_phase, post_revenue, recompute_state
from .pillar_seed import PILLAR_IDS
from .portal import resident_for_token

OPEN_HW = ["assigned", "pending_resident_response", "overdue"]
MIN_REASON, MIN_STAFF = 100, 250


class AssignIn(BaseModel):
    pillar_id: str
    program_week: Optional[int] = None


class SubmitIn(BaseModel):
    option_id: str
    reason: str


class StaffResponseIn(BaseModel):
    response: str


class BudgetPatch(BaseModel):
    monthly_fresh_cap: int


async def mark_overdue(db, flt: dict) -> None:
    await db[C["homework_tasks"]].update_many(
        {**flt, "status": {"$in": ["assigned", "pending_resident_response"]}, "due_at": {"$lt": now()}},
        {"$set": {"status": "overdue", "updated_at": now()}})


async def _profile_slice(db, resident: dict) -> dict:
    state = await recompute_state(db, resident)
    return {"pace_status": state["pace_status"]}


async def submit_assignment(db, resident_id: str, assignment_id: str, body: SubmitIn, who: dict) -> dict:
    a = await get_or_404(db, "pillar_assignments", assignment_id, "Assignment")
    if a["resident_id"] != resident_id:
        raise HTTPException(status_code=404, detail="Assignment not found")
    if a["status"] != "pending":
        raise HTTPException(status_code=409, detail="This assignment was already submitted")
    if len(body.reason.strip()) < MIN_REASON:
        raise HTTPException(status_code=422, detail=f"Reason must be at least {MIN_REASON} characters")
    opt = next((o for o in a["node_snapshot"]["options"] if o["id"] == body.option_id), None)
    if not opt:
        raise HTTPException(status_code=422, detail="Unknown option")
    ts, hw = now(), opt.get("homework_task") or {}
    due_days = int(hw.get("due_days") or 5)
    await db[C["homework_tasks"]].update_one({"id": a["homework_task_id"]}, {"$set": {
        "title": hw.get("title") or a["node_snapshot"]["question_text"], "steps": hw.get("steps") or [],
        "description": " · ".join(hw.get("steps") or []), "due_days": due_days,
        "due_at": (datetime.now(timezone.utc) + timedelta(days=due_days)).isoformat(),
        "urgent": bool(opt.get("urgent_if_selected")), "status": "awaiting_verification",
        "completed_at": ts, "updated_at": ts}})
    await db[C["pillar_assignments"]].update_one({"id": assignment_id}, {"$set": {
        "status": "resident_submitted", "selected_option": {"id": opt["id"], "letter": opt.get("letter"),
                                                            "text": opt.get("text")},
        "resident_reason": body.reason.strip(), "submitted_at": ts, "submitted_by": who, "updated_at": ts}})
    return await get_or_404(db, "pillar_assignments", assignment_id, "Assignment")


def build(db, get_user) -> APIRouter:
    r = APIRouter(prefix="/re", tags=["pillar-engine"])

    def require_sa(user=Depends(get_user)):
        if not is_super_admin(user):
            raise HTTPException(status_code=403, detail="Super admin only")
        return user

    @r.get("/pillars")
    async def list_pillars(user=Depends(get_user)):  # noqa: ARG001
        return {"pillars": await db[C["pillars"]].find({}, {"_id": 0}).sort("order", 1).to_list(10)}

    @r.get("/pillar-assignments")
    async def list_assignments(status: Optional[str] = None, resident_id: Optional[str] = None,
                               user=Depends(get_user)):  # noqa: ARG001
        flt = {k: v for k, v in {"status": status, "resident_id": resident_id}.items() if v}
        docs = await db[C["pillar_assignments"]].find(flt, {"_id": 0}).sort("assigned_at", -1).to_list(1000)
        return {"assignments": docs}

    @r.post("/residents/{rid}/pillar-assignments", status_code=201)
    async def create_assignment(rid: str, body: AssignIn, user=Depends(get_user)):
        res = await get_or_404(db, "residents", rid, "Resident")
        if res.get("status") != "active":
            raise HTTPException(status_code=409, detail="Resident is not active")
        pillar = await db[C["pillars"]].find_one({"id": body.pillar_id}, {"_id": 0})
        if not pillar:
            raise HTTPException(status_code=422, detail="Unknown pillar")
        if await db[C["pillar_assignments"]].find_one(
                {"resident_id": rid, "pillar_id": body.pillar_id, "status": {"$ne": "staff_assessed"}}):
            raise HTTPException(status_code=409, detail="This pillar already has an open task for the resident")
        state = await recompute_state(db, res)
        week = body.program_week or state["pillar_progress"][body.pillar_id]["last_week"] + 1
        if not 1 <= week <= state["expected_week"]:
            raise HTTPException(status_code=422, detail=f"Week {week} is beyond the resident's expected week "
                                                        f"({state['expected_week']})")
        if await db[C["pillar_assignments"]].find_one({"resident_id": rid, "pillar_id": body.pillar_id,
                                                       "program_week": week}):
            raise HTTPException(status_code=409, detail=f"Week {week} is already assigned for this pillar")
        node = await get_node(db, pillar, week, {"pace_status": state["pace_status"]})
        ts, aid, hid, who = now(), new_id(), new_id(), actor(user)
        hw = {"id": hid, "resident_id": rid, "pillar_id": pillar["id"], "program_week": week,
              "title": f"Week {week} · {pillar['name']}", "description": node["question_text"], "steps": [],
              "due_days": 5, "due_at": (datetime.now(timezone.utc) + timedelta(days=5)).isoformat(),
              "status": "assigned", "pillar_assignment_id": aid, "completed_at": None, "verified_by": None,
              "verified_at": None, "staff_response": None, "assigned_at": ts, "created_at": ts}
        snapshot = {k: node.get(k) for k in ("id", "pillar_id", "program_week", "educational_prompt",
                                             "question_text", "options", "generated_by")}
        a = {"id": aid, "resident_id": rid, "pillar_id": pillar["id"], "program_week": week, "status": "pending",
             "node_snapshot": snapshot, "assigned_by": who, "assigned_at": ts, "selected_option": None,
             "resident_reason": None, "submitted_at": None, "homework_task_id": hid, "staff_response": None,
             "staff_response_at": None, "staff_response_by": None, "created_at": ts}
        await db[C["homework_tasks"]].insert_one(dict(hw))
        await db[C["pillar_assignments"]].insert_one(dict(a))
        return {"assignment": a, "homework_task": hw}

    @r.post("/residents/{rid}/pillar-assignments/{aid}/submit")
    async def submit(rid: str, aid: str, body: SubmitIn, token: Optional[str] = Query(None),
                     authorization: Optional[str] = Header(None)):
        if token:
            res = await resident_for_token(db, token)
            if res["id"] != rid:
                raise HTTPException(status_code=403, detail="This link belongs to a different resident")
            who = {"id": rid, "name": "resident (portal)", "email": None}
        else:
            who = actor(await get_user(authorization))
        return await submit_assignment(db, rid, aid, body, who)

    @r.post("/pillar-assignments/{aid}/staff-response")
    async def staff_response(aid: str, body: StaffResponseIn, user=Depends(get_user)):
        a = await get_or_404(db, "pillar_assignments", aid, "Assignment")
        if a["status"] != "resident_submitted":
            raise HTTPException(status_code=409, detail="Only submitted assignments can be verified")
        if len(body.response.strip()) < MIN_STAFF:
            raise HTTPException(status_code=422, detail=f"Staff response must be at least {MIN_STAFF} characters")
        ts, who = now(), actor(user)
        await db[C["homework_tasks"]].update_one({"id": a["homework_task_id"]}, {"$set": {
            "status": "verified", "verified_by": who, "verified_at": ts, "staff_response": body.response.strip(),
            "updated_at": ts}})
        await db[C["pillar_assignments"]].update_one({"id": aid}, {"$set": {
            "status": "staff_assessed", "staff_response": body.response.strip(), "staff_response_at": ts,
            "staff_response_by": who, "updated_at": ts}})
        res = await get_or_404(db, "residents", a["resident_id"], "Resident")
        payouts = await post_revenue(db, res, a, {**user, **who})
        state = await recompute_state(db, res)
        advanced = await maybe_advance_phase(db, res, a["program_week"], who)
        return {"assignment": await get_or_404(db, "pillar_assignments", aid, "Assignment"),
                "payouts": payouts, "participant_state": state, "phase_advanced": advanced}

    @r.get("/residents/{rid}/queue")
    async def queue(rid: str, user=Depends(get_user)):  # noqa: ARG001
        res = await get_or_404(db, "residents", rid, "Resident")
        state = await recompute_state(db, res)
        out = []
        for pid in PILLAR_IDS:
            week = state["pillar_progress"][pid]["last_week"] + 1
            if week > state["expected_week"]:
                out.append({"pillar_id": pid, "program_week": week, "node": None, "reason": "ahead_of_schedule"})
                continue
            pillar = await db[C["pillars"]].find_one({"id": pid}, {"_id": 0})
            out.append({"pillar_id": pid, "program_week": week,
                        "node": await get_node(db, pillar, week, {"pace_status": state["pace_status"]})})
        return {"queue": out, "participant_state": state}

    @r.get("/residents/{rid}/pillar-summary")
    async def summary(rid: str, user=Depends(get_user)):  # noqa: ARG001
        res = await get_or_404(db, "residents", rid, "Resident")
        await mark_overdue(db, {"resident_id": rid})
        return {
            "participant_state": await recompute_state(db, res),
            "assignments": await db[C["pillar_assignments"]].find({"resident_id": rid}, {"_id": 0})
            .sort("assigned_at", -1).to_list(500),
            "homework": await db[C["homework_tasks"]].find({"resident_id": rid}, {"_id": 0})
            .sort("assigned_at", -1).to_list(500),
        }

    @r.get("/pillar-board")
    async def pillar_board(user=Depends(get_user)):  # noqa: ARG001
        await mark_overdue(db, {})
        residents = {d["id"]: d for d in await db[C["residents"]].find(
            {"status": "active"}, {"_id": 0, "id": 1, "first_name": 1, "last_name": 1, "preferred_name": 1,
                                   "intake_date": 1}).to_list(5000)}
        assigns = await db[C["pillar_assignments"]].find({}, {"_id": 0, "node_snapshot": 0}).to_list(20000)
        hw = {h["id"]: h for h in await db[C["homework_tasks"]].find(
            {"status": {"$nin": ["verified", "waived"]}}, {"_id": 0, "id": 1, "status": 1, "urgent": 1,
                                                          "due_at": 1}).to_list(20000)}
        states = {s["resident_id"]: s for s in await db[C["participant_state"]].find(
            {}, {"_id": 0, "resident_id": 1, "pillar_progress": 1, "expected_week": 1}).to_list(5000)}

        def name(r):
            return f"{r['first_name']} {r['last_name']}"

        board = []
        for p in await db[C["pillars"]].find({}, {"_id": 0}).sort("order", 1).to_list(10):
            mine = [a for a in assigns if a["pillar_id"] == p["id"]]
            open_rows, open_ids = [], set()
            for a in mine:
                if a["status"] == "staff_assessed" or a["resident_id"] not in residents:
                    continue
                h = hw.get(a["homework_task_id"]) or {}
                open_ids.add(a["resident_id"])
                open_rows.append({"assignment_id": a["id"], "resident_id": a["resident_id"],
                                  "resident_name": name(residents[a["resident_id"]]), "program_week": a["program_week"],
                                  "status": a["status"], "homework_status": h.get("status"),
                                  "urgent": bool(h.get("urgent")), "due_at": h.get("due_at"),
                                  "assigned_at": a["assigned_at"]})
            unassigned = [{"resident_id": rid, "resident_name": name(r),
                           "next_week": ((states.get(rid) or {}).get("pillar_progress", {}).get(p["id"], {})
                                         .get("last_week", 0)) + 1}
                          for rid, r in residents.items() if rid not in open_ids]
            board.append({
                "pillar": p,
                "counts": {"total": len(mine), **{s: sum(1 for a in mine if a["status"] == s)
                                                  for s in ("pending", "resident_submitted", "staff_assessed")}},
                "assigned": sorted([x for x in open_rows if x["status"] == "pending"], key=lambda x: x["assigned_at"]),
                "review": sorted([x for x in open_rows if x["status"] == "resident_submitted"],
                                 key=lambda x: x["assigned_at"]),
                "not_assigned": sorted(unassigned, key=lambda x: x["resident_name"]),
            })
        return {"board": board}

    @r.get("/llm-budget")
    async def llm_budget(user=Depends(require_sa)):  # noqa: ARG001
        months = await db[C["llm_budget"]].find({"month": {"$ne": "config"}}, {"_id": 0}).sort("month", -1).to_list(24)
        cur = next((m for m in months if m["month"] == month_key()), {"month": month_key(), "fresh_calls": 0,
                                                                     "cached_hits": 0, "total_requests": 0})
        cap = await get_cap(db)
        return {"current": cur, "monthly_fresh_cap": cap, "remaining": max(cap - cur.get("fresh_calls", 0), 0),
                "history": months, "default_cap": DEFAULT_CAP}

    @r.patch("/llm-budget")
    async def set_budget(body: BudgetPatch, user=Depends(require_sa)):
        if body.monthly_fresh_cap < 0:
            raise HTTPException(status_code=422, detail="Cap cannot be negative")
        await db[C["llm_budget"]].update_one({"month": "config"}, {"$set": {
            "monthly_fresh_cap": body.monthly_fresh_cap, "updated_at": now(), "updated_by": actor(user)}}, upsert=True)
        return {"monthly_fresh_cap": body.monthly_fresh_cap}

    @r.get("/pillar-health")
    async def pillar_health(user=Depends(require_sa)):  # noqa: ARG001
        await mark_overdue(db, {})
        pa, hw = db[C["pillar_assignments"]], db[C["homework_tasks"]]
        per = []
        for p in await db[C["pillars"]].find({}, {"_id": 0}).sort("order", 1).to_list(10):
            f = {"pillar_id": p["id"]}
            per.append({**{k: p[k] for k in ("id", "name", "color_hex", "icon_key")},
                        "pending": await pa.count_documents({**f, "status": "pending"}),
                        "resident_submitted": await pa.count_documents({**f, "status": "resident_submitted"}),
                        "staff_assessed": await pa.count_documents({**f, "status": "staff_assessed"}),
                        "overdue": await hw.count_documents({**f, "status": "overdue"}),
                        "urgent": await hw.count_documents({**f, "urgent": True, "status": "awaiting_verification"})})
        states = await db[C["participant_state"]].find({}, {"_id": 0, "completion_pct": 1, "pace_status": 1}).to_list(5000)
        return {"pillars": per, "residents_tracked": len(states),
                "avg_completion_pct": round(sum(s["completion_pct"] for s in states) / len(states), 2) if states else 0,
                "behind": sum(1 for s in states if s.get("pace_status") == "BEHIND")}

    return r

