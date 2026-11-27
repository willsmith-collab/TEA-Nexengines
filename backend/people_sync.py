"""Everyone with a login shows on the People board (owner, Nov 2026): a login with the Partner role and no Partners directory
record gets one, linked to the login. No new login is made. Runs at startup and whenever a login is added or edited."""
import uuid

from partner_engine.common import C as PC

SYS = {"id": "system", "name": "People sync", "email": None}


async def sync_partner_logins(db) -> int:
    from finance_engine.common import now  # noqa: PLC0415
    have = {(p.get("email") or "").strip().lower() async for p in db[PC["partners"]].find({}, {"_id": 0, "email": 1})}
    n = 0
    async for u in db.users.find({"role": "partner"}, {"_id": 0, "id": 1, "email": 1, "name": 1, "title": 1, "mobile_phone_number": 1, "status": 1, "created_at": 1}):
        email = (u.get("email") or "").strip().lower()
        if not email or email in have:
            continue
        parts = (u.get("name") or email.split("@")[0]).strip().split()
        ts, st = now(), "inactive" if u.get("status") == "disabled" else "active"
        doc = {"id": str(uuid.uuid4()), "first_name": parts[0], "last_name": " ".join(parts[1:]), "email": email, "phone": u.get("mobile_phone_number") or "",
               "type": "org_ambassador", "organization": "", "notes": u.get("title") or "", "status": st, "invite_sent_at": None, "last_login_at": None,
               "password_hash": None, "login_user_id": u["id"], "created_at": ts, "updated_at": ts, "created_by": SYS,
               "history": [{"at": ts, "actor": SYS, "from_status": None, "to_status": st, "note": "Added from their login (Users & Roles) so they show on the People board"}]}
        r = await db[PC["partners"]].update_one({"email": email}, {"$setOnInsert": doc}, upsert=True)
        have.add(email)
        n += 1 if r.upserted_id else 0
    return n


async def grant_new_actions(db) -> int:
    """One time (Nov 2026): actions that became checkboxes go to the people who could already do them, so nobody loses access."""
    if await db.sys_migrations.find_one({"key": "actions_nov2026"}):
        return 0
    n = 0
    async for u in db.users.find({"role": "staff"}, {"_id": 0, "id": 1, "card_access": 1, "staff_permissions": 1}):
        ca, perms = u.get("card_access") or {}, set(u.get("staff_permissions") or [])
        add = set()
        if "case_manager" in perms or ca.get("cap_re_checkin") == "edit" or ca.get("cap_00") == "edit":
            add.add("start_checkin_session")
        if ca.get("cap_re_checkin") == "edit":
            add.add("review_checkins")
        if add - perms:
            await db.users.update_one({"id": u["id"]}, {"$addToSet": {"staff_permissions": {"$each": sorted(add)}}})
            n += 1
    await db.sys_migrations.insert_one({"key": "actions_nov2026", "users": n})
    return n


async def grant_ssn_dob(db) -> int:
    """One time (Nov 2026): the 3 PMC leads, who could already see full SSNs, get the 'Date of birth, SSN & ID photo' checkbox."""
    from finance_engine.common import now  # noqa: PLC0415
    from sch_engine.comm import PMC_EMAILS, PMC_PARTNER_NAMES  # noqa: PLC0415
    if await db.sys_migrations.find_one({"key": "ssn_dob_nov2026"}):
        return 0
    r = await db.users.update_many({"email": {"$in": sorted(PMC_EMAILS)}, "role": {"$ne": "super_admin"}}, {"$addToSet": {"staff_permissions": "view_ssn_dob"}})
    n = r.modified_count
    async for p in db[PC["partners"]].find({}, {"_id": 0, "id": 1, "first_name": 1, "last_name": 1, "email": 1, "type": 1}):
        name = " ".join(f"{p.get('first_name', '')} {p.get('last_name', '')}".lower().split())
        if name in PMC_PARTNER_NAMES or (p.get("email") or "").lower() in PMC_EMAILS:
            await db[PC["permissions"]].update_one({"partner_id": p["id"], "key": "view_ssn_dob"}, {"$set": {"granted": True, "set_by": SYS, "set_at": now()}}, upsert=True)
            n += 1
    await db.sys_migrations.insert_one({"key": "ssn_dob_nov2026", "people": n})
    return n
