"""Memo Board: staff memos to one resident, shown in the resident portal where the resident can reply. Optional SMS alert."""
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from . import memo_draft as ai
from .access import has, resident_for
from .common import C, actor, decrypt, new_id, now
from .portal import acting_staff, resident_for_token

TEST_EMAILS = {"qa.sa@theexchangealliance.org"}


class MemoIn(BaseModel):
    resident_id: str
    subject: str = Field(..., min_length=1, max_length=200)
    body: str = Field(..., min_length=1, max_length=5000)
    send_text: bool = True


class ResidentMemoIn(BaseModel):
    staff_id: str
    subject: str = Field(..., min_length=1, max_length=200)
    body: str = Field(..., min_length=1, max_length=5000)


class ReplyIn(BaseModel):
    body: str = Field(..., min_length=1, max_length=5000)


class StaffReplyIn(ReplyIn):
    ai_assisted: bool = False


class ArchiveIn(BaseModel):
    reason: str


def _staff_last(m: dict) -> str:
    """Latest moment staff wrote on this memo (the memo itself if staff started it, or a staff reply)."""
    ats = [m["created_at"]] if m.get("from_kind", "staff") in ("staff", "vendor") else []
    return max(ats + [x["at"] for x in m.get("replies") or [] if x.get("by_kind") in ("staff", "vendor")], default="")


def _res_last(m: dict) -> str:
    ats = [m["created_at"]] if m.get("from_kind") == "resident" else []
    return max(ats + [x["at"] for x in m.get("replies") or [] if x.get("by_kind") == "resident"], default="")


def resident_unread(m: dict) -> bool:
    last = _staff_last(m)
    return bool(last) and last > max(m.get("resident_seen_at") or "", m.get("tracked_from") or "")


def staff_unread(m: dict, uid: str) -> bool:
    mine = (m.get("to_staff") or {}).get("id") == uid or (m.get("author") or {}).get("id") == uid
    last = _res_last(m)
    return mine and bool(last) and last > max((m.get("staff_seen") or {}).get(uid) or "", m.get("tracked_from") or "")


def _clean(m: dict) -> dict:
    return {k: v for k, v in m.items() if k != "_id"}


def portal_reply(res: dict, text: str) -> dict:
    """A reply posted from the resident portal — recorded as the staff member when staff are working inside it."""
    name = res.get("preferred_name") or res.get("first_name")
    staff = acting_staff()
    author = {"id": staff.get("id"), "name": f"{staff.get('name')} (staff, for {name})", "on_behalf_of": {"id": res["id"], "name": name}} if staff else {"id": res["id"], "name": name}
    return {"id": new_id(), "at": now(), "by_kind": "staff" if staff else "resident", "author": author, "body": text.strip()}


_reply_from_portal = portal_reply
_HOOKS = {}


async def notify_staff_of_reply(m: dict, res: dict, rep: dict) -> None:
    """Text the staff member on a memo thread when the resident (not staff viewing-as) replies."""
    if rep["by_kind"] == "resident" and m.get("vendor") and _HOOKS.get("text_vendor"):
        name = res.get("preferred_name") or res.get("first_name") or "Your worker"
        await _HOOKS["text_vendor"](m["vendor"]["id"], f"TEA: {name} replied to \"{m['subject'][:60]}\" · open your Contract Vendor portal to read it.")
        return
    if rep["by_kind"] == "resident" and _HOOKS.get("text_staff"):
        staff_id = (m.get("to_staff") or {}).get("id") or (m.get("author") or {}).get("id")
        name = res.get("preferred_name") or res.get("first_name") or "A resident"
        await _HOOKS["text_staff"](staff_id, f"TEA: {name} replied to \"{m['subject'][:60]}\" · open their Memo Board to read it.")


