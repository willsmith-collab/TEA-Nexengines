"""par_assignments — partner ↔ resident (mentor / caseworker) or program-wide (ambassadors may also take individual residents). active → ended."""
from datetime import date
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException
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


class ResidentAssignIn(BaseModel):
    partner_id: str
    end_date: Optional[str] = None
    notes: str = ""


def build_resident(db, get_user) -> APIRouter:
    """Resident file → Profile card: list / assign / end this resident's partners. Same rules (_create, _end_fields) as the Partner Engine window."""
    from finance_engine.common import history_entry, new_id  # noqa: PLC0415
    from resident_engine.access import has  # noqa: PLC0415
    r = APIRouter(prefix="/par/resident-partners", tags=["partner-engine"])
    A = db[C["assignments"]]

    def _staff(user: dict) -> None:
        if user.get("role") in ("partner_user", "resident"):
            raise HTTPException(status_code=403, detail="Staff only")

    def _can(user: dict) -> bool:
        return has(user, "assign_partners")

    def _need(user: dict) -> None:
        _staff(user)
        if not _can(user):
            raise HTTPException(status_code=403, detail="You don't have permission to assign partners")

    @r.get("/{rid}")
    async def list_for(rid: str, user=Depends(get_user)):
        _staff(user)
        await resident_or_404(db, rid)
        rows = await _enrich(db, await A.find({"resident_id": rid, "status": "active", "archived": {"$ne": True}}, {"_id": 0, "history": 0}).sort("assigned_at", -1).to_list(100))
        out = {"assignments": rows, "can_assign": _can(user)}
        if out["can_assign"]:
            taken = {x["partner_id"] for x in rows}
            out["partners"] = [p async for p in db[C["partners"]].find({"status": {"$ne": "inactive"}, "id": {"$nin": list(taken)}},
                                                                     {"_id": 0, "id": 1, "first_name": 1, "last_name": 1, "organization": 1, "type": 1, "status": 1}).sort("first_name", 1)]
        return out

    @r.post("/{rid}", status_code=201)
    async def assign(rid: str, body: ResidentAssignIn, user=Depends(get_user)):
        _need(user)
        res = await resident_or_404(db, rid)
        if (res or {}).get("status") in ("archived", "exited"):
            raise HTTPException(status_code=409, detail="Archived and exited residents can't be assigned to a partner")
        fields = await _create(db, AssignmentIn(partner_id=body.partner_id, resident_id=rid, end_date=body.end_date, notes=body.notes), user)
        doc = {"id": new_id(), **fields, "status": "active", "void_reason": None, "document_url": None, "history": [history_entry(user, None, "active", "Assigned from the resident file")],
               "created_by": actor(user), "engine_recommendation": ENGINE, "created_at": now()}
        await A.insert_one(dict(doc))
        return await list_for(rid, user)

    @r.post("/{rid}/{aid}/end")
    async def end(rid: str, aid: str, user=Depends(get_user)):
        _need(user)
        rec = await A.find_one({"id": aid, "resident_id": rid}, {"_id": 0})
        if not rec:
            raise HTTPException(status_code=404, detail="Assignment not found")
        if rec["status"] != "active":
            raise HTTPException(status_code=409, detail=f"Assignment is {rec['status']}")
        extra = await _end_fields(db, rec, None, user)
        res = await A.update_one({"id": aid, "status": "active"}, {"$set": {"status": "ended", **extra},
                                                                  "$push": {"history": history_entry(user, "active", "ended", "Ended from the resident file")}})
        if not res.modified_count:
            raise HTTPException(status_code=409, detail="Assignment changed — reload and try again")
        return await list_for(rid, user)

    return r
