"""par_sponsorships — org-ambassador sponsorship commitments: active → completed / cancelled (note)."""
from typing import Optional

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from finance_engine.workflow import build_workflow_router, stamp

from .common import C, ENGINE, has_perm, partner_names

STATUSES = ("active", "completed", "cancelled")
KINDS = ("monthly", "one_time", "in_kind")


class SponsorshipIn(BaseModel):
    partner_id: str
    sponsorship_type: str
    amount: Optional[float] = Field(default=None, gt=0)
    description: str
    start_date: str
    end_date: Optional[str] = None
    notes: str = ""


async def _create(db, body: SponsorshipIn, user: dict) -> dict:
    p = await db[C["partners"]].find_one({"id": body.partner_id}, {"_id": 0})
    if not p:
        raise HTTPException(status_code=404, detail="Partner not found")
    if p["type"] != "org_ambassador" and not await has_perm(db, p, "manage_sponsorships"):
        raise HTTPException(status_code=422, detail="Sponsorships belong to org ambassador partners")
    if body.sponsorship_type not in KINDS:
        raise HTTPException(status_code=422, detail=f"sponsorship_type must be one of {list(KINDS)}")
    if body.sponsorship_type != "in_kind" and body.amount is None:
        raise HTTPException(status_code=422, detail="An amount is required for monthly and one-time sponsorships")
    if not body.description.strip():
        raise HTTPException(status_code=422, detail="A description is required")
    if body.end_date and body.end_date < body.start_date:
        raise HTTPException(status_code=422, detail="End date must be on or after the start date")
    return {"partner_id": body.partner_id, "sponsorship_type": body.sponsorship_type,
            "amount": None if body.sponsorship_type == "in_kind" else round(body.amount, 2),
            "description": body.description.strip(), "start_date": body.start_date, "end_date": body.end_date or None,
            "notes": body.notes.strip()}


async def sponsorship_totals(db, flt: Optional[dict] = None) -> dict:
    rows = await db[C["sponsorships"]].find({"status": "active", **(flt or {})},
                                            {"_id": 0, "sponsorship_type": 1, "amount": 1}).to_list(20000)
    return {"count": len(rows),
            "monthly": round(sum(x["amount"] or 0 for x in rows if x["sponsorship_type"] == "monthly"), 2)}


async def _summary(db, scope: dict) -> dict:
    return await sponsorship_totals(db)


async def _enrich(db, rows: list) -> list:
    return await partner_names(db, rows)


def build(db, get_user) -> APIRouter:
    return build_workflow_router(
        db, get_user, coll="sponsorships", collection=C["sponsorships"], prefix="/par/sponsorships",
        label="Sponsorship", ref_type="sponsorship", create_model=SponsorshipIn, on_create=_create, initial="active",
        statuses=STATUSES, summary=_summary, sa_only=True, enrich=_enrich, engine=ENGINE, tag="partner-engine",
        sort=("start_date", -1), doc_locked=("cancelled",),
        transitions={
            "complete": {"frm": ("active",), "to": "completed", "fields": stamp("completed_by", "completed_at")},
            "cancel": {"frm": ("active",), "to": "cancelled", "note": True, "note_field": "cancel_reason",
                       "fields": stamp("cancelled_by", "cancelled_at")},
        })
