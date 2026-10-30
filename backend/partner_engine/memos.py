"""Partner Memos (par_memos): subject-line memos between TEA staff and a partner, with replies, files, resident link,
urgent flag, unread tracking per side, and optional SMS alerts. One API (/api/par/memos/*): staff see all memos, partner_user desk accounts only their own."""
import asyncio
import io
import uuid
from typing import List, Optional

from fastapi import APIRouter, Depends, File, HTTPException, Query, UploadFile
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field

from documents import APP_NAME, FILE_KINDS, MAX_UPLOAD_BYTES, _classify, get_object, put_object
from finance_engine.common import new_id, now

from .common import C, partner_name
from .portal import resident_scope

M_COL, F_COL = "par_memos", "par_memo_files"
STAFF_ROLES = ("partner_user", "resident")
HIDE = {"_id": 0, "sms": 0}
TEST_EMAILS = {"qa.sa@theexchangealliance.org"}


class MemoIn(BaseModel):
    partner_id: Optional[str] = None
    subject: str = Field(..., min_length=1, max_length=200)
    body: str = Field(..., min_length=1, max_length=5000)
    priority: str = "normal"
    resident_id: Optional[str] = None
    to_staff_id: Optional[str] = None
    attachment_ids: List[str] = []
    send_text: bool = True


class BulkIn(MemoIn):
    partner_ids: List[str] = []
    staff_ids: List[str] = []


class ReplyIn(BaseModel):
    body: str = Field(..., min_length=1, max_length=5000)
    attachment_ids: List[str] = []


class CloseIn(BaseModel):
    reason: str = ""


def _staff(user: dict) -> dict:
    if user.get("role") in STAFF_ROLES:
        raise HTTPException(status_code=403, detail="Staff only")
    return {"kind": "staff", "id": user.get("id"), "name": user.get("name") or user.get("email")}


def _partner_actor(p: dict) -> dict:
    return {"kind": "partner", "id": p["id"], "name": partner_name(p)}


