"""Partner portal API (/api/par/portal/*). Partner token only. Every view is permission-gated, and resident
data is additionally scoped to the partner's active resident assignments unless access_all_residents is granted."""
import re
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException

from finance_engine.box_truth import display_balances
from finance_engine.common import derive_balances, history_entry, new_id, now
from resident_engine.common import decrypt
from resident_engine.pillar_logic import recompute_state

from .auth import system_actor
from .common import C, ENGINE, effective_permissions, has_perm, require_perm
from .referrals import ReferralBase, clean
from .stats import program_stats

PROFILE = {"_id": 0, "id": 1, "first_name": 1, "last_name": 1, "preferred_name": 1, "current_phase": 1, "status": 1,
           "intake_date": 1}


async def resident_scope(db, partner: dict) -> Optional[list]:
    """None = all residents (access_all_residents override); otherwise the actively assigned resident ids."""
    if await has_perm(db, partner, "access_all_residents"):
        return None
    return [x for x in await db[C["assignments"]].distinct(
        "resident_id", {"partner_id": partner["id"], "status": "active"}) if x]


def build(db, get_partner) -> APIRouter:
    r = APIRouter(prefix="/par/portal", tags=["partner-portal"])

    async def _resident(partner: dict, rid: str, perm: str) -> dict:
        await require_perm(db, partner, perm)
        scope = await resident_scope(db, partner)
        if scope is not None and rid not in scope:
            raise HTTPException(status_code=404, detail="Resident not found")
        res = await db.re_residents.find_one({"id": rid}, PROFILE)
        if not res:
            raise HTTPException(status_code=404, detail="Resident not found")
        return res

    @r.get("/me")
    async def me(partner=Depends(get_partner)):
        asg = await db[C["assignments"]].find({"partner_id": partner["id"], "status": "active"},
                                              {"_id": 0, "history": 0}).to_list(500)
        return {"partner": partner, "permissions": await effective_permissions(db, partner), "assignments": asg}

    @r.get("/residents")
    async def residents(partner=Depends(get_partner)):
        await require_perm(db, partner, "view_resident_profile")
        scope = await resident_scope(db, partner)
        flt = {"status": "active"} if scope is None else {"id": {"$in": scope}}
        rows = await db.re_residents.find(flt, PROFILE).sort("first_name", 1).to_list(5000)
        asg = {a["resident_id"]: a async for a in db[C["assignments"]].find(
            {"partner_id": partner["id"], "status": "active"}, {"_id": 0, "resident_id": 1, "assigned_at": 1, "notes": 1})}
        return {"residents": [{**x, "assignment": asg.get(x["id"])} for x in rows]}

    @r.get("/residents/{rid}")
    async def resident(rid: str, partner=Depends(get_partner)):
        res = await _resident(partner, rid, "view_resident_profile")
        asg = await db[C["assignments"]].find_one({"partner_id": partner["id"], "resident_id": rid, "status": "active"},
                                                  {"_id": 0, "history": 0})
        return {**res, "assignment": asg}

    @r.get("/residents/{rid}/pillar")
    async def pillar(rid: str, partner=Depends(get_partner)):
        res = await _resident(partner, rid, "view_resident_pillar")
        state = await db.re_participant_state.find_one({"resident_id": rid}, {"_id": 0}) or await recompute_state(db, res)
        phases = await db.re_phase_history.find({"resident_id": rid}, {"_id": 0, "from_phase": 1, "to_phase": 1,
                                                                       "changed_at": 1, "reason": 1}) \
            .sort("changed_at", 1).to_list(200)
        return {"current_phase": res["current_phase"], "state": state, "phase_history": phases}

    @r.get("/residents/{rid}/phi")
    async def phi(rid: str, partner=Depends(get_partner)):
        await _resident(partner, rid, "view_resident_phi")
        intake = await db.re_intake.find_one({"resident_id": rid}, {"_id": 0}, sort=[("created_at", -1)])
        answers = {k: (decrypt(v) if isinstance(v, str) and v.startswith("phi:") else v)
                   for k, v in ((intake or {}).get("answers") or {}).items()}
        return {"intake_status": (intake or {}).get("status"), "submitted_at": (intake or {}).get("submitted_at"),
                "answers": answers}

    @r.get("/residents/{rid}/finance")
    async def finance(rid: str, partner=Depends(get_partner)):
        await _resident(partner, rid, "view_resident_finance")
        txns = await db.fin_transactions.find({"resident_id": rid}, {"_id": 0}).sort("created_at", -1).to_list(50)
        return {"balances": await display_balances(rid, db), "recent": txns}

    @r.get("/agency-distributions")
    async def agency(partner=Depends(get_partner)):
        await require_perm(db, partner, "view_agency_distributions")
        org = (partner.get("organization") or "").strip()
        if not org:
            return {"organization": None, "records": []}
        rows = await db.fin_agency_distributions.find(
            {"agency_name": {"$regex": f"^{re.escape(org)}$", "$options": "i"}},
            {"_id": 0, "document_path": 0, "history": 0, "resident_id": 0}).sort("distribution_date", -1).to_list(2000)
        return {"organization": org, "records": rows}

    @r.get("/referrals")
    async def my_referrals(partner=Depends(get_partner)):
        await require_perm(db, partner, "submit_referrals")
        rows = await db[C["referrals"]].find({"submitted_by": partner["id"]}, {"_id": 0, "history": 0}) \
            .sort("referral_date", -1).to_list(2000)
        return {"records": rows}

    @r.post("/referrals", status_code=201)
    async def submit_referral(body: ReferralBase, partner=Depends(get_partner)):
        await require_perm(db, partner, "submit_referrals")
        who = system_actor(partner)
        doc = {"id": new_id(), "submitted_by": partner["id"], **clean(body), "status": "submitted",
               "void_reason": None, "document_url": None,
               "history": [{**history_entry(None, None, "submitted", "Submitted from partner portal"), "actor": who}],
               "created_by": who, "engine_recommendation": ENGINE, "created_at": now()}
        await db[C["referrals"]].insert_one(dict(doc))
        return {k: v for k, v in doc.items() if k != "history"}

    @r.get("/sponsorships")
    async def my_sponsorships(partner=Depends(get_partner)):
        await require_perm(db, partner, "manage_sponsorships")
        rows = await db[C["sponsorships"]].find({"partner_id": partner["id"]},
                                                {"_id": 0, "document_path": 0, "history": 0}).sort("start_date", -1).to_list(2000)
        return {"records": rows}

    @r.get("/stats")
    async def stats(partner=Depends(get_partner)):
        await require_perm(db, partner, "view_program_stats")
        return await program_stats(db)

    return r
