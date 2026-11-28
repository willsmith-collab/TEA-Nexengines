"""Custom roles (Super Admin): create a role with a title, give it permissions (and, for staff, which desktop cards they see), assign people.
Staff roles add to the user's permissions and decide which cards they see; partner roles replace the partner-type defaults."""
from datetime import datetime, timedelta, timezone
from typing import List, Literal, Optional
import re
import time

_RES_IDS = {"at": -1e9, "ids": []}
import uuid

from fastapi import APIRouter, Depends, Header, HTTPException
from pydantic import BaseModel

COLL = "sys_roles"


class RoleIn(BaseModel):
    title: str
    audience: Literal["staff", "partner"] = "staff"
    description: str = ""
    permissions: List[str] = []
    cards: Optional[List[str]] = None  # None = sees every card
    special_cards: List[str] = []  # Bank / Debt — only ever on when a super admin turns them on


class RolePatch(BaseModel):
    title: Optional[str] = None
    description: Optional[str] = None
    permissions: Optional[List[str]] = None
    cards: Optional[List[str]] = None
    all_cards: Optional[bool] = None
    special_cards: Optional[List[str]] = None


class AssignIn(BaseModel):
    member_ids: List[str]


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _catalog() -> dict:
    from partner_engine.common import PERMISSIONS  # noqa: PLC0415
    from resident_engine.access import STAFF_PERMS  # noqa: PLC0415
    return {"staff": STAFF_PERMS, "partner": PERMISSIONS}


async def apply_staff_role(db, user: dict) -> dict:
    """Merge the user's role into their effective permissions and visible cards (super admins always see everything)."""
    if user.get("role") == "partner_user" and user.get("resident_leader_id"):
        return await apply_leader_desk(db, user)
    if user.get("role") == "partner_user" and user.get("vendor_id"):
        return await apply_vendor_desk(db, user)
    if user.get("role") == "partner_user":
        return await apply_partner_desk(db, user)
    role = user.get("role_id") and await db[COLL].find_one({"id": user["role_id"], "audience": "staff"}, {"_id": 0})
    out = legacy_staff(user, role)
    if user.get("role") == "super_admin":
        return {**out, "visible_cards": None, "card_access": None}
    return {**out, **(await resolve_access(db, user, role, out.get("visible_cards"), set(out.get("staff_permissions") or [])))}


def legacy_staff(user: dict, role: Optional[dict]) -> dict:
    if not role:
        return {**user, "visible_cards": None}
    return {**user, "staff_permissions": sorted(set(user.get("staff_permissions") or [])),  # the Access Matrix is the one source: a role no longer adds switches live
            "role_title": role["title"], "visible_cards": None if user.get("role") == "super_admin" else role.get("cards")}


async def resolve_access(db, user: dict, role: Optional[dict], legacy_visible, perms: set, partner: bool = False) -> dict:
    """A person's own card_access beats their role's default, which beats the legacy visible-cards rule."""
    import card_access as ca  # noqa: PLC0415
    access = user.get("card_access")
    if access is None and role and role.get("card_access") is not None:
        access = role["card_access"]
    if access is None:
        access = ca.derive(legacy_visible, perms, [c["id"] for c in await ca.all_cards(db)], partner)
    if partner:
        access = {c: v for c, v in access.items() if c not in ca.SA_ONLY}
    access = {**access, **{c: "edit" for c in (role or {}).get("special_cards") or [] if c in ca.GRANT_ONLY}}
    if "cap_sch_01" in access and "cap_sch_05" not in access:  # Communications rides with the Calendar (cards are members-only anyway)
        access["cap_sch_05"] = "view"
    if "pmc" in perms:  # PMC are never read-only: every card they can open is Edit
        access = {c: "edit" for c in access}
    return {"card_access": access, "visible_cards": sorted(access)}


async def partner_role_defaults(db, partner: dict) -> Optional[set]:
    role = partner.get("role_id") and await db[COLL].find_one({"id": partner["role_id"], "audience": "partner"}, {"_id": 0, "permissions": 1})
    return set(role["permissions"]) if role else None


