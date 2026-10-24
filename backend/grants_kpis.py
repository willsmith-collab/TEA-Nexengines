"""Tier 1 · Grants — funder outcomes at a glance (housed, employed, pillars verified, subsidized service value, conduct).
Read-only: service value is a KPI, never cash; nothing here writes the ledger."""
from datetime import date, datetime, timedelta, timezone
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException

from finance_engine.common import require_super
from finance_engine.flow import ET, trailing_range
from finance_engine.service_value import PROGRAM, RESIDENT, VALUE

VERIFIED = {"status": {"$in": ["staff_assessed", "verified"]}, "archived": {"$ne": True}}


def _utc(d: str, end: bool = False) -> str:
    t = datetime.fromisoformat(f"{d}T{'23:59:59.999999' if end else '00:00:00'}").replace(tzinfo=ET)
    return t.astimezone(timezone.utc).isoformat()


def _name(r: dict) -> str:
    return f"{r.get('preferred_name') or r.get('first_name', '')} {r.get('last_name', '')}".strip()


async def housed_ids(db, ids: list) -> list:
    """Residents (of `ids`) with exactly one active room assignment — the Grants 'housed' rule."""
    rooms = {}
    async for a in db.re_room_assignments.find({"status": "active", "resident_id": {"$in": ids}}, {"_id": 0, "resident_id": 1}):
        rooms[a["resident_id"]] = rooms.get(a["resident_id"], 0) + 1
    return [r for r, n in rooms.items() if n == 1]


async def _verified(db, f: str, t: str) -> list:
    lo, hi = _utc(f), _utc(t, True)
    out = []
    async for a in db.re_pillar_assignments.find(VERIFIED, {"_id": 0, "resident_id": 1, "pillar_id": 1, "verified_at": 1, "staff_response_at": 1}):
        at = a.get("verified_at") or a.get("staff_response_at")
        if at and lo <= at <= hi:
            out.append({**a, "at": at})
    return out


async def _conduct(db, rids: list, upto: Optional[str]) -> tuple:
    """(avg score on 100-pt scale across rids, NCN entries per resident) using live (non-voided) conduct entries up to `upto`."""
    pts = {r: 0 for r in rids}
    q = {"resident_id": {"$in": rids}, "archived": {"$ne": True}, "voided": {"$ne": True}}
    if upto:
        q["incident_at"] = {"$lte": upto}
    async for x in db.re_conduct_ledger.find(q, {"_id": 0, "resident_id": 1, "points": 1}):
        pts[x["resident_id"]] += x.get("points") or 0
    return (round(sum(100 - v for v in pts.values()) / len(pts), 1) if pts else 0.0), pts


