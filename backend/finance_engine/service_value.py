"""Subsidized Service Delivery: each verified pillar = $75 of case management value ($37.50 program investment, $37.50
resident matched responsibility). KPI only — never touches bank balances or the ledger."""
from collections import defaultdict
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException

from .flow import period

VALUE, PROGRAM, RESIDENT = 75.0, 37.5, 37.5
Q = {"status": "verified", "archived": {"$ne": True}}


def _sum(n: int) -> dict:
    return {"pillars": n, "total": round(n * VALUE, 2), "program": round(n * PROGRAM, 2), "resident": round(n * RESIDENT, 2)}


def build(db, get_user) -> APIRouter:
    r = APIRouter(tags=["finance-engine"])

    def staff(user):
        if user.get("role") in ("partner_user", "resident"):
            raise HTTPException(status_code=403, detail="Staff only")

    @r.get("/fin/service-value")
    async def org(month: Optional[str] = None, week: Optional[str] = None, user=Depends(get_user)):
        staff(user)
        f, t = period(month, week)[:2]
        res = {x["id"]: f"{x.get('first_name', '')} {x.get('last_name', '')}".strip() async for x in db.re_residents.find({}, {"_id": 0, "id": 1, "first_name": 1, "last_name": 1})}
        by_r, by_p = defaultdict(int), defaultdict(int)
        async for a in db.re_pillar_assignments.find({**Q, "verified_at": {"$gte": f, "$lte": f"{t}T23:59:59.999999+00:00"}}, {"_id": 0, "resident_id": 1, "pillar_id": 1}):
            by_r[a["resident_id"]] += 1
            by_p[a.get("pillar_id") or "other"] += 1
        return {"date_from": f, "date_to": t, "rates": {"value": VALUE, "program": PROGRAM, "resident": RESIDENT}, **_sum(sum(by_r.values())),
                "by_resident": sorted([{"resident_id": k, "name": res.get(k, "Resident"), **_sum(n)} for k, n in by_r.items()], key=lambda x: -x["pillars"]),
                "by_pillar": [{"pillar_id": k, **_sum(n)} for k, n in sorted(by_p.items())]}

    @r.get("/re/residents/{rid}/service-value")
    async def resident(rid: str, user=Depends(get_user)):
        if user.get("role") == "partner_user" and user.get("partner_type") != "resident_leader":
            from resident_engine.access import partner_resident  # noqa: PLC0415
            await partner_resident(db, user, rid, "view_resident_pillar")
        elif user.get("role") == "resident":
            raise HTTPException(status_code=403, detail="Staff only")
        rows = await db.re_pillar_assignments.find({**Q, "resident_id": rid}, {"_id": 0, "id": 1, "pillar_id": 1, "week": 1, "verified_at": 1,
                                                                                  "node_snapshot.title": 1}).sort("verified_at", -1).to_list(500)
        weeks = defaultdict(int)
        for a in rows:
            weeks[str(a.get("week") or str(a.get("verified_at"))[:10])] += 1
        return {"rates": {"value": VALUE, "program": PROGRAM, "resident": RESIDENT}, **_sum(len(rows)),
                "weeks": [{"week": k, **_sum(n)} for k, n in sorted(weeks.items(), reverse=True)][:26],
                "recent": [{"id": a["id"], "pillar_id": a.get("pillar_id"), "title": (a.get("node_snapshot") or {}).get("title"), "verified_at": a.get("verified_at"), "value": VALUE} for a in rows[:20]]}

    return r
