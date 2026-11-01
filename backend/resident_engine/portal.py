"""Magic-link resident portal: tokens live until staff revoke them; residents can submit, never verify."""
import contextvars
import hashlib
import secrets
from datetime import datetime, timedelta, timezone
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException

from .common import C, actor, get_or_404, now


def _hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


# Per-request holder: filled when the portal is being used by staff on a resident's behalf ("View as resident").
ACTING = contextvars.ContextVar("portal_acting", default=None)
STAFF_SESSION = "staff_session"


def acting_staff() -> Optional[dict]:
    h = ACTING.get()
    return h.get("staff") if h else None


def staff_stamp() -> dict:
    """{'entered_by_staff': staff} when staff are working inside the resident's portal, else {}."""
    s = acting_staff()
    return {"entered_by_staff": s} if s else {}


async def resident_for_token(db, token: str) -> dict:
    rec = await db[C["portal_tokens"]].find_one({"token_hash": _hash(token), "revoked_at": None})
    if not rec:
        raise HTTPException(status_code=401, detail="This link is invalid or has been revoked. Ask staff for a new one.")
    if rec.get("source") == STAFF_SESSION:
        if (rec.get("expires_at") or "") < now():
            raise HTTPException(status_code=401, detail="This staff view has expired. Open the resident again from the Resident Portal card.")
        h = ACTING.get()
        if h is not None:
            h.update({"staff": rec["created_by"], "resident_id": rec["resident_id"]})
    res = await db[C["residents"]].find_one({"id": rec["resident_id"], "status": "active"}, {"_id": 0})
    if not res:
        raise HTTPException(status_code=401, detail="This link is no longer active.")
    await db[C["portal_tokens"]].update_one({"_id": rec["_id"]}, {"$set": {"last_used_at": now()}})
    return res


async def issue_token(db, rid: str, who: dict) -> dict:
    """Mint a new rp_ resident portal token; every previous active magic link is revoked (PACT Life Pass PIN sessions stay signed in)."""
    await db[C["portal_tokens"]].update_many({"resident_id": rid, "revoked_at": None, "source": {"$nin": ["pin_login", STAFF_SESSION]}},
                                             {"$set": {"revoked_at": now(), "revoked_by": who}})
    token = f"rp_{secrets.token_urlsafe(32)}"
    await db[C["portal_tokens"]].insert_one({"resident_id": rid, "token_hash": _hash(token), "created_by": who,
                                             "created_at": now(), "revoked_at": None, "last_used_at": None})
    return {"token": token, "path": f"/portal/resident?token={token}"}


def _gate(a: dict) -> dict:
    """Hide the pillar question until the homework lesson is passed."""
    from .lessons import locked, progress  # noqa: PLC0415
    out = {**a, "lesson": progress(a), "locked": locked(a)}
    if out["locked"]:
        n = a.get("node_snapshot") or {}
        out["node_snapshot"] = {"id": n.get("id"), "pillar_id": n.get("pillar_id"), "program_week": n.get("program_week")}
    return out


def build(db, get_user) -> APIRouter:
    r = APIRouter(prefix="/re", tags=["resident-portal"])

    async def _revoke(rid: str, who: dict) -> int:
        res = await db[C["portal_tokens"]].update_many({"resident_id": rid, "revoked_at": None},
                                                       {"$set": {"revoked_at": now(), "revoked_by": who}})
        return res.modified_count

    @r.post("/residents/{rid}/portal-session", status_code=201)
    async def staff_session(rid: str, user=Depends(get_user)):
        """Any staff member opens this resident's live portal; every change made is recorded as theirs."""
        res = await get_or_404(db, "residents", rid, "Resident")
        if res.get("status") != "active":
            raise HTTPException(status_code=400, detail="Only active residents have a portal.")
        token = f"rs_{secrets.token_urlsafe(32)}"
        who = actor(user)
        await db[C["portal_tokens"]].insert_one({"resident_id": rid, "token_hash": _hash(token), "created_by": who, "created_at": now(),
                                                 "source": STAFF_SESSION, "revoked_at": None, "last_used_at": None,
                                                 "expires_at": (datetime.now(timezone.utc) + timedelta(hours=4)).isoformat()})
        name = f"{res.get('preferred_name') or res.get('first_name', '')} {res.get('last_name', '')}".strip()
        return {"token": token, "path": f"/portal/resident?token={token}", "resident": {"id": rid, "name": name}}

    @r.delete("/portal-session")
    async def end_staff_session(token: str, user=Depends(get_user)):
        out = await db[C["portal_tokens"]].update_one({"token_hash": _hash(token), "source": STAFF_SESSION, "revoked_at": None},
                                                      {"$set": {"revoked_at": now(), "revoked_by": actor(user)}})
        return {"ended": out.modified_count}

    @r.get("/residents/{rid}/portal-token")
    async def token_status(rid: str, user=Depends(get_user)):  # noqa: ARG001
        rec = await db[C["portal_tokens"]].find_one({"resident_id": rid, "revoked_at": None, "source": {"$nin": ["pin_login", STAFF_SESSION]}},
                                                    {"_id": 0, "token_hash": 0})
        return {"active": bool(rec), "token": rec}

    @r.post("/residents/{rid}/portal-token", status_code=201)
    async def issue(rid: str, user=Depends(get_user)):
        await get_or_404(db, "residents", rid, "Resident")
        return await issue_token(db, rid, actor(user))

    @r.delete("/residents/{rid}/portal-token")
    async def revoke(rid: str, user=Depends(get_user)):
        return {"revoked": await _revoke(rid, actor(user))}

    @r.get("/portal")
    async def portal(token: Optional[str] = None):
        if not token:
            raise HTTPException(status_code=401, detail="Missing link token")
        from .pillar_logic import recompute_state  # noqa: PLC0415
        from .pillars import mark_overdue  # noqa: PLC0415
        res = await resident_for_token(db, token)
        await mark_overdue(db, {"resident_id": res["id"]})
        if not acting_staff():
            await db[C["homework_tasks"]].update_many({"resident_id": res["id"], "archived": {"$ne": True}, "status": "assigned"},
                                                      {"$set": {"status": "pending_resident_response", "updated_at": now()}})
        open_a = await db[C["pillar_assignments"]].find(
            {"resident_id": res["id"], "archived": {"$ne": True}, "status": {"$in": ["pending", "resident_submitted"]}},
            {"_id": 0, "staff_response": 0, "staff_response_by": 0, "assigned_by": 0}).sort("assigned_at", 1).to_list(20)
        hw = {h["id"]: h for h in await db[C["homework_tasks"]].find(
            {"id": {"$in": [a["homework_task_id"] for a in open_a]}},
            {"_id": 0, "verified_by": 0, "staff_response": 0}).to_list(20)}
        return {"resident": {"id": res["id"], "first_name": res.get("preferred_name") or res["first_name"],
                             "current_phase": res.get("current_phase")},
                "pillars": await db[C["pillars"]].find({}, {"_id": 0, "owner_role_default": 0}).sort("order", 1).to_list(10),
                "participant_state": await recompute_state(db, res),
                "assignments": [_gate({**a, "homework_task": hw.get(a["homework_task_id"])}) for a in open_a]}

    return r
