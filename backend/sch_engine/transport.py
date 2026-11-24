"""Transportation (owner, Nov 2026): daily van runs built from the work shifts already on the calendar — no separate schedule.
Morning drop-offs at each job (by shift start) and afternoon pick-ups (by shift end); the van leaves from and returns to one of
the two TEA locations the coordinator picks. Google orders the stops. PMCs keep a coordinator roster (staff, partners or
residents) with shifts; whoever's shift covers a run is on duty. Everyone with a shift rides unless a coordinator takes them off;
a resident can put themselves back on up to 4 hours before their shift — inside that they text the coordinator on duty."""
import hashlib
import os
from urllib.parse import urlencode
from datetime import date, datetime, timedelta, timezone
from typing import Literal, Optional
from zoneinfo import ZoneInfo

import httpx
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from resident_engine.access import has

from .comm import is_pmc
from .sms_notify import text_people

ET = ZoneInfo("America/New_York")
DEPOTS = ["510 17th Ave S, North Myrtle Beach, SC 29582", "211 1st Ave S, North Myrtle Beach, SC 29582"]
RUNS, ROSTER, GEO = "sch_transport_runs", "sch_transport_coordinators", "sch_transport_geocache"
CUTOFF_H = 4
WAVE_MIN = 90
RUN_LABEL = {"am": "Morning drop-offs", "pm": "Afternoon pick-ups"}


def _key() -> str:
    return os.environ.get("GOOGLE_MAPS_API_KEY") or ""


def _et(iso: str) -> datetime:
    return datetime.fromisoformat(iso.replace("Z", "+00:00")).astimezone(ET)


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _name(r: dict) -> str:
    return f"{r.get('preferred_name') or r.get('first_name') or ''} {r.get('last_name') or ''}".strip()


async def geocode(db, address: str) -> Optional[dict]:
    a = " ".join((address or "").split())
    if not a:
        return None
    hit = await db[GEO].find_one({"address": a.lower()}, {"_id": 0})
    if hit:
        return hit.get("loc")
    if not _key():
        return None
    async with httpx.AsyncClient(timeout=10) as c:
        res = (await c.get("https://maps.googleapis.com/maps/api/geocode/json", params={"address": a, "key": _key()})).json()
    loc = res["results"][0]["geometry"]["location"] if res.get("status") == "OK" and res.get("results") else None
    if loc or res.get("status") == "ZERO_RESULTS":
        await db[GEO].update_one({"address": a.lower()}, {"$set": {"address": a.lower(), "loc": loc, "at": _now()}}, upsert=True)
    return loc


async def _shifts(db, day: date) -> list:
    """Every active work shift that starts or ends on the day (Eastern), one row per resident."""
    lo = datetime.combine(day, datetime.min.time(), ET).astimezone(timezone.utc) - timedelta(hours=14)
    hi = datetime.combine(day + timedelta(days=1), datetime.min.time(), ET).astimezone(timezone.utc)
    evs = await db.sch_events.find({"category": "work", "status": "active", "start_time": {"$gte": lo.isoformat(), "$lt": hi.isoformat()}},
                                   {"_id": 0, "id": 1, "title": 1, "location": 1, "start_time": 1, "end_time": 1, "assigned_resident_ids": 1}).to_list(2000)
    rids = list({r for e in evs for r in e.get("assigned_resident_ids") or []})
    res = {r["id"]: r async for r in db.re_residents.find({"id": {"$in": rids}, "status": "active"}, {"_id": 0, "id": 1, "first_name": 1, "last_name": 1, "preferred_name": 1,
                                                                                                    "housing": 1, "fin_employer_id": 1, "fin_employer_name": 1})}
    props = {p["id"]: p.get("address") for p in await db.re_properties.find({"id": {"$in": list({(r.get("housing") or {}).get("property_id") for r in res.values()})}}, {"_id": 0, "id": 1, "address": 1}).to_list(200)}
    vend = {v["id"]: v for v in await db.fin_vendors.find({"id": {"$in": list({r.get("fin_employer_id") for r in res.values() if r.get("fin_employer_id")})}}, {"_id": 0, "id": 1, "name": 1, "address": 1}).to_list(500)}
    out = []
    for e in evs:
        s, f = _et(e["start_time"]), _et(e.get("end_time") or e["start_time"])
        for rid in e.get("assigned_resident_ids") or []:
            r = res.get(rid)
            if not r:
                continue
            v = vend.get(r.get("fin_employer_id")) or {}
            out.append({"event_id": e["id"], "resident_id": rid, "name": _name(r), "employer": v.get("name") or r.get("fin_employer_name") or e.get("title") or "Work",
                        "work_address": (e.get("location") or "").strip() or v.get("address") or "", "home_address": props.get((r.get("housing") or {}).get("property_id")) or "",
                        "start": s.isoformat(), "end": f.isoformat(), "start_day": s.date().isoformat(), "end_day": f.date().isoformat()})
    return out


