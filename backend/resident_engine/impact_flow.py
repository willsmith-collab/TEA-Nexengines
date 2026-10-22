"""10-Step Impact Flow: where every person sits in TEA's lifecycle (referral → independence), worked out from their own records, plus cost to serve and what residents earn and save."""
from datetime import datetime, timezone
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from .access import resident_scope
from .common import actor, is_super_admin, now

STEPS = [
    ("01", "Referral In", "Someone referred a name to us — waiting for the PMCs to sit down with them."),
    ("02", "Triage Review", "All 3 PMCs (Will, Andrew, Heather) speak with the person and fill in the triage assessment."),
    ("03", "Intake & Placement", "Triaged — bring them in and place them in one of the houses (room and bed)."),
    ("04", "Documents & Portal", "Placed — signing assigned documents, opening their portal and getting acclimated."),
    ("05", "Vocation Readiness", "Settled in — assessing and building their readiness for work."),
    ("06", "On the Job", "Working a real job (first paycheck logged + PMC sign-off; day labor doesn't count)."),
    ("07", "Phase II · Stabilized", "Passed their 30-day stabilization and moved into Phase II."),
    ("08", "Phase III · Structure", "In Phase III — growing into the structure of the environment."),
    ("09", "Career Focus", "Cleared the major hurdles — now focused on the career they're in."),
    ("10", "Own Place & Leadership", "Moving into their own place and into leadership — plus our graduates."),
]
NEEDS = {"03": "Assign a room and bed", "04": "Sign documents / open portal (welcome tour)", "05": "First paycheck + PMC job sign-off",
         "06": "Pass 30-day stabilization (Phase II)", "07": "Move to Phase III", "08": "Staff marks career ready", "09": "Staff marks own place / leadership", "10": ""}
MARKS = {"job_signoff": "PMC job sign-off", "career_ready": "Career ready", "moving_out": "Own place / leadership"}
SETTING = "impact_flow"


class MarkIn(BaseModel):
    note: Optional[str] = Field(default="", max_length=1000)


class CostIn(BaseModel):
    daily_cost: float = Field(ge=0, le=10000)


def _day(v) -> Optional[datetime]:
    try:
        d = datetime.fromisoformat(str(v)[:19].replace("Z", "")) if v else None
        return d.replace(tzinfo=timezone.utc) if d and not d.tzinfo else d
    except ValueError:
        return None


def place(r: dict, s: dict) -> str:
    """The step a resident sits on = the first gate their records haven't cleared yet (phase moves them forward)."""
    rid = r["id"]
    if r.get("status") == "archived" or r.get("moving_out"):
        return "10"
    ph = r.get("current_phase")
    if ph == "III":
        return "09" if r.get("career_ready") else "08"
    if ph == "II":
        return "07"
    gates = [("03", rid in s["room"] or (r.get("housing") or {}).get("room_id")), ("04", rid not in s["docs_pending"] and r.get("welcome_seen_at")),
             ("05", rid in s["paid"] and r.get("job_signoff"))]
    return next((k for k, ok in gates if not ok), "06")


def _next(step: str, r: dict, s: dict) -> str:
    if step == "05":
        return " · ".join(([] if r["id"] in s["paid"] else ["Log first paycheck"]) + ([] if r.get("job_signoff") else ["PMC job sign-off"]))
    if step != "04":
        return NEEDS[step]
    miss = (["Sign pending documents"] if r["id"] in s["docs_pending"] else []) + ([] if r.get("welcome_seen_at") else ["Watch the welcome tour"])
    return " · ".join(miss)


async def _sets(db, ids: list) -> dict:
    q = {"resident_id": {"$in": ids}}
    return {"room": set(await db.re_room_assignments.distinct("resident_id", {**q, "status": "active"})),
            "docs_pending": set(await db.doc_requests.distinct("person_id", {"person_id": {"$in": ids}, "status": "pending"})),
            "paid": set(await db.fin_paychecks.distinct("resident_id", {**q, "status": {"$ne": "voided"}, "source": {"$ne": "outside_income"}}))}


