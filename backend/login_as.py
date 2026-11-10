"""Super admin "Login As": a full, acting session as a partner or contract vendor, opened in its own tab.
Every change made in it is audited as done by the super admin as that person. Ends only when the super admin clicks Exit."""
import uuid
from datetime import datetime, timedelta, timezone
from typing import Literal, Optional

from fastapi import APIRouter, Depends, Header, HTTPException, Request

SESS = "sys_login_as"
WRITE = ("POST", "PUT", "PATCH", "DELETE")


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


async def active(db, sid: Optional[str]) -> dict:
    s = await db[SESS].find_one({"id": sid, "ended_at": None}, {"_id": 0}) if sid else None
    if not s:
        raise HTTPException(status_code=401, detail="This Login As session has ended")
    return s


def tag(request: Optional[Request], s: dict) -> None:
    if request is not None:
        request.state.login_as = s


async def audit_write(db, request: Request, status: int) -> None:
    s = getattr(request.state, "login_as", None)
    if not s or request.method not in WRITE or request.url.path.endswith("/login-as/exit"):
        return
    await db.sys_console_audit.insert_one({"id": str(uuid.uuid4()), "at": _now(), "actor": s["by"], "target_kind": s["kind"], "target_id": s["target_id"],
                                           "target_label": s["target_label"], "action": "login_as_action",
                                           "summary": f"Done by {s['by'].get('name') or s['by'].get('email')} as {s['target_label']}",
                                           "changes": {"method": request.method, "path": request.url.path, "status": status, "session_id": s["id"]}})


def build(db, get_user) -> APIRouter:
    r = APIRouter(prefix="/access/login-as", tags=["login-as"])

    @r.post("/{kind}/{pid}")
    async def start(kind: Literal["partner", "contract_vendor", "leader"], pid: str, user=Depends(get_user)):
        from access_matrix import _who, leader_target, partner_desk_user  # noqa: PLC0415
        if user.get("role") != "super_admin" or user.get("preview_by") or user.get("login_as_by"):
            raise HTTPException(status_code=403, detail="Only a super admin can use Login As")
        sid, who = str(uuid.uuid4()), _who(user)
        if kind == "leader":
            u, label = await leader_target(db, pid)
            target = u["id"]
        elif kind == "partner":
            p = await db.par_partners.find_one({"id": pid}, {"_id": 0, "pin_hash": 0})
            if not p:
                raise HTTPException(status_code=404, detail="Partner not found")
            if p.get("status") != "active" or p.get("desk_login") is False:
                raise HTTPException(status_code=422, detail="This partner can't sign in to the desk right now")
            u = await partner_desk_user(db, p)
            if u.get("status") == "disabled" or u.get("role") == "super_admin":
                raise HTTPException(status_code=422, detail="This account can't be signed into")
            label, target = f"{p.get('first_name', '')} {p.get('last_name', '')}".strip(), u["id"]
        else:
            from vendor_portal import SESS as CV_SESS, V, _hash  # noqa: PLC0415
            import secrets  # noqa: PLC0415
            v = await db[V].find_one({"id": pid}, {"_id": 0, "pin_hash": 0})
            if not v:
                raise HTTPException(status_code=404, detail="Vendor not found")
            if v.get("status") != "active":
                raise HTTPException(status_code=422, detail="This vendor account isn't active")
            label, target = v.get("name") or v.get("company") or "Vendor", v["id"]
        doc = {"id": sid, "kind": kind, "target_id": target, "account_id": pid, "target_label": label, "by": who, "started_at": _now(), "ended_at": None}
        await db[SESS].insert_one(dict(doc))
        if kind != "contract_vendor":
            from server import create_access_token  # noqa: PLC0415
            token = create_access_token(u["id"], u["email"], extra={"las": sid}, ttl=timedelta(days=3650))
        else:
            token = f"cv_{secrets.token_urlsafe(32)}"
            await db[CV_SESS].insert_one({"id": str(uuid.uuid4()), "vendor_id": pid, "token_hash": _hash(token), "created_at": _now(), "revoked_at": None, "login_as": sid})
        await db.sys_console_audit.insert_one({"id": str(uuid.uuid4()), "at": _now(), "actor": who, "target_kind": kind, "target_id": pid, "target_label": label,
                                               "action": "login_as_start", "changes": {"session_id": sid}})
        return {"token": token, "name": label, "kind": kind}

    @r.post("/exit")
    async def stop(authorization: str = Header("")):
        """Called from the Login As tab with its own token; ends the session for good."""
        import jwt  # noqa: PLC0415
        from server import JWT_ALGO, JWT_SECRET  # noqa: PLC0415
        token = authorization.split(" ", 1)[1] if authorization.lower().startswith("bearer ") else ""
        sid = None
        if token.startswith("cv_"):
            from vendor_portal import SESS as CV_SESS, _hash  # noqa: PLC0415
            cs = await db[CV_SESS].find_one({"token_hash": _hash(token)}, {"_id": 0, "login_as": 1})
            sid = (cs or {}).get("login_as")
            if sid:
                await db[CV_SESS].update_one({"token_hash": _hash(token)}, {"$set": {"revoked_at": _now()}})
        elif token:
            try:
                sid = jwt.decode(token, JWT_SECRET, algorithms=[JWT_ALGO]).get("las")
            except jwt.InvalidTokenError:
                sid = None
        s = await db[SESS].find_one_and_update({"id": sid, "ended_at": None}, {"$set": {"ended_at": _now()}}) if sid else None
        if s:
            await db.sys_console_audit.insert_one({"id": str(uuid.uuid4()), "at": _now(), "actor": s["by"], "target_kind": s["kind"], "target_id": s["account_id"],
                                                   "target_label": s["target_label"], "action": "login_as_exit", "changes": {"session_id": sid}})
        return {"ok": True}

    return r


async def startup(db) -> None:
    await db[SESS].create_index("id", unique=True)