async def _run_doc(db, day: str, run: str) -> dict:
    return await db[RUNS].find_one({"date": day, "run": run}, {"_id": 0}) or {"date": day, "run": run, "depot": 0, "excluded": [], "route": None}


async def on_duty(db, day: str, hhmm: str) -> list:
    return await db[ROSTER].find({"date": day, "start": {"$lte": hhmm}, "end": {"$gte": hhmm}, "archived": {"$ne": True}}, {"_id": 0}).sort("start", 1).to_list(20)


async def _optimize(db, depot: str, addrs: list) -> Optional[list]:
    """Google's best visiting order for the stop addresses (round trip from the depot); None when Google can't answer."""
    if len(addrs) < 2 or not _key():
        return list(range(len(addrs))) if addrs else []
    async with httpx.AsyncClient(timeout=20) as c:
        res = (await c.post("https://routes.googleapis.com/directions/v2:computeRoutes",
                            headers={"X-Goog-Api-Key": _key(), "X-Goog-FieldMask": "routes.optimizedIntermediateWaypointIndex"},
                            json={"origin": {"address": depot}, "destination": {"address": depot},
                                  "intermediates": [{"location": {"latLng": {"latitude": a["lat"], "longitude": a["lng"]}}} for a in addrs[:25]],
                                  "travelMode": "DRIVE", "optimizeWaypointOrder": True})).json()
    if not res.get("routes"):
        return None
    order = res["routes"][0].get("optimizedIntermediateWaypointIndex") or list(range(min(len(addrs), 25)))
    return order + list(range(len(order), len(addrs)))


