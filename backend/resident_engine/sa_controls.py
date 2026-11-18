"""SA Controls (Super Admin only): status management, phase override, magic links, agreement + intake audits,
Staff Access (staff_permissions) and case-manager assignment. Every change is logged in the resident history."""
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel

from .access import STAFF_PERMS, history_entry, log_resident, require_sa
from .common import C, PHASES, RESIDENT_STATUSES, actor, new_id, now
from .portal import issue_token

ROW = {"_id": 0, "id": 1, "first_name": 1, "last_name": 1, "preferred_name": 1, "status": 1, "current_phase": 1,
       "intake_status": 1, "intake_date": 1, "program_agreement_signed_at": 1, "case_manager_id": 1, "case_manager": 1}


class ReasonIn(BaseModel):
    to: str
    reason: str


class CaseManagerIn(BaseModel):
    user_id: Optional[str] = None


class PermIn(BaseModel):
    key: str
    granted: bool


def _reason(r: str) -> str:
    if not (r or "").strip():
        raise HTTPException(status_code=422, detail="A reason note is required")
    return r.strip()


async def apply_status_change(db, rid: str, to: str, reason: str, user: dict, res: dict) -> None:
    extra = {"status": to, "updated_at": now(), "updated_by": actor(user)}
    if to in ("exited", "graduated"):
        extra["housing"] = None
        await db[C["room_assignments"]].update_many({"resident_id": rid, "status": "active"}, {
            "$set": {"status": "ended", "move_out_date": now()[:10], "move_out_reason": f"Resident {to}: {reason}"},
            "$push": {"history": {"at": now(), "actor": actor(user), "from_status": "active", "to_status": "ended",
                                  "note": f"Resident {to}"}}})
    await log_resident(db, rid, history_entry(user, "status", res["status"], to, reason), extra)


