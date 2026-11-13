"""Pillar Board: one row per active resident, one cell per pillar, with the next action and the gap to the expected week."""
from datetime import datetime, timezone

from fastapi import APIRouter, Depends

from .access import resident_scope
from .common import C
from .pillar_logic import program_clock
from .pillar_seed import PILLAR_IDS
from .stabilization import waiting_reviews

TOUCHPOINT_DAYS = 7
ORDER = ("review", "overdue", "waiting", "not_started", "assign_next", "up_to_date")


def _days(iso):
    if not iso:
        return None
    return (datetime.now(timezone.utc) - datetime.fromisoformat(str(iso).replace("Z", "+00:00"))).days


def _cell(pid, expected, assigns, homework, lead):
    done = [a["program_week"] for a in assigns if a["status"] == "staff_assessed"]
    last = max(done) if done else 0
    submitted = [a for a in assigns if a["status"] == "resident_submitted"]
    pending = [a for a in assigns if a["status"] == "pending"]
    overdue = [h for h in homework if h.get("status") == "overdue"]
    if submitted:
        state, since = "review", min(a.get("submitted_at") or a["assigned_at"] for a in submitted)
    elif overdue:
        state, since = "overdue", min(h.get("due_at") or h["assigned_at"] for h in overdue)
    elif pending:
        state, since = "waiting", min(a["assigned_at"] for a in pending)
    elif not assigns:
        state, since = "not_started", None
    elif last < expected:
        state, since = "assign_next", None
    else:
        state, since = "up_to_date", None
    open_a = (submitted or pending or [None])[0]
    return {"pillar_id": pid, "state": state, "last_week": last, "assessed": len(done), "behind": max(expected - last, 0),
            "days": _days(since), "open_week": open_a and open_a["program_week"], "lead": lead}


def build(db, get_user) -> APIRouter:
    r = APIRouter(prefix="/re", tags=["pillar-board"])

    @r.get("/pillar-board")
    async def pillar_board(view: str = "active", user=Depends(get_user)):  # noqa: ARG001
        from .archive import view_filter  # noqa: PLC0415
        await db[C["homework_tasks"]].update_many(
            {"archived": {"$ne": True}, "status": {"$in": ["assigned", "pending_resident_response"]}, "due_at": {"$lt": datetime.now(timezone.utc).isoformat()}},
            {"$set": {"status": "overdue", "updated_at": datetime.now(timezone.utc).isoformat()}})
        sc = resident_scope(user)
        view_counts = {v: await db[C["residents"]].count_documents({**view_filter(v), **sc}) for v in ("active", "archived", "all")}
        residents = await db[C["residents"]].find({**view_filter(view), **sc}, {"_id": 0, "id": 1, "first_name": 1, "last_name": 1,
                                                                        "intake_date": 1, "pillar_leads": 1, "status": 1, "roadmap.stabilization": 1}).to_list(2000)
        ids = [x["id"] for x in residents]
        by = {}
        async for a in db[C["pillar_assignments"]].find({"resident_id": {"$in": ids}, "archived": {"$ne": True}}, {"_id": 0, "resident_id": 1, "pillar_id": 1,
                                                        "program_week": 1, "status": 1, "assigned_at": 1, "submitted_at": 1}):
            by.setdefault((a["resident_id"], a["pillar_id"]), []).append(a)
        hw = {}
        async for h in db[C["homework_tasks"]].find({"resident_id": {"$in": ids}, "status": "overdue", "archived": {"$ne": True}},
                                                    {"_id": 0, "resident_id": 1, "pillar_id": 1, "status": 1, "due_at": 1, "assigned_at": 1}):
            hw.setdefault((h["resident_id"], h.get("pillar_id")), []).append(h)
        last_tp = {}
        async for t in db["re_resident_reviews"].find({"resident_id": {"$in": ids}}, {"_id": 0, "resident_id": 1, "reviewed_at": 1,
                                                                                       "reviewed_by": 1, "days": 1}):
            if t["reviewed_at"] > last_tp.get(t["resident_id"], {}).get("reviewed_at", ""):
                last_tp[t["resident_id"]] = t
        rows = []
        for res in residents:
            _, day, expected = program_clock(res.get("intake_date"))
            leads = res.get("pillar_leads") or {}
            cells = [_cell(pid, expected, by.get((res["id"], pid), []), hw.get((res["id"], pid), []),
                           leads.get(pid) and {"name": leads[pid].get("name"), "email": leads[pid].get("email")}) for pid in PILLAR_IDS]
            rv = last_tp.get(res["id"]) or {}
            tp = rv.get("reviewed_at")
            tp_days = _days(tp)
            rows.append({"resident_id": res["id"], "archived": res.get("status") == "archived", "name": f"{res.get('first_name', '')} {res.get('last_name', '')}".strip(),
                         "program_day": day, "expected_week": expected, "cells": cells,
                         "pace": "ON_TRACK" if min(c["last_week"] for c in cells) >= expected - 1 else "BEHIND",
                         "total_behind": sum(c["behind"] for c in cells), "last_touchpoint": tp, "touchpoint_days": tp_days,
                         "last_review_by": (rv.get("reviewed_by") or {}).get("name"), "last_review_days": rv.get("days"),
                         "touchpoint_due": tp_days is None or tp_days >= TOUCHPOINT_DAYS, "roadmap_review": waiting_reviews(res)})
        rows.sort(key=lambda x: (-x["total_behind"], x["name"]))
        counts = {s: sum(1 for x in rows for c in x["cells"] if c["state"] == s) for s in ORDER}
        counts["touchpoint_due"] = sum(1 for x in rows if x["touchpoint_due"])
        counts["review"] += sum(len(x["roadmap_review"]) for x in rows)  # Life Pass roadmap answers waiting for staff
        return {"rows": rows, "counts": counts, "view_counts": view_counts, "touchpoint_days": TOUCHPOINT_DAYS}

    return r