def build(db, require_sa) -> APIRouter:
    r = APIRouter(prefix="/roles", tags=["roles"], dependencies=[Depends(require_sa)])
    members_coll = {"staff": "users", "partner": "par_partners"}

    def _check(audience: str, perms: List[str]) -> None:
        bad = [p for p in perms if p not in _catalog()[audience]]
        if bad:
            raise HTTPException(status_code=422, detail=f"Unknown permission(s): {', '.join(bad)}")

    def _check_special(cards: Optional[List[str]]) -> None:
        import card_access as ca  # noqa: PLC0415
        if cards and any(c not in ca.GRANT_ONLY for c in cards):
            raise HTTPException(status_code=422, detail="Unknown Bank / Debt card")

    async def _get(rid: str) -> dict:
        role = await db[COLL].find_one({"id": rid}, {"_id": 0})
        if not role:
            raise HTTPException(status_code=404, detail="Role not found")
        return role

    async def _people(audience: str) -> list:
        if audience == "staff":
            return [{"id": u["id"], "name": u.get("name") or u["email"], "email": u["email"], "role_id": u.get("role_id"), "is_super_admin": u.get("role") == "super_admin"}
                    async for u in db.users.find({"status": {"$ne": "disabled"}, "role": {"$ne": "partner_user"}}, {"_id": 0, "id": 1, "name": 1, "email": 1, "role_id": 1, "role": 1})]
        return [{"id": p["id"], "name": f"{p.get('first_name', '')} {p.get('last_name', '')}".strip(), "email": p.get("email"), "role_id": p.get("role_id"), "type": p.get("type")}
                async for p in db.par_partners.find({"status": {"$ne": "voided"}}, {"_id": 0, "id": 1, "first_name": 1, "last_name": 1, "email": 1, "role_id": 1, "type": 1})]

    @r.get("")
    async def list_roles():
        sch = await db.nex_os_schema.find_one({}, {"_id": 0, "capabilities_template": 1}) or {}
        cards = [{"id": c["id"], "label": c.get("title") or c.get("label") or c["id"], "vertical_id": c.get("vertical_id")} for c in sch.get("capabilities_template") or []]
        import card_access as ca  # noqa: PLC0415
        return {"roles": await db[COLL].find({}, {"_id": 0}).sort("created_at", 1).to_list(200), "catalog": _catalog(), "cards": cards,
                "special_cards": [{"id": k, "label": v, "sections": ca.CARD_SECTIONS[k]} for k, v in ca.GRANT_ONLY.items()],
                "people": {"staff": await _people("staff"), "partner": await _people("partner")}}

    @r.post("", status_code=201)
    async def create_role(body: RoleIn, user=Depends(require_sa)):
        title = body.title.strip()
        if not title:
            raise HTTPException(status_code=422, detail="Give the role a title")
        if await db[COLL].find_one({"title": {"$regex": f"^{re.escape(title)}$", "$options": "i"}, "audience": body.audience}):
            raise HTTPException(status_code=409, detail="A role with that title already exists")
        _check(body.audience, body.permissions)
        _check_special(body.special_cards)
        doc = {"id": str(uuid.uuid4()), **body.model_dump(), "title": title, "cards": body.cards if body.audience == "staff" or body.cards is not None else list(DEFAULT_PARTNER_CARDS),
               "created_by": {"id": user.get("id"), "name": user.get("name")}, "created_at": _now(), "updated_at": _now()}
        await db[COLL].insert_one(dict(doc))
        return doc

    @r.patch("/{rid}")
    async def edit_role(rid: str, body: RolePatch):
        role = await _get(rid)
        upd = body.model_dump(exclude_none=True, exclude={"all_cards"})
        if "permissions" in upd:
            _check(role["audience"], upd["permissions"])
        _check_special(upd.get("special_cards"))
        if body.all_cards:
            upd["cards"] = None
        if "title" in upd:
            upd["title"] = upd["title"].strip()
            if not upd["title"]:
                raise HTTPException(status_code=422, detail="Give the role a title")
            if await db[COLL].find_one({"id": {"$ne": rid}, "audience": role["audience"], "title": {"$regex": f"^{re.escape(upd['title'])}$", "$options": "i"}}):
                raise HTTPException(status_code=409, detail="A role with that title already exists")
        await db[COLL].update_one({"id": rid}, {"$set": {**upd, "updated_at": _now()}})
        return await _get(rid)

    @r.delete("/{rid}")
    async def delete_role(rid: str):
        role = await _get(rid)
        await db[members_coll[role["audience"]]].update_many({"role_id": rid}, {"$unset": {"role_id": ""}})
        await db[COLL].delete_one({"id": rid})
        return {"ok": True}

    @r.post("/{rid}/assign")
    async def assign(rid: str, body: AssignIn):
        role = await _get(rid)
        res = await db[members_coll[role["audience"]]].update_many({"id": {"$in": body.member_ids}}, {"$set": {"role_id": rid}})
        desk = body.member_ids if role["audience"] == "staff" else [f"par-{m}" for m in body.member_ids]
        fill = role.get("card_access") if role.get("card_access") is not None else {c: "view" for c in role.get("cards") or []}
        if role["audience"] == "staff":  # quick-fill: the role's cards and switches are copied into each person's Access Matrix
            await db.users.update_many({"id": {"$in": desk}}, {"$set": {"card_access": fill, "visible_cards": sorted(fill), "staff_permissions": sorted(role.get("permissions") or [])},
                                                              "$unset": {"cards_pending": ""}})
        else:
            await db.users.update_many({"id": {"$in": desk}}, {"$set": {"card_access": fill, "visible_cards": sorted(fill)}, "$unset": {"cards_pending": ""}})
        return {"assigned": res.modified_count}

    @r.post("/{rid}/unassign")
    async def unassign(rid: str, body: AssignIn):
        role = await _get(rid)
        res = await db[members_coll[role["audience"]]].update_many({"id": {"$in": body.member_ids}, "role_id": rid}, {"$unset": {"role_id": ""}})
        return {"removed": res.modified_count}

    return r


