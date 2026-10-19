"""Vocation Track: 25 career tracks a resident picks in the portal; 4 phases tracked on re_residents.vocation."""
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel

from .access import history_entry, resident_for
from .common import C, actor, now
from .portal import resident_for_token, staff_stamp

TRACKS = [
    ("Construction & Building Trades", [
        ("hvac_r", "HVAC-R Technician (Heating, Ventilation, Air Conditioning & Refrigeration)"),
        ("electrician", "Journeyman Electrician (Residential & Commercial)"),
        ("plumber", "Plumber & Pipefitter"),
        ("carpentry", "Carpentry & Framing Specialist"),
        ("masonry", "Masonry & Concrete Finishing"),
        ("roofing", "Roofing & Waterproofing Contractor"),
        ("drywall", "Drywall, Finishing & Painting Specialist"),
        ("heavy_equipment", "Heavy Equipment Operator (Excavators, Bulldozers, Cranes)")]),
    ("Industrial, Manufacturing & Automotive", [
        ("welder", "Welder & Metal Fabricator (SMAW, GMAW, GTAW / Structural & Pipe)"),
        ("auto_tech", "Automotive Service Technician & Mechanic"),
        ("diesel", "Diesel Engine & Heavy Truck Mechanic"),
        ("collision", "Collision Repair & Auto Body Refinisher"),
        ("cnc", "CNC Machinist & Precision Toolmaker")]),
    ("Culinary, Hospitality & Facility Operations", [
        ("culinary", "Culinary Arts & Line/Production Cook"),
        ("building_maintenance", "Commercial Building Maintenance & Operations Manager"),
        ("landscaping", "Commercial Landscaping & Grounds Management")]),
    ("Technical Services & Technology Infrastructure", [
        ("low_voltage", "Low-Voltage & Telecommunications Technician (Fiber Optics, Networking, Security Systems)"),
        ("solar", "Solar Photovoltaic (PV) & Renewable Energy Installer"),
        ("appliance", "Appliance Repair & Field Service Technician")]),
    ("Transportation, Logistics & Supply Chain", [
        ("cdl", "Commercial Truck Driver (Class A CDL)"),
        ("warehouse", "Logistics, Warehouse & Forklift Operations Specialist")]),
    ("Healthcare & Human Services", [
        ("cna", "Certified Nursing Assistant (CNA) / Patient Care Technician"),
        ("phlebotomy", "Phlebotomy & Clinical Lab Assistant"),
        ("peer_support", "Peer Support Specialist & Addiction Recovery Coach")]),
    ("Beauty & Personal Services", [
        ("barber", "Barbering & Cosmetology Specialist")]),
]
BY_ID = {tid: (name, cat) for cat, rows in TRACKS for tid, name in rows}
PHASES = [
    (1, "Stabilization & Foundation", "Days 1–60 · NCCER Core / OSHA-10 / Basic Tools"),
    (2, "Entry-Level Placement & Apprenticeship", "$15–$20/hr"),
    (3, "Skill Mastery & Certification Expansion", "$20–$25/hr"),
    (4, "Professional Mastery & $50,000+ Target", "Journeyman / Lead / $25+/hr"),
]


class PickIn(BaseModel):
    track_id: str


class PhaseIn(BaseModel):
    done: bool


def catalog() -> list:
    return [{"category": cat, "tracks": [{"id": tid, "name": name} for tid, name in rows]} for cat, rows in TRACKS]


def view(res: dict) -> dict:
    v = res.get("vocation") or {}
    tid = v.get("track_id")
    done = {p["phase"]: p for p in v.get("track_phases") or []}
    phases = [{"phase": n, "title": t, "detail": d, "done": bool(done.get(n, {}).get("done")),
               "done_at": done.get(n, {}).get("done_at"), "done_by": done.get(n, {}).get("done_by")} for n, t, d in PHASES]
    return {"selected": {"id": tid, "name": BY_ID[tid][0], "category": BY_ID[tid][1], "selected_at": v.get("track_selected_at")} if tid in BY_ID else None,
            "phases": phases, "completed": sum(p["done"] for p in phases), "catalog": catalog()}


def build(db, get_user) -> APIRouter:
    r = APIRouter(prefix="/re", tags=["vocation-track"])
    R = db[C["residents"]]

    async def pick(res: dict, track_id: str, who: dict, extra: dict) -> dict:
        if track_id not in BY_ID:
            raise HTTPException(status_code=422, detail="Unknown vocation track")
        v = res.get("vocation") or {}
        if v.get("track_id") == track_id:
            return view(res)
        name = BY_ID[track_id][0]
        await R.update_one({"id": res["id"]}, {
            "$set": {"vocation.track_id": track_id, "vocation.trade_track": name, "vocation.track_selected_at": now(), "vocation.track_phases": []},
            "$push": {"vocation.edits": {"at": now(), "actor": who, "changes": {"trade_track": {"from": v.get("trade_track"), "to": name}}, **extra},
                      "history": {**history_entry(None, "vocation_track", v.get("trade_track"), name), "actor": who, **extra}}})
        return view(await R.find_one({"id": res["id"]}, {"_id": 0}))

    @r.get("/portal/resident/vocation-track")
    async def portal_get(token: Optional[str] = None):
        if not token:
            raise HTTPException(status_code=401, detail="Missing portal token")
        return view(await resident_for_token(db, token))

    @r.post("/portal/resident/vocation-track")
    async def portal_pick(body: PickIn, token: Optional[str] = None):
        if not token:
            raise HTTPException(status_code=401, detail="Missing portal token")
        res = await resident_for_token(db, token)
        who = {"id": res["id"], "name": f"{res.get('first_name', '')} {res.get('last_name', '')}".strip(), "email": None, "kind": "resident"}
        return await pick(res, body.track_id, who, staff_stamp())

    @r.get("/residents/{rid}/vocation-track")
    async def staff_get(rid: str, user=Depends(get_user)):
        return view(await resident_for(db, user, rid))

    @r.post("/residents/{rid}/vocation-track")
    async def staff_pick(rid: str, body: PickIn, user=Depends(get_user)):
        return await pick(await resident_for(db, user, rid), body.track_id, actor(user), {})

    @r.patch("/residents/{rid}/vocation-track/phases/{n}")
    async def staff_phase(rid: str, n: int, body: PhaseIn, user=Depends(get_user)):
        res = await resident_for(db, user, rid)
        if not (res.get("vocation") or {}).get("track_id"):
            raise HTTPException(status_code=409, detail="Pick a vocation track first")
        if n not in {p[0] for p in PHASES}:
            raise HTTPException(status_code=404, detail="Unknown phase")
        rows = [p for p in (res["vocation"].get("track_phases") or []) if p["phase"] != n]
        rows.append({"phase": n, "done": body.done, "done_at": now() if body.done else None, "done_by": actor(user) if body.done else None})
        await R.update_one({"id": rid}, {"$set": {"vocation.track_phases": sorted(rows, key=lambda p: p["phase"])},
                                         "$push": {"history": history_entry(user, "vocation_track_phase", None, f"phase {n} {'done' if body.done else 'reopened'}")}})
        return view(await R.find_one({"id": rid}, {"_id": 0}))

    return r