def build(db, get_user) -> APIRouter:
    r = APIRouter(prefix="/re/sa", tags=["resident-sa-controls"])

    async def _res(rid: str) -> dict:
        res = await db[C["residents"]].find_one({"id": rid}, {"_id": 0})
        if not res:
            raise HTTPException(status_code=404, detail="Resident not found")
        return res

    @r.get("/residents")
    async def roster(intake_status: Optional[str] = None, status: Optional[str] = None, user=Depends(get_user)):
        require_sa(user, "use SA Controls")
        flt = {k: v for k, v in {"status": status}.items() if v}
        if intake_status == "not_started":
            flt["intake_status"] = {"$in": [None, "not_started"]}
        elif intake_status:
            flt["intake_status"] = intake_status
        rows = await db[C["residents"]].find(flt, ROW).sort("last_name", 1).to_list(5000)
        rows = [{**x, "intake_status": x.get("intake_status") or "not_started",
                 "agreement_signed": bool(x.get("program_agreement_signed_at"))} for x in rows]
        return {"residents": rows, "statuses": sorted(RESIDENT_STATUSES - {"archived"}), "phases": PHASES,
                "unsigned": sum(not x["agreement_signed"] for x in rows)}

    @r.get("/residents/{rid}/history")
    async def history(rid: str, user=Depends(get_user)):
        require_sa(user, "use SA Controls")
        return {"history": list(reversed((await _res(rid)).get("history") or []))}

    @r.post("/residents/{rid}/status")
    async def change_status(rid: str, body: ReasonIn, user=Depends(get_user)):
        require_sa(user, "change resident status")
        if body.to not in RESIDENT_STATUSES:
            raise HTTPException(status_code=422, detail=f"Status must be one of {sorted(RESIDENT_STATUSES)}")
        reason = _reason(body.reason)
        res = await _res(rid)
        if "archived" in (body.to, res["status"]):
            raise HTTPException(status_code=422, detail="Use the Archive / Unarchive button on the resident (a reason is required)")
        if res["status"] == body.to:
            raise HTTPException(status_code=409, detail=f"Resident is already {body.to}")
        await apply_status_change(db, rid, body.to, reason, user, res)
        return {k: v for k, v in (await _res(rid)).items() if k != "history"}

    @r.post("/residents/{rid}/phase")
    async def override_phase(rid: str, body: ReasonIn, user=Depends(get_user)):
        require_sa(user, "override phases")
        if body.to not in PHASES:
            raise HTTPException(status_code=422, detail=f"Phase must be one of {PHASES}")
        reason = _reason(body.reason)
        res = await _res(rid)
        cur = res.get("current_phase")
        if cur == body.to:
            raise HTTPException(status_code=409, detail=f"Resident is already in Phase {body.to}")
        ts = now()
        await db[C["phase_history"]].insert_one({"id": new_id(), "resident_id": rid, "from_phase": cur, "to_phase": body.to,
                                                 "reason": reason, "override": True, "changed_by": actor(user),
                                                 "changed_at": ts, "created_at": ts})
        direction = "advance" if PHASES.index(body.to) > PHASES.index(cur or "I") else "revert"
        await log_resident(db, rid, history_entry(user, f"phase_override_{direction}", cur, body.to, reason),
                           {"current_phase": body.to, "updated_at": ts})
        return {"id": rid, "current_phase": body.to, "from_phase": cur, "direction": direction}

    @r.post("/residents/{rid}/magic-link", status_code=201)
    async def magic_link(rid: str, user=Depends(get_user)):
        require_sa(user, "mint resident magic links")
        await _res(rid)
        out = await issue_token(db, rid, actor(user))
        await log_resident(db, rid, history_entry(user, "magic_link", None, None, "New portal link minted; previous revoked"))
        return out

    @r.put("/residents/{rid}/case-manager")
    async def set_case_manager(rid: str, body: CaseManagerIn, user=Depends(get_user)):
        require_sa(user, "assign case managers")
        res = await _res(rid)
        cm = None
        if body.user_id:
            u = await db.users.find_one({"id": body.user_id}, {"_id": 0, "id": 1, "name": 1, "email": 1,
                                                               "staff_permissions": 1, "role": 1})
            if not u:
                raise HTTPException(status_code=404, detail="Staff user not found")
            if u.get("role") != "super_admin" and "case_manager" not in (u.get("staff_permissions") or []):
                raise HTTPException(status_code=422, detail="That user does not have the case_manager permission")
            cm = {"name": u.get("name") or u["email"], "email": u["email"]}
        prev = (res.get("case_manager") or {}).get("email")
        await log_resident(db, rid, history_entry(user, "case_manager", prev, cm and cm["email"], "Case manager assigned"),
                           {"case_manager_id": body.user_id or None, "case_manager": cm})
        return {"id": rid, "case_manager_id": body.user_id or None, "case_manager": cm}

    @r.get("/staff")
    async def staff(user=Depends(get_user)):
        require_sa(user, "manage staff access")
        rows = await db.users.find({"role": {"$in": ["staff", "partner", "super_admin"]}, "status": {"$ne": "disabled"}},
                                   {"_id": 0, "id": 1, "name": 1, "email": 1, "role": 1, "staff_permissions": 1,
                                    "mobile_phone_number": 1}).sort("name", 1).to_list(2000)
        return {"staff": [{**u, "staff_permissions": sorted(STAFF_PERMS) if u["role"] == "super_admin"
                           else u.get("staff_permissions") or []} for u in rows], "permissions": STAFF_PERMS}

    @r.put("/staff/{uid}/permissions")
    async def set_staff_perm(uid: str, body: PermIn, user=Depends(get_user)):
        require_sa(user, "manage staff access")
        raise HTTPException(status_code=410, detail="Access is set in one place only: SA Controls · Access Matrix")
        if body.key not in STAFF_PERMS:
            raise HTTPException(status_code=422, detail="Unknown permission key")
        u = await db.users.find_one({"id": uid}, {"_id": 0, "role": 1})
        if not u:
            raise HTTPException(status_code=404, detail="Staff user not found")
        if u["role"] == "super_admin":
            raise HTTPException(status_code=409, detail="Super Admins always have every permission")
        op = "$addToSet" if body.granted else "$pull"
        await db.users.update_one({"id": uid}, {op: {"staff_permissions": body.key},
                                                "$push": {"staff_permission_log": {"at": now(), "actor": actor(user),
                                                                                   "key": body.key, "granted": body.granted}}})
        doc = await db.users.find_one({"id": uid}, {"_id": 0, "staff_permissions": 1})
        return {"id": uid, "staff_permissions": doc.get("staff_permissions") or []}

    return r