async def _money(db, ids: list) -> tuple[dict, dict]:
    earned = {d["_id"]: d["t"] for d in await db.fin_paychecks.aggregate([{"$match": {"resident_id": {"$in": ids}, "status": {"$ne": "voided"}}},
                                                                          {"$group": {"_id": "$resident_id", "t": {"$sum": "$gross_amount"}}}]).to_list(None)}
    saved = {d["_id"]: d["t"] for d in await db.fin_transactions.aggregate([
        {"$match": {"resident_id": {"$in": ids}, "bucket": "savings", "voided": {"$ne": True}}},
        {"$group": {"_id": "$resident_id", "t": {"$sum": {"$cond": [{"$eq": ["$direction", "credit"]}, "$amount", {"$multiply": ["$amount", -1]}]}}}}]).to_list(None)}
    return earned, saved


def build(db, get_user) -> APIRouter:
    r = APIRouter(prefix="/re/impact-flow", tags=["impact-flow"])

    @r.get("")
    async def flow(user=Depends(get_user)):
        cfg = await db.app_settings.find_one({"key": SETTING}, {"_id": 0}) or {}
        daily = cfg.get("daily_cost")
        res = await db.re_residents.find({"$or": [{"status": "active"}, {"status": "archived", "archive_reason": "program_graduation"}], **resident_scope(user)},
                                         {"_id": 0, "id": 1, "first_name": 1, "last_name": 1, "preferred_name": 1, "status": 1, "current_phase": 1, "housing": 1,
                                          "welcome_seen_at": 1, "intake_date": 1, "job_signoff": 1, "career_ready": 1, "moving_out": 1, "created_at": 1, "archived_at": 1}).to_list(None)
        ids = [x["id"] for x in res]
        sets, (earned, saved) = await _sets(db, ids), await _money(db, ids)
        today = datetime.now(timezone.utc)
        people = {k: [] for k, *_ in STEPS}
        for x in res:
            start = _day(x.get("intake_date")) or _day(x.get("created_at")) or today
            days = max(((_day(x.get("archived_at")) if x["status"] == "archived" else None) or today) - start, today - today).days + 1
            step = place(x, sets)
            people[step].append({"id": x["id"], "name": f"{x.get('preferred_name') or x.get('first_name') or ''} {x.get('last_name') or ''}".strip(), "kind": "resident",
                                 "days": days, "cost": round(days * daily, 2) if daily is not None else None, "earned": round(earned.get(x["id"], 0), 2),
                                 "saved": round(saved.get(x["id"], 0), 2), "next": _next(step, x, sets),
                                 "marks": {k: x.get(k) for k in MARKS if x.get(k)}})
        from .triage import PMC_EMAILS, done_by  # noqa: PLC0415
        refs = await db.par_referrals.find({"status": {"$in": ["submitted", "reviewing", "accepted"]}, "resident_id": None}, {"_id": 0}).to_list(None)
        tri = await done_by(db, [x["id"] for x in refs])
        for ref in refs:
            got = tri.get(ref["id"], [])
            n = len({a["pmc"]["email"] for a in got})
            step = "03" if n >= len(PMC_EMAILS) or ref["status"] == "accepted" else "02" if n or ref["status"] == "reviewing" else "01"
            people[step].append({"id": ref["id"], "name": f"{ref.get('first_name') or ''} {ref.get('last_name') or ''}".strip() or "Referral", "kind": "referral",
                                 "days": None, "cost": None, "earned": 0, "saved": 0, "triage": [a["pmc"]["name"] for a in got],
                                 "next": "Admit as a resident and place them" if step == "03" else f"Triage: {n} of {len(PMC_EMAILS)} PMCs done"})
        steps = []
        for k, title, about in STEPS:
            ps = sorted(people[k], key=lambda p: -(p["days"] or 0))
            steps.append({"id": k, "title": title, "about": about, "count": len(ps), "people": ps,
                          "cost": round(sum(p["cost"] or 0 for p in ps), 2) if daily is not None else None,
                          "earned": round(sum(p["earned"] for p in ps), 2), "saved": round(sum(p["saved"] for p in ps), 2)})
        everyone = [p for s in steps for p in s["people"] if p["kind"] == "resident"]
        grads = people["10"]
        exited = await db.re_residents.count_documents({"status": "archived", "archive_reason": {"$ne": "program_graduation"}, "first_name": {"$not": {"$regex": "^TEST_"}}})
        total_cost = sum(p["cost"] or 0 for p in everyone) if daily is not None else None
        from .triage import is_pmc as _pmc  # noqa: PLC0415
        return {"steps": steps, "daily_cost": daily, "me_pmc": _pmc(user), "cost_updated_by": cfg.get("updated_by"),
                "summary": {"in_program": sum(1 for p in everyone if p not in grads), "graduates": len(grads), "exited_early": exited,
                            "referrals": sum(1 for k in ("01", "02", "03") for p in people[k] if p["kind"] == "referral"), "earned": round(sum(p["earned"] for p in everyone), 2),
                            "saved": round(sum(p["saved"] for p in everyone), 2),
                            "avg_cost": round(total_cost / len(everyone), 2) if total_cost is not None and everyone else None,
                            "cost_per_graduate": round(sum(p["cost"] or 0 for p in grads) / len(grads), 2) if daily is not None and grads else None}}

    @r.post("/residents/{rid}/mark/{mark}")
    async def set_mark(rid: str, mark: str, body: MarkIn, user=Depends(get_user)):
        from .triage import is_pmc  # noqa: PLC0415
        if mark not in MARKS:
            raise HTTPException(status_code=404, detail="Unknown step mark")
        if mark == "job_signoff":
            if not is_pmc(user):
                raise HTTPException(status_code=403, detail="Only a PMC (Will, Andrew or Heather) can sign off a job")
            if not await db.fin_paychecks.find_one({"resident_id": rid, "status": {"$ne": "voided"}, "source": {"$ne": "outside_income"}}, {"_id": 1}):
                raise HTTPException(status_code=422, detail="Log their first paycheck before the job sign-off")
        val = {"by": actor(user), "at": now(), "note": (body.note or "").strip()}
        res = await db.re_residents.update_one({"id": rid, "status": "active"}, {"$set": {mark: val}})
        if not res.matched_count:
            raise HTTPException(status_code=404, detail="Active resident not found")
        return {"ok": True, mark: val}

    @r.delete("/residents/{rid}/mark/{mark}")
    async def clear_mark(rid: str, mark: str, user=Depends(get_user)):
        from .triage import is_pmc  # noqa: PLC0415
        if mark not in MARKS:
            raise HTTPException(status_code=404, detail="Unknown step mark")
        if mark == "job_signoff" and not is_pmc(user):
            raise HTTPException(status_code=403, detail="Only a PMC can undo a job sign-off")
        res = await db.re_residents.update_one({"id": rid}, {"$unset": {mark: 1}, "$push": {"step_mark_history": {"mark": mark, "action": "removed", "by": actor(user), "at": now()}}})
        if not res.matched_count:
            raise HTTPException(status_code=404, detail="Resident not found")
        return {"ok": True}

    @r.put("/daily-cost")
    async def set_cost(body: CostIn, user=Depends(get_user)):
        if not is_super_admin(user):
            raise HTTPException(status_code=403, detail="Only a super admin can change the cost to serve")
        await db.app_settings.update_one({"key": SETTING}, {"$set": {"daily_cost": body.daily_cost, "updated_at": now(), "updated_by": actor(user)}}, upsert=True)
        return {"daily_cost": body.daily_cost}

    return r
