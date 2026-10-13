"""par_assignments — partner ↔ resident (mentor / caseworker) or program-wide (ambassador). active → ended."""
from datetime import date
from typing import Optional

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from finance_engine.common import actor, now, resident_or_404
from finance_engine.workflow import build_workflow_router

from .common import C, ENGINE, RESIDENT_TYPES, partner_names

STATUSES = ("active", "ended")


class AssignmentIn(BaseModel):
    partner_id: str
    resident_id: Optional[str] = None
    end_date: Optional[str] = None
    notes: str = ""


async def _create(db, body: AssignmentIn, user: dict) -> dict:
    p = await db[C["partners"]].find_one({"id": body.partner_id}, {"_id": 0, "type": 1, "status": 1})
    if not p:
        raise HTTPException(status_code=404, detail="Partner not found")
    if p["status"] == "inactive":
        raise HTTPException(status_code=409, detail="Partner is inactive")
    rid = body.resident_id or None
    if p["type"] in RESIDENT_TYPES and not rid:
        raise HTTPException(status_code=422, detail="Mentors and caseworkers must be assigned to a specific resident")
    if p["type"] == "org_ambassador" and rid:
        raise HTTPException(status_code=422, detail="Org ambassadors can only be assigned program-wide")
    if rid:
        await resident_or_404(db, rid)
    if await db[C["assignments"]].find_one({"partner_id": body.partner_id, "resident_id": rid, "status": "active"},
                                           {"_id": 1}):
        raise HTTPException(status_code=409, detail="This partner already has an active assignment here")
    return {"partner_id": body.partner_id, "resident_id": rid, "assigned_by": actor(user), "assigned_at": now(),
            "end_date": body.end_date, "notes": body.notes.strip()}


async def _end_fields(db, rec, body, user) -> dict:
    return {"end_date": rec.get("end_date") if rec.get("end_date") and rec["end_date"] <= date.today().isoformat()
            else date.today().isoformat(), "ended_by": actor(user), "ended_at": now()}


async def _summary(db, scope: dict) -> dict:
    return {"count": await db[C["assignments"]].count_documents({"status": "active"})}


async def _enrich(db, rows: list) -> list:
    return await partner_names(db, rows)


def build(db, get_user) -> APIRouter:
    return build_workflow_router(
        db, get_user, coll="assignments", collection=C["assignments"], prefix="/par/assignments", label="Assignment",
        ref_type="assignment", create_model=AssignmentIn, on_create=_create, initial="active", statuses=STATUSES,
        summary=_summary, sa_only=True, enrich=_enrich, engine=ENGINE, tag="partner-engine", sort=("assigned_at", -1),
        transitions={"end": {"frm": ("active",), "to": "ended", "fields": _end_fields}})
