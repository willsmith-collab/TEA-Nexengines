"""par_referrals — prospective-resident referrals: submitted → reviewing → accepted / declined (or withdrawn).
Accepted referrals convert once into a re_residents record (name + contact pre-filled)."""
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from finance_engine.common import actor, history_entry, now, require_super
from finance_engine.workflow import build_workflow_router, stamp
from resident_engine.residents import ResidentIn, create_resident

from .common import C, ENGINE, has_perm, partner_names

STATUSES = ("submitted", "reviewing", "accepted", "declined", "withdrawn")
OPEN = ("submitted", "reviewing")


class ReferralBase(BaseModel):
    referral_date: str
    first_name: str
    last_name: str
    phone: str = ""
    email: str = ""
    age: Optional[int] = Field(default=None, ge=0, le=120)
    situation_summary: str


class ReferralIn(ReferralBase):
    submitted_by: str


def clean(body: ReferralBase) -> dict:
    if not body.first_name.strip() or not body.last_name.strip() or not body.situation_summary.strip():
        raise HTTPException(status_code=422, detail="First name, last name and a situation summary are required")
    return {"referral_date": body.referral_date, "first_name": body.first_name.strip(),
            "last_name": body.last_name.strip(), "phone": body.phone.strip(), "email": body.email.strip().lower(),
            "age": body.age, "situation_summary": body.situation_summary.strip(), "reviewed_by": None,
            "reviewed_at": None, "decision_notes": None, "resident_id": None, "converted_at": None}


async def _create(db, body: ReferralIn, user: dict) -> dict:
    p = await db[C["partners"]].find_one({"id": body.submitted_by}, {"_id": 0})
    if not p:
        raise HTTPException(status_code=404, detail="Partner not found")
    if not await has_perm(db, p, "submit_referrals"):
        raise HTTPException(status_code=403, detail="That partner does not have submit_referrals")
    return {"submitted_by": body.submitted_by, **clean(body)}


async def _summary(db, scope: dict) -> dict:
    return {s: await db[C["referrals"]].count_documents({"status": s}) for s in OPEN}


async def _enrich(db, rows: list) -> list:
    return await partner_names(db, rows)


def build(db, get_user) -> APIRouter:
    r = build_workflow_router(
        db, get_user, coll="referrals", collection=C["referrals"], prefix="/par/referrals", label="Referral",
        ref_type="referral", create_model=ReferralIn, on_create=_create, initial="submitted", statuses=STATUSES,
        summary=_summary, sa_only=True, enrich=_enrich, engine=ENGINE, tag="partner-engine",
        sort=("referral_date", -1),
        transitions={
            "review": {"frm": ("submitted",), "to": "reviewing", "fields": stamp("reviewed_by", "reviewed_at")},
            "accept": {"frm": OPEN, "to": "accepted", "note_field": "decision_notes",
                       "fields": stamp("reviewed_by", "reviewed_at")},
            "decline": {"frm": OPEN, "to": "declined", "note": True, "note_field": "decision_notes",
                        "fields": stamp("reviewed_by", "reviewed_at")},
            "withdraw": {"frm": OPEN, "to": "withdrawn", "note_field": "decision_notes"},
        })

    @r.post("/{rid}/convert", status_code=201)
    async def convert(rid: str, user=Depends(get_user)):
        require_super(user, "convert referrals")
        rec = await r.load(rid, user)
        if rec["status"] != "accepted":
            raise HTTPException(status_code=409, detail="Only accepted referrals can be converted")
        claim = await db[C["referrals"]].update_one({"id": rid, "resident_id": None}, {"$set": {"resident_id": "pending"}})
        if not claim.modified_count:
            raise HTTPException(status_code=409, detail="Referral was already converted")
        try:
            res = await create_resident(db, ResidentIn(first_name=rec["first_name"], last_name=rec["last_name"],
                                                       intake_date=now()[:10]), user)
        except Exception:
            await db[C["referrals"]].update_one({"id": rid}, {"$set": {"resident_id": None}})
            raise
        contact = {"phone": rec.get("phone") or None, "email": rec.get("email") or None}
        await db.re_residents.update_one({"id": res["id"]}, {"$set": {"contact": contact, "referral_id": rid}})
        from .questionnaire import migrate  # noqa: PLC0415
        await migrate(db, rid, res["id"], user)
        await db[C["referrals"]].update_one({"id": rid}, {
            "$set": {"resident_id": res["id"], "converted_at": now(), "converted_by": actor(user)},
            "$push": {"history": history_entry(user, "accepted", "accepted", f"Converted to resident {res['id']}")}})
        return {"resident": {"id": res["id"], "first_name": res["first_name"], "last_name": res["last_name"],
                             "contact": contact}, "referral": (await r.names([r.view(await r.load(rid, user))]))[0]}

    return r