async def build_run(db, day: str, run: str, optimize: bool = False) -> dict:
    d = date.fromisoformat(day)
    doc = await _run_doc(db, day, run)
    when = "start" if run == "am" else "end"
    rows = [x for x in await _shifts(db, d) if x[f"{when}_day"] == day]
    riders, off = [], []
    for x in rows:
        (off if f"{x['event_id']}:{x['resident_id']}" in doc.get("excluded", []) else riders).append(x)
    stops: dict = {}
    for x in sorted(riders, key=lambda z: z[when]):
        a = x["work_address"] or "(no work address on file)"
        sk = a.lower() if x["work_address"] else f"missing:{x['event_id']}:{x['resident_id']}"
        st = stops.setdefault(sk, {"key": sk, "address": a, "employer": x["employer"], "time": x[when], "riders": [], "missing": not x["work_address"]})
        st["time"] = min(st["time"], x[when])
        if any(y["resident_id"] == x["resident_id"] for y in st["riders"]):
            continue  # same shift entered twice
        st["riders"].append({"resident_id": x["resident_id"], "name": x["name"], "event_id": x["event_id"], "time": x[when], "home": x["home_address"]})
    stops = list(stops.values())
    depot = DEPOTS[doc.get("depot") or 0]
    sig = hashlib.sha1(("|".join([depot] + [s["address"] for s in stops])).encode()).hexdigest()
    route = doc.get("route") if (doc.get("route") or {}).get("sig") == sig else None
    for s in stops:
        s["loc"] = None if s["missing"] else await geocode(db, s["address"])
    if optimize:
        waves, ordered_keys = [], []
        for st in sorted(stops, key=lambda z: z["time"]):  # stops within 90 minutes ride one loop; loops run in time order
            if not waves or _et(st["time"]) - _et(waves[-1][0]["time"]) > timedelta(minutes=WAVE_MIN):
                waves.append([])
            waves[-1].append(st)
        for w in waves:
            good = [x for x in w if x["loc"]]
            order = await _optimize(db, depot, [x["loc"] for x in good])
            if order is None:
                raise HTTPException(status_code=422, detail="Google Maps couldn't build the route — check the Maps key and the addresses")
            ordered_keys += [good[i]["key"] for i in order] + [x["key"] for x in w if not x["loc"]]
        route = {"sig": sig, "order": ordered_keys, "at": _now()}
        await db[RUNS].update_one({"date": day, "run": run}, {"$set": {"route": route, "updated_at": _now()}, "$setOnInsert": {"depot": doc.get("depot") or 0, "excluded": doc.get("excluded", [])}}, upsert=True)
    if route:
        pos = {a: i for i, a in enumerate(route["order"])}
        stops.sort(key=lambda s: (pos.get(s["key"], 999), s["time"]))
    else:
        stops.sort(key=lambda s: s["time"])
    first = min(x["time"] for x in stops) if stops else datetime.combine(d, datetime.min.time(), ET).replace(hour=7 if run == "am" else 15).isoformat()
    t = _et(first) - timedelta(minutes=45 if run == "am" else 0)
    coord = await on_duty(db, day, t.strftime("%H:%M"))
    ordered = [s["address"] for s in stops if s["loc"]]
    nav = "https://www.google.com/maps/dir/?" + urlencode({"api": 1, "travelmode": "driving", "origin": depot, "destination": depot, **({"waypoints": "|".join(ordered[:9])} if ordered else {})})
    return {"date": day, "run": run, "label": RUN_LABEL[run], "depot": doc.get("depot") or 0, "depot_address": depot, "depot_loc": await geocode(db, depot),
            "stops": stops, "excluded": [{"resident_id": x["resident_id"], "name": x["name"], "event_id": x["event_id"], "time": x[when], "employer": x["employer"]} for x in off],
            "optimized": bool(route), "optimized_at": (route or {}).get("at"), "nav_url": nav, "coordinators": coord, "rider_count": len(riders)}


SENDS = "sch_transport_sends"
DRIVER_AT, RIDER_AT, WINDOW_H = 5, 19, 3  # 5:00 AM manifest to the coordinator on duty · 7:00 PM heads-up to riders for tomorrow


def _manifest_text(run: dict) -> str:
    lines = [f"TEA Van · {run['label']} {run['date']} · start {run['depot_address']}"]
    for i, st in enumerate(run["stops"], 1):
        who = ", ".join(x["name"] for x in st["riders"])
        lines.append(f"{i}. {_et(st['time']).strftime('%-I:%M %p')} {who} · {st['address']}")
    return "\n".join(lines + [f"Route: {run['nav_url']}"])


async def _once(db, key: str) -> bool:
    r = await db[SENDS].update_one({"key": key}, {"$setOnInsert": {"key": key, "at": _now()}}, upsert=True)
    return r.upserted_id is not None


async def driver_texts(db, day: str) -> int:
    n = 0
    for k in ("am", "pm"):
        run = await build_run(db, day, k)
        if run["stops"] and run["coordinators"]:
            text_people(db, msg=_manifest_text(run), category="transportation", trigger="transport_manifest", actor={"email": None},
                        related={"type": "transport_run", "id": f"{day}:{k}"}, **coord_ids(run["coordinators"]))
            n += 1
    return n


