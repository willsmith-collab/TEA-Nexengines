"""Live Users (Super Admin only): every account with a sign-in PIN, who is online right now, where they are, and for how long.
Each app pings /api/presence/ping every ~20s with its page + section; online = pinged in the last 60s; a gap over 2 min starts a new session."""
import time
from datetime import datetime, timezone
from typing import Optional

from fastapi import APIRouter, Depends, Header, HTTPException, Request
from pydantic import BaseModel, Field

COLL = "sys_presence"
ONLINE_S = 60
GAP_S = 120
HAS_PIN = {"pin_hash": {"$nin": [None, ""]}}


class PingIn(BaseModel):
    page: str = Field("", max_length=300)
    section: str = Field("", max_length=300)


def _iso(ts: Optional[float]) -> Optional[str]:
    return datetime.fromtimestamp(ts, timezone.utc).isoformat() if ts else None


async def identify(db, get_user, authorization: str, request: Request, staff_view_ok: bool = False) -> Optional[str]:
    """'kind:id' for whoever holds this token — desk JWT, contract vendor (cv_) or resident portal (rp_)."""
    from resident_engine.portal import STAFF_SESSION, _hash, resident_for_token  # noqa: PLC0415
    tok = authorization[7:] if authorization.startswith("Bearer ") else ""
    if tok.startswith("rp_"):
        rec = await db.re_portal_tokens.find_one({"token_hash": _hash(tok), "revoked_at": None}, {"_id": 0, "source": 1})
        if rec and rec.get("source") == STAFF_SESSION and not staff_view_ok:
            return None  # staff looking through a resident's portal is not the resident
        return f"resident:{(await resident_for_token(db, tok))['id']}"
    if tok.startswith("cv_"):
        from vendor_portal import vendor_for_token  # noqa: PLC0415
        return f"vendor:{(await vendor_for_token(db, tok))['id']}"
    u = await get_user(authorization=authorization, request=request)
    if u.get("resident_leader_id"):
        return f"resident:{u['resident_leader_id']}"
    if u.get("vendor_id"):
        return f"vendor:{u['vendor_id']}"
    if u.get("role") == "partner_user":
        return f"partner:{u.get('partner_id')}"
    return f"staff:{u['id']}"


def build(db, get_user, require_sa) -> APIRouter:
    r = APIRouter(prefix="/presence", tags=["presence"])

    async def who(authorization: str, request: Request) -> Optional[str]:
        return await identify(db, get_user, authorization, request)

    @r.post("/ping")
    async def ping(body: PingIn, request: Request, authorization: str = Header("")):
        if not authorization:
            raise HTTPException(status_code=401, detail="Not signed in")
        key = await who(authorization, request)
        if not key:
            return {"ok": True}
        now = time.time()
        prev = await db[COLL].find_one({"key": key}, {"_id": 0, "last_seen": 1, "session_started": 1})
        started = prev["session_started"] if prev and now - prev.get("last_seen", 0) < GAP_S else now
        await db[COLL].update_one({"key": key}, {"$set": {"key": key, "page": body.page.strip(), "section": body.section.strip(),
                                                          "last_seen": now, "session_started": started}}, upsert=True)
        return {"ok": True}

    async def people() -> list:
        out = []
        async for u in db.users.find({**HAS_PIN, "role": {"$ne": "partner_user"}}, {"_id": 0, "id": 1, "name": 1, "email": 1, "role": 1, "status": 1}):
            out.append({"key": f"staff:{u['id']}", "name": u.get("name") or u.get("email"), "type": "Super admin" if u.get("role") == "super_admin" else "Staff",
                        "disabled": u.get("status") == "disabled"})
        async for p in db.par_partners.find(HAS_PIN, {"_id": 0, "id": 1, "first_name": 1, "last_name": 1, "type": 1, "status": 1}):
            out.append({"key": f"partner:{p['id']}", "name": f"{p.get('first_name', '')} {p.get('last_name', '')}".strip(),
                        "type": f"Partner · {str(p.get('type') or 'partner').replace('_', ' ').title()}", "disabled": p.get("status") != "active"})
        async for x in db.re_residents.find(HAS_PIN, {"_id": 0, "id": 1, "first_name": 1, "last_name": 1, "preferred_name": 1, "status": 1}):
            out.append({"key": f"resident:{x['id']}", "name": f"{x.get('preferred_name') or x.get('first_name', '')} {x.get('last_name', '')}".strip(),
                        "type": "Resident", "disabled": x.get("status") != "active"})
        async for v in db.cv_vendors.find(HAS_PIN, {"_id": 0, "id": 1, "name": 1, "company": 1, "status": 1}):
            out.append({"key": f"vendor:{v['id']}", "name": v.get("name") or v.get("company"), "company": v.get("company"),
                        "type": "Contract Vendor", "disabled": v.get("status") != "active"})
        return out

    @r.get("/live")
    async def live(user=Depends(require_sa)):
        now = time.time()
        seen = {p["key"]: p async for p in db[COLL].find({}, {"_id": 0})}
        rows = []
        for p in await people():
            s = seen.get(p["key"]) or {}
            online = now - s.get("last_seen", 0) < ONLINE_S
            rows.append({**p, "online": online, "page": s.get("page") if online else None, "section": s.get("section") if online else None,
                         "active_seconds": int(now - s["session_started"]) if online else None, "last_seen": _iso(s.get("last_seen")),
                         "last_page": s.get("page"), "last_section": s.get("section")})
        rows.sort(key=lambda x: (not x["online"], -(seen.get(x["key"], {}).get("last_seen") or 0), (x["name"] or "").lower()))
        return {"rows": rows, "online": sum(1 for x in rows if x["online"]), "total": len(rows), "at": _iso(now)}

    return r


async def startup(db) -> None:
    await db[COLL].create_index("key", unique=True)
