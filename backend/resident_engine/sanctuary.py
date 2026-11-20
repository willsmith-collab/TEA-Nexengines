"""Sanctuary cards: properties, room assignments (source of truth for housing), incident reports with SMS fan-out.
Visibility: SA + CAO see everything; a house manager sees only properties where house_manager_id == their id."""
import asyncio
from datetime import date
from typing import List, Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from pymongo.errors import DuplicateKeyError

from .access import has, history_entry, is_sa, log_resident, require_sa
from .common import C, actor, new_id, now

INCIDENT_TYPES = ("altercation", "medical", "property_damage", "rule_violation", "security", "other")


class PropertyIn(BaseModel):
    property_name: str
    address: str = ""
    city: str = ""
    state: str = ""
    zip: str = ""
    total_beds: int = Field(ge=0)
    house_manager_id: Optional[str] = None
    notes: str = ""


class PropertyPatch(BaseModel):
    property_name: Optional[str] = None
    address: Optional[str] = None
    city: Optional[str] = None
    state: Optional[str] = None
    zip: Optional[str] = None
    total_beds: Optional[int] = Field(default=None, ge=0)
    house_manager_id: Optional[str] = None
    notes: Optional[str] = None


class AssignIn(BaseModel):
    resident_id: str
    property_id: str
    room_label: str
    move_in_date: str
    bed_id: Optional[str] = None


NCN_AMOUNT = 10.0


class NcnIn(BaseModel):
    resident_ids: List[str]
    reason: str


class IncidentIn(BaseModel):
    property_id: str
    resident_ids: List[str] = []
    incident_date: str
    incident_type: str
    description: str
    action_taken: str = ""


class NoteIn(BaseModel):
    note: str = ""


def _hist(user, frm, to, note=""):
    return {"at": now(), "actor": actor(user), "from_status": frm, "to_status": to, "note": note}


def _note(n: str, what: str) -> str:
    if not (n or "").strip():
        raise HTTPException(status_code=422, detail=f"{what} is required")
    return n.strip()