async def rider_texts(db, day: str) -> int:
    n = 0
    for k in ("am", "pm"):
        run = await build_run(db, day, k)
        for i, st in enumerate(run["stops"], 1):
            for x in st["riders"]:
                verb = "drop-off at work" if k == "am" else "pick-up from work"
                text_people(db, msg=f"TEA Van tomorrow ({_et(x['time']).strftime('%a %b %-d')}): you're stop {i} of {len(run['stops'])} on the {run['label'].lower()} — "
                                    f"{verb} at {st['address']} for your {_et(x['time']).strftime('%-I:%M %p')} shift. The van leaves from {run['depot_address']}.",
                            category="transportation", trigger="transport_rider_heads_up", actor={"email": None}, related={"type": "transport_run", "id": f"{day}:{k}"},
                            resident_ids=[x["resident_id"]])
                n += 1
    return n


async def tick(db, now: datetime) -> dict:
    """Called by the 15-minute SMS cron: each text goes out once, in its window."""
    t, out = now.astimezone(ET), {}
    day = t.date()
    if DRIVER_AT <= t.hour < DRIVER_AT + WINDOW_H and await _once(db, f"driver:{day}"):
        out["driver"] = await driver_texts(db, day.isoformat())
    if RIDER_AT <= t.hour < RIDER_AT + WINDOW_H and await _once(db, f"riders:{day + timedelta(days=1)}"):
        out["riders"] = await rider_texts(db, (day + timedelta(days=1)).isoformat())
    return out


class AddrIn(BaseModel):
    resident_id: str
    address: str = Field(min_length=5, max_length=200)


class CoordIn(BaseModel):
    person_kind: Literal["staff", "partner", "resident"]
    person_id: str
    date: str
    start: str = Field(pattern=r"^\d{2}:\d{2}$")
    end: str = Field(pattern=r"^\d{2}:\d{2}$")


class RiderIn(BaseModel):
    event_id: str
    resident_id: str
    on: bool