async def outcomes(db, f: str, t: str) -> dict:
    active = {r["id"]: r async for r in db.re_residents.find({"status": "active"}, {"_id": 0, "id": 1, "first_name": 1, "last_name": 1, "preferred_name": 1, "vocation": 1})}
    rooms = {}
    async for a in db.re_room_assignments.find({"status": "active", "resident_id": {"$in": list(active)}}, {"_id": 0, "resident_id": 1, "room_label": 1}):
        rooms.setdefault(a["resident_id"], []).append(a.get("room_label") or "Room")
    housed = [rid for rid, v in rooms.items() if len(v) == 1]
    beds = 0
    async for p in db.re_properties.find({"archived": {"$ne": True}}, {"_id": 0, "rooms": 1}):
        beds += sum(len(r.get("beds") or []) for r in p.get("rooms") or [])
    employed = [rid for rid, r in active.items() if ((r.get("vocation") or {}).get("employer") or "").strip()]
    ver = await _verified(db, f, t)
    today = datetime.now(ET).date()
    wk = (today - timedelta(days=today.weekday())).isoformat()
    this_week = sum(1 for a in ver if a["at"] >= _utc(wk))
    span = (date.fromisoformat(t) - date.fromisoformat(f)).days + 1
    prior_end = _utc((date.fromisoformat(f) - timedelta(days=1)).isoformat(), True)
    now_avg, now_pts = await _conduct(db, housed, _utc(t, True))
    then_avg, _ = await _conduct(db, housed, prior_end)
    ncn = await db.re_conduct_ledger.count_documents({"archived": {"$ne": True}, "voided": {"$ne": True}, "incident_at": {"$gte": _utc(f), "$lte": _utc(t, True)}})
    n = len(ver)
    pct = round(len([r for r in employed if r in set(housed)]) / len(housed) * 100) if housed else 0
    return {
        "date_from": f, "date_to": t, "days": span,
        "tiles": {
            "housed": {"label": "RESIDENTS HOUSED", "value": len(housed), "format": "int", "sub": f"of {beds} beds", "window": "current"},
            "employed": {"label": "RESIDENTS EMPLOYED", "value": len(employed), "format": "int", "sub": f"{pct}% of housed", "window": "current"},
            "pillars": {"label": "PILLARS VERIFIED", "value": n, "format": "int", "sub": f"this week: {this_week}", "window": "range"},
            "subsidized": {"label": "SUBSIDIZED $ DELIVERED", "value": round(n * VALUE, 2), "format": "currency", "window": "range",
                           "sub": f"${n * PROGRAM:,.2f} program / ${n * RESIDENT:,.2f} resident", "note": "Service value only · not cash · never in any ledger bucket"},
            "conduct": {"label": "CONDUCT TREND", "value": now_avg, "format": "score", "delta": round(now_avg - then_avg, 1), "sub": f"NCNs: {ncn}", "window": "range"},
        },
        "_detail": {"active": active, "rooms": rooms, "housed": housed, "employed": employed, "verified": ver, "conduct_points": now_pts},
    }


def detail(o: dict, key: str) -> list:
    d, act = o["_detail"], o["_detail"]["active"]
    nm = lambda rid: _name(act.get(rid, {})) or "Resident"  # noqa: E731
    if key == "housed":
        return sorted([{"name": nm(r), "value": d["rooms"][r][0]} for r in d["housed"]], key=lambda x: x["name"])
    if key == "employed":
        return sorted([{"name": nm(r), "value": act[r]["vocation"]["employer"]} for r in d["employed"]], key=lambda x: x["name"])
    if key in ("pillars", "subsidized"):
        per = {}
        for a in d["verified"]:
            per[a["resident_id"]] = per.get(a["resident_id"], 0) + 1
        fmt = (lambda c: f"{c} verified") if key == "pillars" else (lambda c: f"${c * VALUE:,.2f} service value")
        return sorted([{"name": nm(r), "value": fmt(c)} for r, c in per.items()], key=lambda x: x["name"])
    if key == "conduct":
        return sorted([{"name": nm(r), "value": f"{100 - p} / 100"} for r, p in d["conduct_points"].items()], key=lambda x: x["value"])
    raise HTTPException(status_code=404, detail="Unknown tile")


def build(db, get_user) -> APIRouter:
    r = APIRouter(prefix="/grants", tags=["grants"])

    def rng(date_from: Optional[str], date_to: Optional[str]) -> tuple:
        if not (date_from and date_to):
            return trailing_range()
        try:
            if date.fromisoformat(date_to) < date.fromisoformat(date_from):
                raise HTTPException(status_code=422, detail="End date must be on or after the start date")
        except ValueError:
            raise HTTPException(status_code=422, detail="Dates must be YYYY-MM-DD") from None
        return date_from, date_to

    @r.get("/outcomes")
    async def get_outcomes(date_from: Optional[str] = None, date_to: Optional[str] = None, user=Depends(get_user)):
        require_super(user, "see grant outcomes")
        o = await outcomes(db, *rng(date_from, date_to))
        o.pop("_detail")
        return o

    @r.get("/outcomes/{key}")
    async def get_detail(key: str, date_from: Optional[str] = None, date_to: Optional[str] = None, user=Depends(get_user)):
        require_super(user, "see grant outcomes")
        o = await outcomes(db, *rng(date_from, date_to))
        return {"key": key, "tile": o["tiles"].get(key), "date_from": o["date_from"], "date_to": o["date_to"], "rows": detail(o, key)}

    return r