def build(db, get_user, send_sms=None) -> APIRouter:
    r = APIRouter(prefix="/re/sanctuary", tags=["resident-sanctuary"])
    P, A, I = db[C["properties"]], db[C["room_assignments"]], db[C["incidents"]]

    def sees_all(user: dict) -> bool:
        return has(user, "cao")

    def require_view(user: dict) -> None:
        if not (sees_all(user) or has(user, "house_manager") or user.get("card_grant")):
            raise HTTPException(status_code=403, detail="Super Admin, CAO or house manager access required")

    async def prop_ids(user: dict) -> Optional[list]:
        return None if sees_all(user) else await P.distinct("id", {"house_manager_id": user.get("id")})

    async def load_prop(pid: str, user: dict) -> dict:
        ids = await prop_ids(user)
        p = await P.find_one({"id": pid}, {"_id": 0})
        if not p or (ids is not None and pid not in ids):
            raise HTTPException(status_code=404, detail="Property not found")
        return p

    def beds_of(p: dict) -> int:
        return p.get("total_beds") if p.get("total_beds") is not None else sum(len(x.get("beds", [])) for x in p.get("rooms", []))

    async def view_prop(p: dict) -> dict:
        active = await A.count_documents({"property_id": p["id"], "status": "active"})
        total = beds_of(p)
        return {**p, "property_name": p.get("property_name") or p.get("name"), "total_beds": total, "active_beds": active,
                "vacant_beds": max(total - active, 0), "occupancy_pct": round(active / total * 100, 1) if total else 0,
                "status": p.get("status") or "active"}

    async def manager(uid: Optional[str]) -> Optional[dict]:
        if not uid:
            return None
        u = await db.users.find_one({"id": uid}, {"_id": 0, "id": 1, "name": 1, "email": 1, "role": 1, "staff_permissions": 1})
        if not u or not (u["role"] == "super_admin" or "house_manager" in (u.get("staff_permissions") or [])):
            raise HTTPException(status_code=422, detail="House manager must be a staff user with the house_manager permission")
        return {"name": u.get("name") or u["email"], "email": u["email"], "phone": None}

    # ── Properties ──
    @r.get("/properties")
    async def list_props(status: Optional[str] = None, user=Depends(get_user)):
        require_view(user)
        ids = await prop_ids(user)
        flt = {**({} if ids is None else {"id": {"$in": ids}}),
               **({"status": status} if status == "inactive" else {"status": {"$ne": "inactive"}} if status == "active" else {})}
        rows = await P.find({**flt, "archived": {"$ne": True}}, {"_id": 0}).sort("name", 1).to_list(500)
        return {"records": [await view_prop(p) for p in rows]}

    @r.get("/properties/summary")
    async def prop_summary(user=Depends(get_user)):
        recs = (await list_props("active", user))["records"]
        total, used = sum(x["total_beds"] for x in recs), sum(x["active_beds"] for x in recs)
        return {"count": len(recs), "occupancy_pct": round(used / total * 100, 1) if total else 0}

    @r.get("/properties/{pid}")
    async def get_prop(pid: str, user=Depends(get_user)):
        require_view(user)
        return await view_prop(await load_prop(pid, user))

    @r.post("/properties", status_code=201)
    async def create_prop(body: PropertyIn, user=Depends(get_user)):
        require_sa(user, "create properties")
        if not body.property_name.strip():
            raise HTTPException(status_code=422, detail="Property name is required")
        d = body.model_dump()
        doc = {"id": new_id(), **d, "name": d["property_name"].strip(), "property_name": d["property_name"].strip(),
               "house_manager": await manager(body.house_manager_id), "rooms": [], "status": "active",
               "history": [_hist(user, None, "active", "created")], "created_by": actor(user), "created_at": now()}
        await P.insert_one(dict(doc))
        return await view_prop(doc)

    @r.patch("/properties/{pid}")
    async def edit_prop(pid: str, body: PropertyPatch, user=Depends(get_user)):
        require_sa(user, "edit properties")
        p = await load_prop(pid, user)
        upd = body.model_dump(exclude_unset=True)
        if "property_name" in upd:
            if not (upd["property_name"] or "").strip():
                raise HTTPException(status_code=422, detail="Property name is required")
            upd["name"] = upd["property_name"] = upd["property_name"].strip()
        if "house_manager_id" in upd:
            upd["house_manager"] = await manager(upd["house_manager_id"])
        if not upd:
            raise HTTPException(status_code=422, detail="Nothing to update")
        st = p.get("status") or "active"
        await P.update_one({"id": pid}, {"$set": upd, "$push": {"history": _hist(user, st, st, "edited · " + ", ".join(upd))}})
        return await get_prop(pid, user)

    async def _prop_status(pid: str, user: dict, to: str):
        require_sa(user, "change property status")
        p = await load_prop(pid, user)
        st = p.get("status") or "active"
        if st == to:
            raise HTTPException(status_code=409, detail=f"Property is already {to}")
        if to == "inactive" and await A.count_documents({"property_id": pid, "status": "active"}):
            raise HTTPException(status_code=409, detail="End the active room assignments before deactivating")
        await P.update_one({"id": pid}, {"$set": {"status": to}, "$push": {"history": _hist(user, st, to)}})
        return await get_prop(pid, user)

    @r.patch("/properties/{pid}/deactivate")
    async def deactivate(pid: str, user=Depends(get_user)):
        return await _prop_status(pid, user, "inactive")

    @r.patch("/properties/{pid}/activate")
    async def activate(pid: str, user=Depends(get_user)):
        return await _prop_status(pid, user, "active")

    # ── Room assignments ──
    async def _names(rows: list) -> list:
        rids = list({x["resident_id"] for x in rows})
        pids = list({x["property_id"] for x in rows})
        rn = {x["id"]: f"{x['first_name']} {x['last_name']}" async for x in db[C["residents"]].find(
            {"id": {"$in": rids}}, {"_id": 0, "id": 1, "first_name": 1, "last_name": 1})}
        pn = {x["id"]: x.get("property_name") or x["name"] async for x in P.find({"id": {"$in": pids}}, {"_id": 0, "id": 1, "name": 1, "property_name": 1})}
        return [{**x, "resident_name": rn.get(x["resident_id"], "—"), "property_name": pn.get(x["property_id"], "—")} for x in rows]

    @r.get("/room-assignments")
    async def list_assign(status: Optional[str] = None, resident_id: Optional[str] = None,
                          property_id: Optional[str] = None, user=Depends(get_user)):
        require_view(user)
        ids = await prop_ids(user)
        flt = {k: v for k, v in {"status": status, "resident_id": resident_id}.items() if v}
        if property_id or ids is not None:
            flt["property_id"] = {"$in": [i for i in (ids if ids is not None else [property_id]) if not property_id or i == property_id]}
        rows = await A.find(flt, {"_id": 0}).sort([("status", 1), ("move_in_date", -1)]).to_list(5000)
        return {"records": await _names(rows)}

    @r.get("/room-assignments/summary")
    async def assign_summary(user=Depends(get_user)):
        recs = (await list_props("active", user))["records"]
        return {"count": sum(x["active_beds"] for x in recs), "vacant": sum(x["vacant_beds"] for x in recs)}

    @r.post("/room-assignments", status_code=201)
    async def assign(body: AssignIn, user=Depends(get_user)):
        require_sa(user, "assign rooms")
        res = await db[C["residents"]].find_one({"id": body.resident_id}, {"_id": 0})
        if not res:
            raise HTTPException(status_code=404, detail="Resident not found")
        p = await load_prop(body.property_id, user)
        if (p.get("status") or "active") != "active":
            raise HTTPException(status_code=409, detail="Property is inactive")
        if not body.room_label.strip():
            raise HTTPException(status_code=422, detail="room_label is required")
        if await A.count_documents({"property_id": p["id"], "status": "active"}) >= beds_of(p):
            raise HTTPException(status_code=409, detail="Property has no vacant beds")
        room = next((x for x in p.get("rooms", []) if x["name"].lower() == body.room_label.strip().lower()), None)
        doc = {"id": new_id(), "resident_id": body.resident_id, "property_id": p["id"], "room_label": body.room_label.strip(),
               "room_id": room["id"] if room else None, "bed_id": body.bed_id, "move_in_date": body.move_in_date,
               "move_out_date": None, "move_out_reason": None, "status": "active", "assigned_by": actor(user),
               "history": [_hist(user, None, "active", "assigned")], "created_at": now()}
        try:
            await A.insert_one(dict(doc))
        except DuplicateKeyError:
            raise HTTPException(status_code=409, detail="Resident already has an active room assignment") from None
        await log_resident(db, body.resident_id, history_entry(user, "room_assignment", None, doc["room_label"],
                                                                f"Moved in at {p.get('name')}"),
                           {"housing": {"property_id": p["id"], "room_id": doc["room_id"], "bed_id": body.bed_id}})
        return (await _names([doc]))[0]

    @r.patch("/room-assignments/{aid}/end")
    async def end_assign(aid: str, body: NoteIn, user=Depends(get_user)):
        require_sa(user, "end room assignments")
        reason = _note(body.note, "A move-out reason")
        a = await A.find_one({"id": aid}, {"_id": 0})
        if not a:
            raise HTTPException(status_code=404, detail="Assignment not found")
        if a["status"] != "active":
            raise HTTPException(status_code=409, detail="Assignment already ended")
        await A.update_one({"id": aid}, {"$set": {"status": "ended", "move_out_date": date.today().isoformat(),
                                                  "move_out_reason": reason},
                                         "$push": {"history": _hist(user, "active", "ended", reason)}})
        await log_resident(db, a["resident_id"], history_entry(user, "room_assignment", a["room_label"], None, reason),
                           {"housing": None})
        return (await _names([await A.find_one({"id": aid}, {"_id": 0})]))[0]

    # ── Incidents ──
    async def inc_scope(user: dict) -> dict:
        if sees_all(user):
            return {}
        ors = [{"reported_by.id": user.get("id")}]
        if has(user, "house_manager"):
            ors.append({"property_id": {"$in": await prop_ids(user)}})
        return {"$or": ors}

    async def fan_out(doc: dict) -> list:
        if not send_sms:
            return []
        users = await db.users.find({"$or": [{"role": "super_admin"}, {"staff_permissions": "cao"}],
                                     "mobile_phone_number": {"$nin": [None, ""]}},
                                    {"_id": 0, "id": 1, "mobile_phone_number": 1}).to_list(200)
        body = f"TEA incident ({doc['incident_type'].replace('_', ' ')}) at {doc['property_name']} on {doc['incident_date']}: {doc['description'][:120]}"
        results = await asyncio.gather(*(send_sms(u["mobile_phone_number"], body, u["id"]) for u in users), return_exceptions=True)
        return [{"user_id": u["id"], "status": (x or {}).get("status") if isinstance(x, dict) else "error"} for u, x in zip(users, results)]

    @r.get("/incidents")
    async def list_inc(status: Optional[str] = None, user=Depends(get_user)):
        if not (has(user, "case_manager") or has(user, "house_manager") or sees_all(user) or user.get("card_grant")):
            raise HTTPException(status_code=403, detail="Not allowed to view incidents")
        flt = {**(await inc_scope(user)), **({"status": status} if status else {})}
        rows = await I.find({**flt, "archived": {"$ne": True}}, {"_id": 0}).to_list(5000)
        rows.sort(key=lambda x: x["incident_date"], reverse=True)
        rows.sort(key=lambda x: x["status"] != "escalated")
        return {"records": rows}

    @r.get("/incidents/summary")
    async def inc_summary(user=Depends(get_user)):
        sc = await inc_scope(user)
        return {s: await I.count_documents({**sc, "status": s}) for s in ("open", "escalated")}

    @r.get("/incidents/{iid}")
    async def get_inc(iid: str, user=Depends(get_user)):
        if not (has(user, "case_manager") or has(user, "house_manager") or sees_all(user) or user.get("card_grant")):
            raise HTTPException(status_code=403, detail="Not allowed to view incidents")
        inc = await I.find_one({**(await inc_scope(user)), "id": iid}, {"_id": 0})
        if not inc:
            raise HTTPException(status_code=404, detail="Incident not found")
        return inc

    @r.post("/incidents/{iid}/ncn", status_code=201)
    async def assign_ncn(iid: str, body: NcnIn, user=Depends(get_user)):
        """Non Compliance Notice: $10 restitution per resident, straight onto the line of credit in the NCN's week."""
        from finance_engine.loans import straight_to_loc  # noqa: PLC0415
        from finance_engine.penalties import PenaltyIn, issue  # noqa: PLC0415
        if not (is_sa(user) or has(user, "case_manager")):
            raise HTTPException(status_code=403, detail="Only Super Admins and case managers can assign NCNs")
        reason = _note(body.reason, "A reason")
        inc = await I.find_one({**(await inc_scope(user)), "id": iid}, {"_id": 0})
        if not inc:
            raise HTTPException(status_code=404, detail="Incident not found")
        if not body.resident_ids or any(x not in inc["resident_ids"] for x in body.resident_ids):
            raise HTTPException(status_code=422, detail="Pick residents involved in this incident")
        label = f"NCN · {inc['incident_type'].replace('_', ' ')} {inc['incident_date']} · {reason}"
        ncns = []
        for rid in dict.fromkeys(body.resident_ids):
            pen = await issue(db, user, PenaltyIn(resident_id=rid, penalty_type="restitution", amount=NCN_AMOUNT, reason=label,
                                                  reference_id=iid, reference_type="re_incidents"))
            t = await db.fin_transactions.find_one({"id": pen["ledger_txn_id"]}, {"_id": 0})
            if t:
                await straight_to_loc(db, user, {**t, "description": label}, "NCN restitution")
            ncns.append({"id": new_id(), "resident_id": rid, "penalty_id": pen["id"], "amount": NCN_AMOUNT, "reason": reason, "by": actor(user), "at": now()})
        await I.update_one({"id": iid}, {"$push": {"ncns": {"$each": ncns},
                                                   "history": _hist(user, inc["status"], inc["status"], f"{len(ncns)} NCN(s) · ${NCN_AMOUNT * len(ncns):,.2f} restitution · {reason}")}})
        return await I.find_one({"id": iid}, {"_id": 0})

    @r.post("/incidents", status_code=201)
    async def file_incident(body: IncidentIn, user=Depends(get_user)):
        if not (is_sa(user) or has(user, "case_manager")):
            raise HTTPException(status_code=403, detail="Only Super Admins and case managers can file incidents")
        if body.incident_type not in INCIDENT_TYPES:
            raise HTTPException(status_code=422, detail=f"incident_type must be one of {list(INCIDENT_TYPES)}")
        _note(body.description, "A description")
        p = await P.find_one({"id": body.property_id}, {"_id": 0})
        if not p:
            raise HTTPException(status_code=404, detail="Property not found")
        if len(body.resident_ids) != await db[C["residents"]].count_documents({"id": {"$in": body.resident_ids}}):
            raise HTTPException(status_code=422, detail="Unknown resident in resident_ids")
        doc = {"id": new_id(), **body.model_dump(), "property_name": p.get("property_name") or p["name"],
               "reported_by": actor(user), "status": "open", "sms_sent": False, "sms_attempts": [],
               "resolved_by": None, "resolved_at": None, "resolution_notes": None,
               "history": [_hist(user, None, "open", "filed")], "created_at": now()}
        await I.insert_one(dict(doc))
        attempts = await fan_out(doc)
        sent = any(a["status"] == "sent" for a in attempts)
        await I.update_one({"id": doc["id"]}, {"$set": {"sms_sent": sent, "sms_attempts": attempts}})
        return {**doc, "sms_sent": sent, "sms_attempts": attempts}

    async def _inc_move(iid: str, user: dict, frm: tuple, to: str, note: str, need_note: bool) -> dict:
        require_sa(user, f"{to} incidents")
        if need_note:
            _note(note, "Resolution notes")
        inc = await I.find_one({"id": iid}, {"_id": 0})
        if not inc:
            raise HTTPException(status_code=404, detail="Incident not found")
        if inc["status"] not in frm:
            raise HTTPException(status_code=409, detail=f"Incident is {inc['status']}")
        st = {"status": to, **({"resolution_notes": note.strip()} if note.strip() else {})}
        if to in ("resolved", "closed"):
            st.update(resolved_by=actor(user), resolved_at=now())
        await I.update_one({"id": iid}, {"$set": st, "$push": {"history": _hist(user, inc["status"], to, note.strip())}})
        return await I.find_one({"id": iid}, {"_id": 0})

    @r.patch("/incidents/{iid}/resolve")
    async def resolve(iid: str, body: NoteIn, user=Depends(get_user)):
        return await _inc_move(iid, user, ("open", "escalated"), "resolved", body.note, True)

    @r.patch("/incidents/{iid}/escalate")
    async def escalate(iid: str, body: NoteIn, user=Depends(get_user)):
        return await _inc_move(iid, user, ("open", "resolved"), "escalated", body.note, True)

    @r.patch("/incidents/{iid}/close")
    async def close(iid: str, body: NoteIn, user=Depends(get_user)):
        return await _inc_move(iid, user, ("open", "resolved", "escalated"), "closed", body.note, False)

    return r