def build(db, get_user) -> APIRouter:
    r = APIRouter(prefix="/sch/transport", tags=["scheduler-transport"])

    @r.get("/day")
    async def day_view(day: str = "", user=Depends(get_user)):  # noqa: ARG001
        day = day or datetime.now(ET).date().isoformat()
        return {"date": day, "maps_ready": bool(_key()), "depots": DEPOTS, "runs": [await build_run(db, day, "am"), await build_run(db, day, "pm")],
                "can_roster": is_pmc(user) or has(user, "transport_roster")}

    @r.get("/maps-key")
    async def maps_key(user=Depends(get_user)):  # noqa: ARG001
        return {"key": os.environ.get("REACT_APP_GOOGLE_MAPS_API_KEY") or _key()}

    @r.post("/{day}/{run}/optimize")
    async def optimize(day: str, run: Literal["am", "pm"], user=Depends(get_user)):  # noqa: ARG001
        return await build_run(db, day, run, optimize=True)

    @r.post("/{day}/{run}/depot/{idx}")
    async def set_depot(day: str, run: Literal["am", "pm"], idx: int, user=Depends(get_user)):  # noqa: ARG001
        if idx not in range(len(DEPOTS)):
            raise HTTPException(status_code=422, detail="Pick one of the two TEA locations")
        await db[RUNS].update_one({"date": day, "run": run}, {"$set": {"depot": idx, "route": None, "updated_at": _now()}, "$setOnInsert": {"excluded": []}}, upsert=True)
        return await build_run(db, day, run)

    @r.post("/{day}/{run}/rider")
    async def rider(day: str, run: Literal["am", "pm"], body: RiderIn, user=Depends(get_user)):  # noqa: ARG001
        k = f"{body.event_id}:{body.resident_id}"
        await db[RUNS].update_one({"date": day, "run": run}, {("$pull" if body.on else "$addToSet"): {"excluded": k}, "$set": {"updated_at": _now()}, "$setOnInsert": {"depot": 0}}, upsert=True)
        return await build_run(db, day, run)

    @r.post("/employer-address")
    async def employer_address(body: AddrIn, user=Depends(get_user)):
        res = await db.re_residents.find_one({"id": body.resident_id}, {"_id": 0, "fin_employer_id": 1, "fin_employer_name": 1})
        if not res or not res.get("fin_employer_id"):
            raise HTTPException(status_code=422, detail="This resident has no employer set — pick their employer on the Paycheck board first")
        a = " ".join(body.address.split())
        r2 = await db.fin_vendors.update_one({"id": res["fin_employer_id"]}, {"$set": {"address": a, "address_set_by": user.get("email"), "updated_at": _now()}})
        if not r2.matched_count:
            raise HTTPException(status_code=404, detail="Employer not found")
        return {"ok": True, "employer": res.get("fin_employer_name"), "address": a, "found": bool(await geocode(db, a))}

    @r.post("/{day}/texts/{kind}")
    async def send_now(day: str, kind: Literal["driver", "riders"], user=Depends(get_user)):
        if not (is_pmc(user) or has(user, "transport_texts")):
            raise HTTPException(status_code=403, detail="You need the Transportation texts permission")
        return {"sent": await (driver_texts(db, day) if kind == "driver" else rider_texts(db, day))}

    @r.get("/people")
    async def people(user=Depends(get_user)):  # noqa: ARG001
        out = [{"kind": "staff", "id": u["id"], "name": u.get("name") or u.get("email")} async for u in db.users.find({"role": {"$in": ["staff", "super_admin", "partner"]}, "status": {"$nin": ["disabled", "archived"]}}, {"_id": 0, "id": 1, "name": 1, "email": 1})]
        out += [{"kind": "partner", "id": p["id"], "name": f"{p.get('first_name', '')} {p.get('last_name', '')}".strip()} async for p in db.par_partners.find({"status": {"$ne": "inactive"}}, {"_id": 0, "id": 1, "first_name": 1, "last_name": 1})]
        out += [{"kind": "resident", "id": x["id"], "name": _name(x)} async for x in db.re_residents.find({"status": "active"}, {"_id": 0, "id": 1, "first_name": 1, "last_name": 1, "preferred_name": 1})]
        return {"people": sorted(out, key=lambda x: (x["kind"], x["name"].lower()))}

    @r.get("/roster")
    async def roster(start: str = "", user=Depends(get_user)):  # noqa: ARG001
        lo = start or datetime.now(ET).date().isoformat()
        return {"rows": await db[ROSTER].find({"date": {"$gte": lo}, "archived": {"$ne": True}}, {"_id": 0}).sort([("date", 1), ("start", 1)]).to_list(500)}

    @r.post("/roster", status_code=201)
    async def add_coord(body: CoordIn, user=Depends(get_user)):
        if not (is_pmc(user) or has(user, "transport_roster")):
            raise HTTPException(status_code=403, detail="You need the Transportation roster permission")
        date.fromisoformat(body.date)
        if body.end <= body.start:
            raise HTTPException(status_code=422, detail="The shift has to end after it starts")
        names = {p["id"]: p["name"] for p in (await people(user))["people"] if p["kind"] == body.person_kind}
        if body.person_id not in names:
            raise HTTPException(status_code=404, detail="Pick someone from the list")
        doc = {"id": hashlib.sha1(f"{body.person_id}{body.date}{body.start}{_now()}".encode()).hexdigest()[:16], **body.model_dump(), "name": names[body.person_id],
               "created_by": user.get("email"), "created_at": _now()}
        await db[ROSTER].insert_one(dict(doc))
        return doc

    @r.delete("/roster/{cid}")
    async def drop_coord(cid: str, user=Depends(get_user)):
        if not (is_pmc(user) or has(user, "transport_roster")):
            raise HTTPException(status_code=403, detail="You need the Transportation roster permission")
        await db[ROSTER].update_one({"id": cid}, {"$set": {"archived": True, "archived_by": user.get("email"), "archived_at": _now()}})
        return {"ok": True}

    return r