def build(db, get_user, send_sms=None) -> APIRouter:
    r = APIRouter(prefix="/re", tags=["resident-engine"])
    M = db[C["memos"]]

    async def _get(mid: str) -> dict:
        m = await M.find_one({"id": mid}, {"_id": 0})
        if not m:
            raise HTTPException(status_code=404, detail="Memo not found")
        return m

    async def _text(res: dict, subject: str) -> dict:
        phone = decrypt(res.get("mobile_phone_enc") or "") if res.get("mobile_phone_enc") else None
        if not phone:
            return {"status": "no_phone"}
        if not send_sms:
            return {"status": "sms_not_configured"}
        try:
            out = await send_sms(phone, f"TEA memo: {subject[:80]} · open your resident portal to read and reply.", res["id"])
            return {"status": (out or {}).get("status", "sent") if isinstance(out, dict) else "sent"}
        except Exception as e:  # noqa: BLE001
            return {"status": "error", "error": str(e)[:200]}

    async def _text_staff(staff_id, msg: str) -> dict:
        u = await db.users.find_one({"id": staff_id}, {"_id": 0, "mobile_phone_number": 1}) if staff_id else None
        phone = (u or {}).get("mobile_phone_number")
        if not phone:
            return {"status": "no_phone"}
        if not send_sms:
            return {"status": "sms_not_configured"}
        try:
            out = await send_sms(phone, msg[:300], staff_id)
            return {"status": (out or {}).get("status", "sent") if isinstance(out, dict) else "sent"}
        except Exception as e:  # noqa: BLE001
            return {"status": "error", "error": str(e)[:200]}

    _HOOKS["text_staff"] = _text_staff

    async def _backfill():
        """Memos from before read-tracking count as read, so only new memos and replies lock or alert."""
        await M.update_many({"tracked_from": {"$exists": False}}, {"$set": {"tracked_from": now()}})
    import asyncio  # noqa: PLC0415
    asyncio.get_event_loop().create_task(_backfill())

    async def _seen_by_staff(uid: str, flt: dict) -> None:
        await M.update_many({**flt, "$or": [{"to_staff.id": uid}, {"author.id": uid}]}, {"$set": {f"staff_seen.{uid}": now()}})

    @r.get("/memos/unread-count")
    async def staff_unread_count(user=Depends(get_user)):
        uid = user.get("id")
        rows = [m async for m in M.find({"status": "open", "$or": [{"to_staff.id": uid}, {"author.id": uid}]}, {"_id": 0, "sms": 0}) if staff_unread(m, uid)]
        by = {}
        for m in rows:
            by[m["resident_id"]] = by.get(m["resident_id"], 0) + 1
        names = {x["id"]: f"{x.get('preferred_name') or x.get('first_name', '')} {x.get('last_name', '')}".strip()
                 async for x in db[C["residents"]].find({"id": {"$in": list(by)}}, {"_id": 0, "id": 1, "first_name": 1, "last_name": 1, "preferred_name": 1})}
        return {"unread": len(rows), "residents": [{"resident_id": k, "name": names.get(k), "count": v} for k, v in by.items()]}

    @r.get("/portal/memos/unread")
    async def portal_unread(token: str):
        res = await resident_for_token(db, token)
        if acting_staff():
            return {"memos": [], "staff_view": True}
        rows = await M.find({"resident_id": res["id"], "status": "open"}, {"_id": 0, "sms": 0, "author.email": 0}).sort("created_at", 1).to_list(100)
        return {"memos": [m for m in rows if resident_unread(m)], "staff_view": False}

    @r.post("/portal/memos/{mid}/confirm")
    async def portal_confirm(mid: str, token: str):
        res = await resident_for_token(db, token)
        m = await _get(mid)
        if m["resident_id"] != res["id"]:
            raise HTTPException(status_code=404, detail="Memo not found")
        if not acting_staff():
            await M.update_one({"id": mid}, {"$set": {"resident_seen_at": now()}})
        return {"ok": True}

    @r.get("/memos")
    async def list_memos(resident_id: str, include_archived: bool = False, user=Depends(get_user)):
        await resident_for(db, user, resident_id)
        flt = {"resident_id": resident_id, **({} if include_archived else {"status": "open"})}
        await _seen_by_staff(user.get("id"), {"resident_id": resident_id})
        return {"memos": await M.find(flt, {"_id": 0}).sort("created_at", -1).to_list(500)}

    @r.post("/memos", status_code=201)
    async def post_memo(body: MemoIn, user=Depends(get_user)):
        res = await resident_for(db, user, body.resident_id)
        doc = {"id": new_id(), "resident_id": body.resident_id, "subject": body.subject.strip(), "body": body.body.strip(),
               "author": actor(user), "status": "open", "replies": [], "created_at": now(), "last_reply_at": None, "tracked_from": ""}
        doc["sms"] = await _text(res, doc["subject"]) if body.send_text else {"status": "not_requested"}
        await M.insert_one(dict(doc))
        return _clean(doc)

    async def _sms_check(res: dict) -> dict:
        """Can this resident get a memo text right now? Read-only."""
        from sms_engine import SmsNotificationEngine  # noqa: PLC0415
        from sms_panel import PREFS, normalize_e164  # noqa: PLC0415
        eng = SmsNotificationEngine(db)
        if not send_sms or not eng.enabled or not eng.has_credentials():
            return {"available": False, "reason": "Texting isn't set up yet"}
        phone = decrypt(res.get("mobile_phone_enc") or "") if res.get("mobile_phone_enc") else None
        if not phone:
            return {"available": False, "reason": "No mobile number on file"}
        pref = await db[PREFS].find_one({"phone": normalize_e164(phone) or phone}, {"_id": 0, "opted_out": 1, "sms_on": 1})
        if pref and pref.get("opted_out"):
            return {"available": False, "reason": "Resident opted out of texts (replied STOP)"}
        if pref and pref.get("sms_on") is False:
            return {"available": False, "reason": "Texting is switched off for this resident"}
        return {"available": True, "reason": ""}

    @r.get("/memos/compose-info")
    async def compose_info(resident_id: str, user=Depends(get_user)):
        res = await resident_for(db, user, resident_id)
        return {"first_name": res.get("preferred_name") or res.get("first_name") or "", "signature": ai.signature(user),
                "can_draft": has(user, "memo_ai_draft"), "sms": await _sms_check(res)}

    @r.post("/memos/{mid}/draft")
    async def ai_draft(mid: str, user=Depends(get_user)):
        m = await _get(mid)
        res = await resident_for(db, user, m["resident_id"])
        if not has(user, "memo_ai_draft"):
            raise HTTPException(status_code=403, detail="You don't have memo drafting permission")
        if m["status"] != "open":
            raise HTTPException(status_code=409, detail="Memo is archived")
        if ai.is_crisis(m):
            await ai.audit(db, user, "memo_ai_draft_blocked", m, {"reason": "crisis_keywords"})
            return {"needs_person": True, "draft": ""}
        text = await ai.draft(m, await ai.snapshot(db, res), ai.signature(user))
        if ai.NEEDS in text:
            await ai.audit(db, user, "memo_ai_draft_blocked", m, {"reason": "model_flagged"})
            return {"needs_person": True, "draft": ""}
        await ai.audit(db, user, "memo_ai_draft", m, {"draft_chars": len(text), "has_placeholder": bool(ai.PLACEHOLDER.search(text))})
        return {"needs_person": False, "draft": text}

    @r.post("/memos/{mid}/replies", status_code=201)
    async def staff_reply(mid: str, body: StaffReplyIn, user=Depends(get_user)):
        m = await _get(mid)
        await resident_for(db, user, m["resident_id"])
        if m["status"] != "open":
            raise HTTPException(status_code=409, detail="Memo is archived")
        if ai.PLACEHOLDER.search(body.body):
            raise HTTPException(status_code=422, detail="Fill in every [STAFF: confirm…] placeholder before sending")
        rep = {"id": new_id(), "at": now(), "by_kind": "staff", "author": actor(user), "body": body.body.strip()}
        await M.update_one({"id": mid}, {"$push": {"replies": rep}, "$set": {"last_reply_at": rep["at"], "last_reply_by_kind": "staff", f"staff_seen.{user.get('id')}": rep["at"]}})
        await ai.audit(db, user, "memo_reply_sent", m, {"reply_id": rep["id"], "ai_assisted": body.ai_assisted, "chars": len(rep["body"])})
        return await _get(mid)

    @r.patch("/memos/{mid}/archive")
    async def archive(mid: str, body: ArchiveIn, user=Depends(get_user)):
        m = await _get(mid)
        await resident_for(db, user, m["resident_id"])
        if not body.reason.strip():
            raise HTTPException(status_code=422, detail="A reason is required to archive a memo")
        if m["status"] != "open":
            raise HTTPException(status_code=409, detail="Memo is already archived")
        await M.update_one({"id": mid}, {"$set": {"status": "archived", "archived_at": now(), "archived_by": actor(user),
                                                  "archive_reason": body.reason.strip()}})
        return await _get(mid)

    @r.get("/portal/memos")
    async def portal_memos(token: str):
        res = await resident_for_token(db, token)
        rows = await M.find({"resident_id": res["id"], "status": "open"}, {"_id": 0, "sms": 0, "author.email": 0}).sort("created_at", -1).to_list(100)
        return {"memos": rows}

    @r.get("/portal/memo-staff")
    async def portal_staff(token: str):
        await resident_for_token(db, token)
        rows = await db.users.find({"role": {"$in": ["staff", "super_admin", "admin"]}, "email": {"$nin": list(TEST_EMAILS)}, "disabled": {"$ne": True}, "status": {"$ne": "disabled"}},
                                   {"_id": 0, "id": 1, "name": 1, "title": 1}).sort("name", 1).to_list(200)
        return {"staff": rows}

    @r.post("/portal/memos", status_code=201)
    async def portal_new_memo(body: ResidentMemoIn, token: str):
        res = await resident_for_token(db, token)
        to = await db.users.find_one({"id": body.staff_id, "email": {"$nin": list(TEST_EMAILS)}, "role": {"$in": ["staff", "super_admin", "admin"]}, "disabled": {"$ne": True}, "status": {"$ne": "disabled"}}, {"_id": 0, "id": 1, "name": 1})
        if not to:
            raise HTTPException(status_code=404, detail="Pick a staff member")
        first = _reply_from_portal(res, body.body)
        doc = {"id": new_id(), "resident_id": res["id"], "subject": body.subject.strip(), "body": body.body.strip(),
               "author": first["author"], "from_kind": first["by_kind"], "to_staff": to, "status": "open", "replies": [],
               "created_at": now(), "last_reply_at": None, "last_reply_by_kind": first["by_kind"], "tracked_from": ""}
        name = res.get("preferred_name") or res.get("first_name") or "A resident"
        doc["sms"] = await _text_staff(to["id"], f"TEA memo from {name}: {doc['subject'][:80]} · open their Memo Board to read and reply.")
        await M.insert_one(dict(doc))
        return {k: v for k, v in _clean(doc).items() if k != "sms"}

    @r.post("/portal/memos/{mid}/replies", status_code=201)
    async def portal_reply(mid: str, body: ReplyIn, token: str):
        res = await resident_for_token(db, token)
        m = await _get(mid)
        if m["resident_id"] != res["id"]:
            raise HTTPException(status_code=404, detail="Memo not found")
        if m["status"] != "open":
            raise HTTPException(status_code=409, detail="Memo is archived")
        rep = _reply_from_portal(res, body.body)
        await M.update_one({"id": mid}, {"$push": {"replies": rep}, "$set": {"last_reply_at": rep["at"], "last_reply_by_kind": rep["by_kind"], **({} if acting_staff() else {"resident_seen_at": rep["at"]})}})
        await notify_staff_of_reply(m, res, rep)
        return {"ok": True, "reply": rep}

    return r