async def migrate(db) -> None:
    """Idempotent: property defaults + one active room assignment per currently-housed resident."""
    P, A = db[C["properties"]], db[C["room_assignments"]]
    async for p in P.find({"status": {"$exists": False}}, {"_id": 0}):
        beds = sum(len(r.get("beds", [])) for r in p.get("rooms", []))
        await P.update_one({"id": p["id"]}, {"$set": {"status": "active", "total_beds": beds, "property_name": p["name"],
                                                     "city": "", "state": "", "zip": "", "house_manager_id": None,
                                                     "notes": p.get("notes", ""), "history": []}})
    props = {p["id"]: p async for p in P.find({}, {"_id": 0})}
    async for res in db[C["residents"]].find({"housing.property_id": {"$nin": [None, ""]}, "status": "active"}, {"_id": 0}):
        if await A.find_one({"resident_id": res["id"], "status": "active"}, {"_id": 1}):
            continue
        h, p = res["housing"], props.get(res["housing"]["property_id"])
        room = next((x for x in (p or {}).get("rooms", []) if x["id"] == h.get("room_id")), None)
        await A.insert_one({"id": new_id(), "resident_id": res["id"], "property_id": h["property_id"],
                            "room_label": room["name"] if room else "Unassigned room", "room_id": h.get("room_id"),
                            "bed_id": h.get("bed_id"), "move_in_date": res.get("intake_date") or res["created_at"][:10],
                            "move_out_date": None, "move_out_reason": None, "status": "active",
                            "assigned_by": {"id": None, "name": "migration", "email": None},
                            "history": [{"at": now(), "actor": None, "from_status": None, "to_status": "active",
                                         "note": "migrated from residents.housing"}], "created_at": now()})
