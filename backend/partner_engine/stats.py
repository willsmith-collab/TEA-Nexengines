"""Aggregate-only program stats. Never returns individual resident data."""
from fastapi import APIRouter, Depends

from finance_engine.common import require_super
from resident_engine.pillar_seed import PILLAR_IDS

from .common import C, TYPES
from .sponsorships import sponsorship_totals


async def program_stats(db) -> dict:
    phases = {g["_id"] or "unknown": g["n"] async for g in db.re_residents.aggregate([
        {"$match": {"status": "active"}}, {"$group": {"_id": "$current_phase", "n": {"$sum": 1}}}])}
    active_ids = await db.re_residents.distinct("id", {"status": "active"})
    names = {p["id"]: p.get("name", p["id"]) async for p in db.re_pillars.find({}, {"_id": 0, "id": 1, "name": 1})}
    states = await db.re_participant_state.find({"resident_id": {"$in": active_ids}},
                                                {"_id": 0, "pillar_progress": 1}).to_list(20000)
    n = len(active_ids) or 1
    pillars = [{"pillar_id": pid, "name": names.get(pid, pid),
                "completion_pct": round(sum((s.get("pillar_progress") or {}).get(pid, {}).get("pct", 0) for s in states) / n, 1)}
               for pid in PILLAR_IDS]
    don = {"agency": 0.0, "other": 0.0}
    async for x in db.fin_transactions.find({"resident_id": None, "type": "deposit", "direction": "credit",
                                             "voided": {"$ne": True}}, {"_id": 0, "amount": 1, "reference_type": 1}):
        don["agency" if x.get("reference_type") == "agency_distribution" else "other"] += x["amount"]
    sp = await sponsorship_totals(db)
    one_time = await db[C["sponsorships"]].find({"sponsorship_type": "one_time", "status": {"$in": ["active", "completed"]}},
                                                {"_id": 0, "amount": 1}).to_list(20000)
    in_kind = await db[C["sponsorships"]].count_documents({"sponsorship_type": "in_kind", "status": {"$ne": "cancelled"}})
    partners = {t: await db[C["partners"]].count_documents({"type": t, "status": "active"}) for t in TYPES}
    ref = {s: await db[C["referrals"]].count_documents({"status": s})
           for s in ("submitted", "reviewing", "accepted", "declined", "withdrawn")}
    decided = ref["accepted"] + ref["declined"]
    return {
        "residents": {"total": sum(phases.values()), "by_phase": phases},
        "pillars": pillars,
        "donations": {"agency_inbound": round(don["agency"], 2), "other_deposits": round(don["other"], 2),
                      "total": round(don["agency"] + don["other"], 2)},
        "sponsorships": {"active": sp["count"], "monthly_committed": sp["monthly"],
                         "one_time_total": round(sum(x["amount"] or 0 for x in one_time), 2), "in_kind": in_kind},
        "partners": {"by_type": partners, "total": sum(partners.values())},
        "referrals": {**ref, "total": sum(ref.values()),
                      "acceptance_rate": round(ref["accepted"] / decided * 100, 1) if decided else None},
    }


def build(db, get_user) -> APIRouter:
    r = APIRouter(prefix="/par/stats", tags=["partner-engine"])

    @r.get("")
    async def stats(user=Depends(get_user)):
        require_super(user, "view program stats")
        return await program_stats(db)

    return r
