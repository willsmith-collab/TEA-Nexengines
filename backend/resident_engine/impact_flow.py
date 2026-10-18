"""10-Step Impact Flow: where every person sits in TEA's lifecycle (referral → independence), worked out from their own records, plus cost to serve and what residents earn and save."""
from datetime import datetime, timezone
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from .common import actor, is_super_admin, now

STEPS = [
    ("01", "Referral In", "Someone asked for help — a partner, court or church referral is waiting."),
    ("02", "Triage Review", "Staff are checking fit, safety and whether a bed is open."),
    ("03", "Intake & Placement", "Admitted — waiting on a room and bed assignment."),
    ("04", "Documents & Welcome", "Placed — still needs to sign their paperwork and finish the welcome tour."),
    ("05", "Stay Funded", "Paperwork done — the stay isn't set up on rent or billing yet."),
    ("06", "Starting Line Set", "Funded — still needs to finish the 30-question Baseline."),
    ("07", "Stabilize", "Phase I (Triage): ID, health, benefits, check-ins and conduct."),
    ("08", "Sanctuary Growth", "Phase II (Sanctuary): pillar tasks, homework lessons and classes."),
    ("09", "Career Launch", "Phase III (Career): working, saving and getting ready to move out."),
    ("10", "Independence & Give Back", "Graduated — alumni who can mentor, give and refer others."),
]
NEEDS = {"03": "Assign a room and bed", "04": "Sign documents / finish welcome tour", "05": "Set up rent or billing", "06": "Finish the Baseline",
         "07": "Move to Phase II", "08": "Move to Phase III", "09": "Graduate", "10": "Check in at 30 · 90 · 365 days"}
SETTING = "impact_flow"


class CostIn(BaseModel):
    daily_cost: float = Field(ge=0, le=10000)


def _day(v) -> Optional[datetime]:
    try:
        d = datetime.fromisoformat(str(v)[:19].replace("Z", "")) if v else None
        return d.replace(tzinfo=timezone.utc) if d and not d.tzinfo else d
    except ValueError:
        return None


def place(r: dict, s: dict) -> str:
    """The step a resident sits on = the first gate their records haven't cleared yet."""
    rid = r["id"]
    if r.get("status") == "archived":
        return "10"
    if r.get("current_phase") in ("II", "III"):
        return "09" if r["current_phase"] == "III" else "08"
    gates = [("03", rid in s["room"] or (r.get("housing") or {}).get("room_id")), ("04", rid not in s["docs_pending"] and r.get("welcome_seen_at")),
             ("05", rid in s["funded"]), ("06", rid in s["baseline"]), ("07", r.get("current_phase") in ("II", "III")), ("08", r.get("current_phase") == "III")]
    return next((k for k, ok in gates if not ok), "09")


def _next(step: str, r: dict, s: dict) -> str:
    if step != "04":
        return NEEDS[step]
    miss = (["Sign pending documents"] if r["id"] in s["docs_pending"] else []) + ([] if r.get("welcome_seen_at") else ["Watch the welcome tour"])
    return " · ".join(miss)


async def _sets(db, ids: list) -> dict:
    q = {"resident_id": {"$in": ids}}
    return {"room": set(await db.re_room_assignments.distinct("resident_id", {**q, "status": "active"})),
            "docs_pending": set(await db.doc_requests.distinct("person_id", {"person_id": {"$in": ids}, "status": "pending"})),
            "funded": set(await db.fin_rent_roll.distinct("resident_id", q)) | set(await db.fin_invoice_lines.distinct("resident_id", q)),
            "baseline": set(await db.c2c_baseline_records.distinct("resident_id", {**q, "superseded_at": None}))}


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
    async def flow(user=Depends(get_user)):  # noqa: ARG001
        cfg = await db.app_settings.find_one({"key": SETTING}, {"_id": 0}) or {}
        daily = cfg.get("daily_cost")
        res = await db.re_residents.find({"$or": [{"status": "active"}, {"status": "archived", "archive_reason": "program_graduation"}]},
                                         {"_id": 0, "id": 1, "first_name": 1, "last_name": 1, "preferred_name": 1, "status": 1, "current_phase": 1, "housing": 1,
                                          "welcome_seen_at": 1, "intake_date": 1, "created_at": 1, "archived_at": 1}).to_list(None)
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
                                 "saved": round(saved.get(x["id"], 0), 2), "next": _next(step, x, sets)})
        for ref in await db.par_referrals.find({"status": {"$in": ["submitted", "reviewing"]}}).to_list(None):
            name = f"{ref.get('first_name') or ''} {ref.get('last_name') or ''}".strip() or ref.get("name") or ref.get("resident_name") or "Referral"
            people["01" if ref["status"] == "submitted" else "02"].append({"id": ref.get("id") or str(ref["_id"]), "name": name, "kind": "referral", "days": None, "cost": None, "earned": 0, "saved": 0,
                                                                          "next": "Start triage review" if ref["status"] == "submitted" else "Accept or decline"})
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
        return {"steps": steps, "daily_cost": daily, "cost_updated_by": cfg.get("updated_by"),
                "summary": {"in_program": sum(1 for p in everyone if p not in grads), "graduates": len(grads), "exited_early": exited,
                            "referrals": len(people["01"]) + len(people["02"]), "earned": round(sum(p["earned"] for p in everyone), 2),
                            "saved": round(sum(p["saved"] for p in everyone), 2),
                            "avg_cost": round(total_cost / len(everyone), 2) if total_cost is not None and everyone else None,
                            "cost_per_graduate": round(sum(p["cost"] or 0 for p in grads) / len(grads), 2) if daily is not None and grads else None}}

    @r.put("/daily-cost")
    async def set_cost(body: CostIn, user=Depends(get_user)):
        if not is_super_admin(user):
            raise HTTPException(status_code=403, detail="Only a super admin can change the cost to serve")
        await db.app_settings.update_one({"key": SETTING}, {"$set": {"daily_cost": body.daily_cost, "updated_at": now(), "updated_by": actor(user)}}, upsert=True)
        return {"daily_cost": body.daily_cost}

    return r