def coord_ids(c: list) -> dict:
    return {"user_ids": [x["person_id"] for x in c if x["person_kind"] == "staff"], "partner_ids": [x["person_id"] for x in c if x["person_kind"] == "partner"],
            "resident_ids": [x["person_id"] for x in c if x["person_kind"] == "resident"]}


def build_portal(db) -> APIRouter:
    from resident_engine.portal import resident_for_token  # noqa: PLC0415
    r = APIRouter(prefix="/sch/portal/transport", tags=["scheduler-transport-portal"])

    def strip(run: dict, rid: str, coord: bool) -> dict:
        for s in run["stops"]:
            s["mine"] = any(x["resident_id"] == rid for x in s["riders"])
            s["names"] = [x["name"] for x in s["riders"]] if coord else []
            s["riders"] = len(s["riders"])
        run["mine_off"] = [x for x in run.pop("excluded") if x["resident_id"] == rid]
        run["coordinators"] = [{"name": c["name"], "start": c["start"], "end": c["end"]} for c in run["coordinators"]]
        return run

    @r.get("")
    async def view(token: str, day: str = ""):
        res = await resident_for_token(db, token)
        day = day or datetime.now(ET).date().isoformat()
        coord = bool(await db[ROSTER].find_one({"date": day, "person_kind": "resident", "person_id": res["id"], "archived": {"$ne": True}}))
        return {"date": day, "is_coordinator": coord, "maps_key": os.environ.get("REACT_APP_GOOGLE_MAPS_API_KEY") or _key(),
                "runs": [strip(await build_run(db, day, k), res["id"], coord) for k in ("am", "pm")]}

    @r.post("/join")
    async def join(token: str, body: RiderIn):
        res = await resident_for_token(db, token)
        ev = await db.sch_events.find_one({"id": body.event_id, "assigned_resident_ids": res["id"], "category": "work", "status": "active"}, {"_id": 0, "start_time": 1})
        if not ev:
            raise HTTPException(status_code=404, detail="That shift isn't on your schedule")
        s = _et(ev["start_time"])
        if s - datetime.now(ET) < timedelta(hours=CUTOFF_H):
            c = await on_duty(db, s.date().isoformat(), (s - timedelta(minutes=45)).strftime("%H:%M"))
            raise HTTPException(status_code=409, detail={"message": f"Your shift starts in less than {CUTOFF_H} hours — ask the coordinator on duty to add you.",
                                                        "coordinators": [{"id": x["id"], "name": x["name"], "start": x["start"], "end": x["end"]} for x in c]})
        for run in ("am", "pm"):
            await db[RUNS].update_one({"date": s.date().isoformat(), "run": run}, {"$pull": {"excluded": f"{body.event_id}:{res['id']}"}})
        return {"ok": True}

    @r.post("/override-request")
    async def ask(token: str, body: RiderIn):
        res = await resident_for_token(db, token)
        ev = await db.sch_events.find_one({"id": body.event_id, "assigned_resident_ids": res["id"]}, {"_id": 0, "start_time": 1})
        if not ev:
            raise HTTPException(status_code=404, detail="That shift isn't on your schedule")
        s = _et(ev["start_time"])
        c = await on_duty(db, s.date().isoformat(), (s - timedelta(minutes=45)).strftime("%H:%M"))
        if not c:
            raise HTTPException(status_code=409, detail="No coordinator is on duty for that time — call the house")
        nm = _name(await db.re_residents.find_one({"id": res["id"]}, {"_id": 0, "first_name": 1, "last_name": 1, "preferred_name": 1}) or {})
        text_people(db, msg=f"TEA Transportation: {nm} asks to be added to the van for their {s.strftime('%-I:%M %p')} shift on {s.strftime('%a %b %-d')}. Add them on the Transportation card.",
                    category="transportation", trigger="transport_override_request", actor={"email": None}, related={"type": "sch_event", "id": body.event_id}, **coord_ids(c))
        return {"ok": True, "texted": [x["name"] for x in c]}

    return r