def build(db, get_user, send_sms=None, alert_staff=None) -> APIRouter:
    r = APIRouter(prefix="/par", tags=["partner-memos"])
    M, F = db[M_COL], db[F_COL]

    async def _get(mid: str, partner_id: Optional[str] = None) -> dict:
        m = await M.find_one({"id": mid, **({"partner_id": partner_id} if partner_id else {})}, {"_id": 0})
        if not m:
            raise HTTPException(status_code=404, detail="Memo not found")
        return m

    async def _files(ids: List[str], by: dict) -> list:
        if not ids:
            return []
        rows = await F.find({"id": {"$in": ids}, "uploaded_by.id": by["id"], "memo_id": None}, {"_id": 0, "storage_path": 0}).to_list(20)
        if len(rows) != len(set(ids)):
            raise HTTPException(status_code=422, detail="One or more attachments are missing — upload them again")
        return rows

    async def _claim(files: list, mid: str) -> None:
        if files:
            await F.update_many({"id": {"$in": [f["id"] for f in files]}}, {"$set": {"memo_id": mid}})

    async def _resident(rid: Optional[str], partner: Optional[dict] = None) -> Optional[dict]:
        if not rid:
            return None
        if partner is not None:
            scope = await resident_scope(db, partner)
            if scope is not None and rid not in scope:
                raise HTTPException(status_code=404, detail="Resident not found")
        res = await db.re_residents.find_one({"id": rid}, {"_id": 0, "id": 1, "first_name": 1, "last_name": 1, "preferred_name": 1})
        if not res:
            raise HTTPException(status_code=404, detail="Resident not found")
        return {"id": res["id"], "name": f"{res.get('preferred_name') or res.get('first_name', '')} {res.get('last_name', '')}".strip()}

    async def _sms(phone, msg: str, uid) -> dict:
        if not phone:
            return {"status": "no_phone"}
        if not send_sms:
            return {"status": "sms_not_configured"}
        try:
            out = await send_sms(phone, msg[:300], uid)
            return {"status": (out or {}).get("status", "sent") if isinstance(out, dict) else "sent"}
        except Exception as e:  # noqa: BLE001
            return {"status": "error", "error": str(e)[:200]}

    def _tag(m: dict) -> str:
        return "URGENT " if m.get("priority") == "urgent" else ""

    async def _text_partner(m: dict, what: str) -> dict:
        p = await db[C["partners"]].find_one({"id": m["partner_id"]}, {"_id": 0, "phone": 1})
        return await _sms((p or {}).get("phone"), f"TEA {_tag(m)}{what}: \"{m['subject'][:70]}\" · sign in to your partner portal to read and reply.", m["partner_id"])

    async def _text_user(sid: str, msg: str) -> dict:
        u = await db.users.find_one({"id": sid}, {"_id": 0, "mobile_phone_number": 1})
        return await _sms((u or {}).get("mobile_phone_number"), msg, sid)

    async def _text_staff(m: dict, msg: str) -> dict:
        """Partner wrote: text the last staff writer on the thread, else the staff member it was sent to, else all staff alerts."""
        sid = next((x["id"] for x in [*[rp["author"] for rp in reversed(m.get("replies") or [])], m.get("author") or {}, m.get("to_staff") or {}]
                    if x.get("kind", "staff") == "staff" and x.get("id")), None)
        if sid:
            return await _text_user(sid, msg)
        if alert_staff:
            await alert_staff(msg[:300], "partner_memo")
            return {"status": "sent_to_staff_alerts"}
        return {"status": "sms_not_configured"}

    async def _staff_user(sid: Optional[str]) -> Optional[dict]:
        if not sid:
            return None
        u = await db.users.find_one({"id": sid, "role": {"$nin": list(STAFF_ROLES)}, "disabled": {"$ne": True}, "status": {"$ne": "disabled"}}, {"_id": 0, "id": 1, "name": 1, "email": 1})
        if not u:
            raise HTTPException(status_code=404, detail="Pick a staff member")
        return {"kind": "staff", "id": u["id"], "name": u.get("name") or u.get("email")}

    async def _clone(files: list) -> list:
        """Fresh copies of the file records (same stored object) so each individual memo owns its own attachments."""
        out = []
        for f in await F.find({"id": {"$in": [x["id"] for x in files]}}, {"_id": 0}).to_list(20):
            doc = {**f, "id": new_id(), "memo_id": None, "created_at": now()}
            await F.insert_one(dict(doc))
            out.append({k: v for k, v in doc.items() if k != "storage_path"})
        return out

    async def _new(body: MemoIn, author: dict, partner: Optional[dict], res: Optional[dict], to: Optional[dict], files: Optional[list] = None) -> dict:
        if body.priority not in ("normal", "urgent"):
            raise HTTPException(status_code=422, detail="priority must be normal or urgent")
        files = files if files is not None else await _files(body.attachment_ids, author)
        staff_side = author["kind"] == "staff"
        internal = partner is None
        doc = {"id": new_id(), "kind": "internal" if internal else "partner", "partner_id": None if internal else partner["id"],
               "partner_name": None if internal else partner_name(partner), "to_staff": to, "subject": body.subject.strip(),
               "body": body.body.strip(), "priority": body.priority, "resident": res, "attachments": files, "author": author,
               "status": "open", "replies": [], "created_at": now(), "last_activity_at": now(), "last_by_kind": author["kind"],
               "staff_unread": not staff_side, "partner_unread": staff_side and not internal, "read_by": [author["id"]]}
        if internal:
            doc["sms"] = await _text_user(to["id"], f"TEA {_tag(doc)}memo from {author['name']}: \"{doc['subject'][:70]}\" · open Partner Memos to reply.") if body.send_text else {"status": "not_requested"}
        elif staff_side:
            doc["sms"] = await _text_partner(doc, "memo") if body.send_text else {"status": "not_requested"}
        else:
            doc["sms"] = await _text_staff(doc, f"TEA {_tag(doc)}partner memo from {doc['partner_name']}: \"{doc['subject'][:70]}\" · open Partner Memos to reply.")
        await M.insert_one(dict(doc))
        await _claim(files, doc["id"])
        doc.pop("_id", None)
        return doc

    async def _reply(m: dict, body: ReplyIn, author: dict) -> dict:
        if m["status"] != "open":
            raise HTTPException(status_code=409, detail="Memo is closed")
        files = await _files(body.attachment_ids, author)
        rep = {"id": new_id(), "at": now(), "by_kind": author["kind"], "author": author, "body": body.body.strip(), "attachments": files}
        staff_side = author["kind"] == "staff"
        internal = m.get("kind") == "internal"
        await M.update_one({"id": m["id"]}, {"$push": {"replies": rep}, "$set": {
            "last_activity_at": rep["at"], "last_by_kind": author["kind"], "staff_unread": not staff_side,
            "partner_unread": staff_side and not internal, "read_by": [author["id"]]}})
        await _claim(files, m["id"])
        if internal:
            for sid in {(m.get("author") or {}).get("id"), (m.get("to_staff") or {}).get("id")} - {author["id"], None}:
                await _text_user(sid, f"TEA: {author['name']} replied to \"{m['subject'][:60]}\" · open Partner Memos to read it.")
        elif staff_side:
            await _text_partner(m, "reply")
        else:
            await _text_staff(m, f"TEA: {m['partner_name']} replied to \"{m['subject'][:60]}\" · open Partner Memos to read it.")
        return rep

    async def _upload(file: UploadFile, by: dict) -> dict:
        data = await file.read()
        if not data:
            raise HTTPException(status_code=400, detail="Empty file")
        if len(data) > MAX_UPLOAD_BYTES:
            raise HTTPException(status_code=413, detail="File exceeds 25 MB limit")
        kind = _classify(file.filename or "", file.content_type or "")
        if not kind:
            raise HTTPException(status_code=415, detail="Unsupported file type")
        ext = (file.filename or "").rsplit(".", 1)[-1].lower() if "." in (file.filename or "") else kind
        ctype = file.content_type or FILE_KINDS[kind]["mimes"][0]
        path = f"{APP_NAME}/partner_memos/{by['id']}/{uuid.uuid4()}.{ext}"
        out = await asyncio.to_thread(put_object, path, data, ctype)
        doc = {"id": new_id(), "storage_path": out.get("path", path), "name": file.filename or f"file.{ext}", "content_type": ctype,
               "kind": kind, "size": len(data), "uploaded_by": by, "memo_id": None, "created_at": now()}
        await F.insert_one(dict(doc))
        return {k: v for k, v in doc.items() if k not in ("_id", "storage_path")}

    async def _download(fid: str, partner_id: Optional[str] = None):
        f = await F.find_one({"id": fid}, {"_id": 0})
        if not f or not f.get("memo_id"):
            raise HTTPException(status_code=404, detail="File not found")
        if partner_id:
            await _get(f["memo_id"], partner_id)
        data, ctype = await asyncio.to_thread(get_object, f["storage_path"])
        return StreamingResponse(io.BytesIO(data), media_type=f.get("content_type") or ctype,
                                 headers={"Content-Disposition": f"inline; filename=\"{f['name']}\""})

    async def _who(user: dict):
        """('staff', actor, None) or ('partner', actor, partner) — partner users only ever see their own memos."""
        if user.get("role") == "partner_user":
            p = await db[C["partners"]].find_one({"id": user.get("partner_id") or ""}, {"_id": 0})
            if not p:
                raise HTTPException(status_code=403, detail="Partner account not found")
            return "partner", _partner_actor(p), p
        return "staff", _staff(user), None

    def _out(doc: dict, side: str, uid: Optional[str] = None) -> dict:
        out = {k: v for k, v in doc.items() if k != "sms" or side == "staff"}
        if side == "partner":
            out["unread"] = bool(doc.get("partner_unread"))
        elif doc.get("kind") == "internal":
            out["unread"] = uid in {(doc.get("author") or {}).get("id"), (doc.get("to_staff") or {}).get("id")} and uid not in (doc.get("read_by") or [])
        else:
            out["unread"] = bool(doc.get("staff_unread"))
        return out

    def _staff_unread_q(uid: str) -> dict:
        return {"$or": [{"kind": {"$ne": "internal"}, "staff_unread": True},
                        {"kind": "internal", "read_by": {"$ne": uid}, "$or": [{"to_staff.id": uid}, {"author.id": uid}]}]}

    async def _mine(mid: str, user: dict):
        side, who, p = await _who(user)
        return side, who, p, await _get(mid, p["id"] if p else None)

    @r.get("/memos")
    async def list_memos(status: str = Query("open", pattern="^(open|closed|all)$"), unread: bool = False,
                         partner_id: Optional[str] = None, resident_id: Optional[str] = None, user=Depends(get_user)):
        side, _, p = await _who(user)
        flt = {} if status == "all" else {"status": status}
        if unread:
            flt.update({"partner_unread": True} if p else _staff_unread_q(user["id"]))
        if p or partner_id:
            flt["partner_id"] = p["id"] if p else partner_id
        if resident_id:
            flt["resident.id"] = resident_id
        rows = await M.find(flt, HIDE).sort("last_activity_at", -1).to_list(500)
        return {"side": side, "memos": [_out(m, side, user.get("id")) for m in rows]}

    @r.get("/memos/unread-count")
    async def unread_count(user=Depends(get_user)):
        side, _, p = await _who(user)
        flt = {"partner_id": p["id"], "partner_unread": True} if p else _staff_unread_q(user["id"])
        return {"unread": await M.count_documents(flt), "urgent": await M.count_documents({**flt, "priority": "urgent"})}

    @r.get("/memos/partners")
    async def partners(user=Depends(get_user)):
        _staff(user)
        rows = await db[C["partners"]].find({"status": "active"}, {"_id": 0, "id": 1, "first_name": 1, "last_name": 1, "type": 1, "organization": 1, "phone": 1}).sort("first_name", 1).to_list(1000)
        return {"partners": [{**{k: v for k, v in x.items() if k != "phone"}, "has_phone": bool(x.get("phone"))} for x in rows]}

    @r.get("/memos/staff")
    async def staff_list(user=Depends(get_user)):
        side, _, _ = await _who(user)
        flt = {"role": {"$nin": list(STAFF_ROLES)}, "disabled": {"$ne": True}, "status": {"$ne": "disabled"},
               **({"email": {"$nin": list(TEST_EMAILS)}} if side == "partner" else {})}
        rows = await db.users.find(flt, {"_id": 0, "id": 1, "name": 1, "email": 1, "title": 1, "role_title": 1, "mobile_phone_number": 1}).sort("name", 1).to_list(500)
        return {"staff": [{"id": u["id"], "name": u.get("name") or u.get("email"), "title": u.get("title") or u.get("role_title") or "", "has_phone": bool(u.get("mobile_phone_number"))} for u in rows if u.get("id")]}

    @r.get("/memos/residents")
    async def residents(user=Depends(get_user)):
        _, _, p = await _who(user)
        scope = await resident_scope(db, p) if p else None
        flt = {"status": "active"} if scope is None else {"id": {"$in": scope}}
        rows = await db.re_residents.find(flt, {"_id": 0, "id": 1, "first_name": 1, "last_name": 1, "preferred_name": 1}).sort("first_name", 1).to_list(3000)
        return {"residents": rows}

    @r.post("/memos", status_code=201)
    async def new_memo(body: MemoIn, user=Depends(get_user)):
        side, who, p = await _who(user)
        to = await _staff_user(body.to_staff_id)
        if side == "staff":
            if bool(body.partner_id) == bool(to):
                raise HTTPException(status_code=422, detail="Send to one partner or one staff member")
            if to and to["id"] == who["id"]:
                raise HTTPException(status_code=422, detail="You can't send a memo to yourself")
            if body.partner_id:
                p = await db[C["partners"]].find_one({"id": body.partner_id, "status": "active"}, {"_id": 0})
                if not p:
                    raise HTTPException(status_code=404, detail="Pick an active partner")
        doc = await _new(body, who, p, await _resident(body.resident_id, p if side == "partner" else None), to)
        return _out(doc, side, user.get("id"))

    @r.post("/memos/bulk", status_code=201)
    async def bulk_memo(body: BulkIn, user=Depends(get_user)):
        """Write once, deliver an individual memo to each picked partner / staff member."""
        side, who, me_p = await _who(user)
        pids = list(dict.fromkeys(body.partner_ids)) if side == "staff" else []
        sids = [s for s in dict.fromkeys(body.staff_ids) if s and s != who["id"]]
        if not pids and not sids:
            raise HTTPException(status_code=422, detail="Pick at least one recipient")
        if len(pids) + len(sids) > 300:
            raise HTTPException(status_code=422, detail="Too many recipients (max 300)")
        if body.priority not in ("normal", "urgent"):
            raise HTTPException(status_code=422, detail="priority must be normal or urgent")
        tos = [await _staff_user(s) for s in sids]
        ps = []
        for pid in pids:
            p = await db[C["partners"]].find_one({"id": pid, "status": "active"}, {"_id": 0})
            if not p:
                raise HTTPException(status_code=404, detail="Pick an active partner")
            ps.append(p)
        files = await _files(body.attachment_ids, who)
        res = await _resident(body.resident_id, me_p if side == "partner" else None)
        targets = [(p, None) for p in ps] + [(me_p, t) for t in tos]
        copies = [files] + [await _clone(files) if files else [] for _ in targets[1:]]
        docs = [await _new(body, who, p, res, t, fs) for (p, t), fs in zip(targets, copies)]
        return {"sent": len(docs), "memos": [_out(d, side, user.get("id")) for d in docs],
                "texted": sum(1 for d in docs if (d.get("sms") or {}).get("status") == "sent")}

    @r.post("/memos/files", status_code=201)
    async def upload(file: UploadFile = File(...), user=Depends(get_user)):
        _, who, _ = await _who(user)
        return await _upload(file, who)

    @r.get("/memos/files/{fid}")
    async def download(fid: str, user=Depends(get_user)):
        _, _, p = await _who(user)
        return await _download(fid, p["id"] if p else None)

    @r.post("/memos/{mid}/replies", status_code=201)
    async def reply(mid: str, body: ReplyIn, user=Depends(get_user)):
        side, who, _, m = await _mine(mid, user)
        await _reply(m, body, who)
        return _out(await _get(mid), side, user.get("id"))

    @r.post("/memos/{mid}/read")
    async def mark_read(mid: str, user=Depends(get_user)):
        side, _, _, m = await _mine(mid, user)
        upd = {"$addToSet": {"read_by": user.get("id")}} if m.get("kind") == "internal" else {"$set": {f"{side}_unread": False}}
        await M.update_one({"id": mid}, upd)
        return {"ok": True}

    @r.patch("/memos/{mid}/close")
    async def close(mid: str, body: CloseIn, user=Depends(get_user)):
        side, who, _, m = await _mine(mid, user)
        if m["status"] != "open":
            raise HTTPException(status_code=409, detail="Memo is already closed")
        await M.update_one({"id": mid}, {"$set": {"status": "closed", "closed_at": now(), "closed_by": who, "close_reason": body.reason.strip(), f"{side}_unread": False}})
        return _out(await _get(mid), side, user.get("id"))

    @r.patch("/memos/{mid}/reopen")
    async def reopen(mid: str, user=Depends(get_user)):
        _staff(user)
        m = await _get(mid)
        if m["status"] == "open":
            raise HTTPException(status_code=409, detail="Memo is already open")
        await M.update_one({"id": mid}, {"$set": {"status": "open", "partner_unread": m.get("kind") != "internal", "read_by": [user.get("id")], "last_activity_at": now()}, "$unset": {"closed_at": "", "closed_by": "", "close_reason": ""}})
        return _out(await _get(mid), "staff", user.get("id"))

    return r


async def startup(db) -> None:
    await db[M_COL].create_index("id", unique=True)
    await db[M_COL].create_index([("partner_id", 1), ("status", 1), ("last_activity_at", -1)])
    await db[M_COL].create_index([("status", 1), ("staff_unread", 1)])
    await db[F_COL].create_index("id", unique=True)