async def seed_leadership(db) -> None:
    """Starting point the owner asked for: a 'Leadership' staff role (edit or delete it on the Roles board)."""
    if await db[COLL].find_one({"title": {"$regex": "^leadership$", "$options": "i"}, "audience": "staff"}) or await db.sys_migrations.find_one({"key": "seed_leadership_v1"}):
        return
    await db.sys_migrations.insert_one({"key": "seed_leadership_v1", "at": _now()})
    await db[COLL].insert_one({"id": str(uuid.uuid4()), "title": "Leadership", "audience": "staff", "description": "Above staff — higher permissions",
                               "permissions": sorted(_catalog()["staff"]), "cards": None, "created_by": {"id": None, "name": "System"},
                               "created_at": _now(), "updated_at": _now()})


PARTNER_BLOCKED = ("/api/console", "/api/cv/admin", "/api/admin", "/api/roles", "/api/people", "/api/re/sa/", "/api/re/mistakes", "/api/fin",
                   "/api/lp/admin", "/api/problems", "/api/re/intake", "/api/re/properties", "/api/sch/audit")
PMC_PARTNER_BLOCKED = ("/api/console", "/api/cv/admin", "/api/roles", "/api/re/sa/")
PARTNER_READ_OK = ("/api/admin/ops/cards", "/api/admin/ops/layout", "/api/admin/ops/forms", "/api/admin/ops/counters")
LEADER_FIN_READ = ("/api/fin/residents/", "/api/fin/paychecks", "/api/fin/expected-paychecks", "/api/fin/savings/requests")
UUID = re.compile(r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$")


async def partner_resident_ok(db, request, user: dict) -> bool:
    """Any resident id in the path or query must be one of the partner's assigned residents; partners can't create residents."""
    if request.method == "POST" and request.url.path.rstrip("/") == "/api/re/residents":
        return user.get("partner_type") == "resident_leader" and (user.get("card_access") or {}).get("cap_re_intake") == "edit"  # leaders with Edit on Intake add residents
    allowed = set(user.get("allowed_resident_ids") or [])
    cand = [s for s in request.url.path.split("/") if UUID.match(s)] + [v for k, v in request.query_params.items() if "resident" in k and UUID.match(v or "")]
    if request.method in ("POST", "PUT", "PATCH", "DELETE") and "json" in (request.headers.get("content-type") or ""):
        try:
            body = await request.json()
        except ValueError:
            body = None
        if isinstance(body, dict):
            for k, v in body.items():
                if "resident" in k:
                    cand += [x for x in (v if isinstance(v, list) else [v]) if isinstance(x, str) and UUID.match(x)]
    cand = [c for c in cand if c not in allowed]
    if not cand:
        return True
    db = getattr(db, "_raw", db)  # security gate: read unfiltered so test residents' ids/records are still recognised and blocked
    if await db.re_residents.count_documents({"id": {"$in": cand}}):
        return False
    # A record id (case note, document, intake, session…): it must belong to one of the partner's residents.
    for coll in RESIDENT_RECORDS:
        async for d in db[coll].find({"id": {"$in": cand}}, {"_id": 0, "resident_id": 1, "resident_ids": 1}):
            rids = [d.get("resident_id")] if d.get("resident_id") else d.get("resident_ids") or []
            if any(r not in allowed for r in rids):
                return False
    return True


RESIDENT_RECORDS = ("re_case_notes", "re_documents", "re_intake", "re_checkins", "re_check_ins", "re_weekly_checkins", "re_touchpoint_sessions", "re_incidents",
                    "re_memos", "re_homework_tasks", "re_conduct_ledger", "re_room_assignments", "fin_paychecks", "fin_transactions", "doc_assignments")


def partner_path_ok(path: str, user: dict, method: str = "GET") -> bool:
    """Partners on the desk can't reach admin/money APIs — money only if the SA gave them a Finance card."""
    if method == "GET" and path.startswith(PARTNER_READ_OK):
        return True
    if user.get("partner_type") == "resident_leader" and path.startswith(("/api/re/intake", "/api/re/properties")):
        return True  # Resident Leaders work these like staff; the card matrix decides
    if user.get("partner_type") == "pmc_lead" and not path.startswith(PMC_PARTNER_BLOCKED):
        return True  # PMC partners work every board they hold like PMC staff; the card matrix decides
    if user.get("partner_type") == "resident_leader" and method == "GET" and path.startswith(LEADER_FIN_READ):
        return True  # a resident's money, read-only, the same way staff see it from the Resident card
    cards = user.get("visible_cards")
    if path.startswith("/api/fin") and (cards is None or any(c.startswith("cap_fin") or c.startswith("sys_admin_finance_") for c in cards)):
        return True
    return not path.startswith(PARTNER_BLOCKED)


DEFAULT_PARTNER_CARDS = ["cap_00", "cap_sch_01", "cap_sch_05", "cap_doc_center", "cap_re_intake", "cap_par_06"]  # Campus Resident, Calendar, Documents, Intake (referral questionnaire), Partner Memos


async def vendor_desk_user(db, vendor: dict) -> dict:
    """The TEA-desktop account behind a Contract Vendor (partner-level restrictions; only the platform cards a super admin granted)."""
    uid = f"cv-{vendor['id']}"
    await db.users.update_one({"id": uid}, {"$set": {"email": f"{vendor['id']}@vendor.desk", "name": vendor.get("name") or vendor.get("company") or "Contract Vendor",
                                                    "role": "partner_user", "vendor_id": vendor["id"], "partner_id": None,
                                                    "status": "active" if vendor.get("status") == "active" else "disabled"},
                                           "$setOnInsert": {"created_at": _now(), "password_hash": None, "staff_permissions": []}}, upsert=True)
    return await db.users.find_one({"id": uid}, {"_id": 0, "password_hash": 0})


def vendor_access(user: dict) -> dict:
    import card_access as ca  # noqa: PLC0415
    return {c: lv for c, lv in (user.get("card_access") or {}).items() if c not in ca.SA_ONLY}


async def apply_vendor_desk(db, user: dict) -> dict:
    v = await db.cv_vendors.find_one({"id": user.get("vendor_id")}, {"_id": 0, "status": 1, "name": 1, "company": 1, "resident_ids": 1})
    if not v or v.get("status") != "active":
        raise HTTPException(status_code=401, detail="Your vendor account is not active")
    access = vendor_access(user)
    return {**user, "staff_permissions": [], "partner_permissions": [], "allowed_resident_ids": v.get("resident_ids") or [], "role_title": "Contract Vendor",
            "partner_name": v.get("company") or v.get("name"), "partner_type": "contract_vendor", "card_access": access, "visible_cards": sorted(access)}


async def leader_desk_user(db, res: dict) -> dict:
    """The TEA-desktop account behind a Resident Leader — same phone + PIN as their resident sign-in; only the cards a super admin granted."""
    uid = f"rl-{res['id']}"
    name = f"{res.get('preferred_name') or res.get('first_name', '')} {res.get('last_name', '')}".strip() or "Resident Leader"
    on = res.get("status") == "active" and bool(res.get("resident_leader"))
    await db.users.update_one({"id": uid}, {"$set": {"email": f"{res['id']}@leader.desk", "name": name, "role": "partner_user", "resident_leader_id": res["id"],
                                                    "partner_id": None, "status": "active" if on else "disabled"},
                                           "$setOnInsert": {"created_at": _now(), "password_hash": None, "staff_permissions": []}}, upsert=True)
    return await db.users.find_one({"id": uid}, {"_id": 0, "password_hash": 0})


async def leader_login_extra(db, res: dict, make_token) -> dict:
    """On a resident's PIN sign-in: a Resident Leader also gets a desk token and lands on the desktop."""
    if not res.get("resident_leader") or res.get("status") != "active":
        return {}
    u = await leader_desk_user(db, res)
    return {"desk_token": make_token(u["id"], u["email"])}


async def apply_leader_desk(db, user: dict) -> dict:
    rid = user.get("resident_leader_id")
    res = await db.re_residents.find_one({"id": rid}, {"_id": 0, "status": 1, "resident_leader": 1, "first_name": 1, "last_name": 1, "preferred_name": 1})
    if not res or res.get("status") != "active" or not res.get("resident_leader"):
        raise HTTPException(status_code=401, detail="Your Resident Leader access is not active")
    access = {**vendor_access(user)}
    access.setdefault("cap_sch_05", "view")  # Resident Leaders always see Communications (only the cards they're put on)
    now = time.monotonic()
    if now - _RES_IDS["at"] > 60:  # every resident id, refreshed each minute (not on every request)
        _RES_IDS.update(at=now, ids=[x["id"] async for x in db.re_residents.find({}, {"_id": 0, "id": 1})])
    others = [i for i in _RES_IDS["ids"] if i != rid]  # every resident except themselves
    fresh = (datetime.now(timezone.utc) - timedelta(minutes=3)).isoformat()  # just-added residents, before the minute cache refreshes (any worker)
    others += [x["id"] async for x in db.re_residents.find({"created_at": {"$gte": fresh}, "id": {"$ne": rid}}, {"_id": 0, "id": 1}) if x["id"] not in set(others)]
    import card_access as ca  # noqa: PLC0415
    # Same as staff: a granted resident card works like a case manager's (reads on See; writes still need Edit on the card)
    perms = ["case_manager"] if set(access) & set(ca.STAFF_PERM_CARDS["case_manager"]) else []
    if access.get("cap_re_intake") == "edit":  # completing intakes needs the whole form, Health & Legal included
        perms.append("view_resident_phi")
    return {**user, "staff_permissions": perms, "partner_permissions": [], "allowed_resident_ids": others, "role_title": "Resident Leader",
            "partner_name": user.get("name"), "partner_type": "resident_leader", "card_access": access, "visible_cards": sorted(access)}


async def partner_desk_user(db, partner: dict) -> dict:
    """The TEA-desktop account behind a partner sign-in (no password of its own; only reachable via partner login)."""
    uid = f"par-{partner['id']}"
    await db.users.update_one({"id": uid}, {"$set": {"email": f"{partner['id']}@partner.desk", "name": f"{partner['first_name']} {partner['last_name']}".strip(),
                                                    "role": "partner_user", "partner_id": partner["id"], "status": "active"},
                                           "$setOnInsert": {"created_at": _now(), "password_hash": None, "staff_permissions": []}}, upsert=True)
    return await db.users.find_one({"id": uid}, {"_id": 0, "password_hash": 0})


async def apply_partner_desk(db, user: dict) -> dict:
    """Partner on the TEA desktop: cards = partner role's cards (or the defaults) + extra cards the SA added for them;
    residents = only the ones assigned to them; permissions map to read/work on those residents."""
    from partner_engine.common import effective_permissions  # noqa: PLC0415
    p = await db.par_partners.find_one({"id": user.get("partner_id")}, {"_id": 0})
    if not p or p.get("status") != "active":
        raise HTTPException(status_code=401, detail="Your partner account is not active")
    if p.get("desk_login") is False:
        raise HTTPException(status_code=401, detail="Partner sign-in is turned off for this person — use the staff sign-in")
    granted = {k for k, v in (await effective_permissions(db, p)).items() if v["granted"]}
    role = p.get("role_id") and await db[COLL].find_one({"id": p["role_id"], "audience": "partner"}, {"_id": 0})
    base = (role.get("cards") if role and role.get("cards") is not None else None) if role else DEFAULT_PARTNER_CARDS
    cards = None if base is None and role else sorted(set(base or []) | set(p.get("extra_cards") or []))
    pmc = p.get("type") == "pmc_lead"
    perms = [*(["case_manager"] if "view_resident_profile" in granted else []), *(["view_resident_phi"] if "view_resident_phi" in granted else []), *(["view_ssn_dob"] if "view_ssn_dob" in granted else []), *(["pmc"] if pmc else [])]
    allowed = None if "access_all_residents" in granted else await db.par_assignments.distinct("resident_id", {"partner_id": p["id"], "status": "active"})
    out = {**user, "staff_permissions": perms, "partner_permissions": sorted(granted), "visible_cards": cards,
           "allowed_resident_ids": allowed, "role_title": role["title"] if role else "Partner", "role_id": p.get("role_id"),
           "partner_name": f"{p.get('first_name', '')} {p.get('last_name', '')}".strip(), "partner_type": p.get("type")}
    res = {**out, **(await resolve_access(db, user, role, cards, granted | ({"pmc"} if pmc else set()), partner=True))}
    if isinstance(res.get("visible_cards"), list) and "cap_par_05" not in res["visible_cards"] and not user.get("cards_pending"):  # every partner can open Program Stats (Forecast Report)
        res["visible_cards"] = sorted([*res["visible_cards"], "cap_par_05"])
        res["card_access"] = {**(res.get("card_access") or {}), "cap_par_05": "edit" if pmc else "view"}
    return res
class CardsIn(BaseModel):
    cards: List[str]


def build_desk(db, create_access_token, user_public, require_sa) -> APIRouter:
    r = APIRouter(tags=["partner-desk"])

    @r.post("/auth/partner-desk")
    async def partner_desk(authorization: Optional[str] = Header(None)):
        """Swap a partner sign-in for a TEA desktop session."""
        import jwt  # noqa: PLC0415
        import os  # noqa: PLC0415
        try:
            payload = jwt.decode((authorization or "")[7:], os.environ["JWT_SECRET"], algorithms=["HS256"])
        except jwt.InvalidTokenError:
            raise HTTPException(status_code=401, detail="Sign in again")
        if payload.get("type") != "partner_access":
            raise HTTPException(status_code=401, detail="Sign in again")
        p = await db.par_partners.find_one({"id": payload["sub"]}, {"_id": 0})
        if not p or p.get("status") != "active":
            raise HTTPException(status_code=403, detail="Your partner account is not active")
        u = await partner_desk_user(db, p)
        return {"token": create_access_token(u["id"], u["email"]), "user": user_public(await apply_partner_desk(db, u))}

    @r.patch("/roles/partners/{pid}/cards", dependencies=[Depends(require_sa)])
    async def partner_extra_cards(pid: str, body: CardsIn):
        res = await db.par_partners.update_one({"id": pid}, {"$set": {"extra_cards": sorted(set(body.cards))}})
        if not res.matched_count:
            raise HTTPException(status_code=404, detail="Partner not found")
        return {"extra_cards": sorted(set(body.cards))}

    return r
