"""Memo Board: staff memos to one resident, shown in the resident portal where the resident can reply. Optional SMS alert."""
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from .access import resident_for
from .common import C, actor, decrypt, new_id, now
from .portal import acting_staff, resident_for_token


class MemoIn(BaseModel):
    resident_id: str
    subject: str = Field(..., min_length=1, max_length=200)
    body: str = Field(..., min_length=1, max_length=5000)
    send_text: bool = True


class ReplyIn(BaseModel):
    body: str = Field(..., min_length=1, max_length=5000)


class ArchiveIn(BaseModel):
    reason: str


def _clean(m: dict) -> dict:
    return {k: v for k, v in m.items() if k != "_id"}


def portal_reply(res: dict, text: str) -> dict:
    """A reply posted from the resident portal — recorded as the staff member when staff are working inside it."""
    name = res.get("preferred_name") or res.get("first_name")
    staff = acting_staff()
    author = {"id": staff.get("id"), "name": f"{staff.get('name')} (staff, for {name})", "on_behalf_of": {"id": res["id"], "name": name}} if staff else {"id": res["id"], "name": name}
    return {"id": new_id(), "at": now(), "by_kind": "staff" if staff else "resident", "author": author, "body": text.strip()}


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

    @r.get("/memos")
    async def list_memos(resident_id: str, include_archived: bool = False, user=Depends(get_user)):
        await resident_for(db, user, resident_id)
        flt = {"resident_id": resident_id, **({} if include_archived else {"status": "open"})}
        return {"memos": await M.find(flt, {"_id": 0}).sort("created_at", -1).to_list(500)}

    @r.post("/memos", status_code=201)
    async def post_memo(body: MemoIn, user=Depends(get_user)):
        res = await resident_for(db, user, body.resident_id)
        doc = {"id": new_id(), "resident_id": body.resident_id, "subject": body.subject.strip(), "body": body.body.strip(),
               "author": actor(user), "status": "open", "replies": [], "created_at": now(), "last_reply_at": None}
        doc["sms"] = await _text(res, doc["subject"]) if body.send_text else {"status": "not_requested"}
        await M.insert_one(dict(doc))
        return _clean(doc)

    @r.post("/memos/{mid}/replies", status_code=201)
    async def staff_reply(mid: str, body: ReplyIn, user=Depends(get_user)):
        m = await _get(mid)
        await resident_for(db, user, m["resident_id"])
        if m["status"] != "open":
            raise HTTPException(status_code=409, detail="Memo is archived")
        rep = {"id": new_id(), "at": now(), "by_kind": "staff", "author": actor(user), "body": body.body.strip()}
        await M.update_one({"id": mid}, {"$push": {"replies": rep}, "$set": {"last_reply_at": rep["at"], "last_reply_by_kind": "staff"}})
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

    @r.post("/portal/memos/{mid}/replies", status_code=201)
    async def portal_reply(mid: str, body: ReplyIn, token: str):
        res = await resident_for_token(db, token)
        m = await _get(mid)
        if m["resident_id"] != res["id"]:
            raise HTTPException(status_code=404, detail="Memo not found")
        if m["status"] != "open":
            raise HTTPException(status_code=409, detail="Memo is archived")
        rep = portal_reply(res, body.body)
        await M.update_one({"id": mid}, {"$push": {"replies": rep}, "$set": {"last_reply_at": rep["at"], "last_reply_by_kind": rep["by_kind"]}})
        return {"ok": True, "reply": rep}

    return r
