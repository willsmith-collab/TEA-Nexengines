"""Scheduler · Communications: PMC project cards with a members-only thread and dated action items.
The card is the single source of truth — action items are read straight onto the calendar (never copied into sch_events)."""
import asyncio
import html
import re
from datetime import date, datetime, timedelta
from typing import Annotated, List, Optional
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile
from fastapi.responses import Response
from pydantic import AfterValidator, BaseModel, Field

from .common import TZ, new_id, now, to_utc
from .sms_notify import text_people

CARDS, MSGS, ITEMS, READS = "sch_comm_cards", "sch_comm_messages", "sch_comm_items", "sch_comm_reads"
_BG: set = set()  # keep fire-and-forget email tasks alive
MAX_FILES, MAX_BYTES = 5, 20 * 1024 * 1024
PMC_EMAILS = {"will.s@theexchangealliance.com", "heather.a@theexchangealliance.com", "andrew.m@theexchangealliance.com"}


PMC_PARTNER_NAMES = {"andrew mcdonald"}


def is_pmc(user: dict) -> bool:
    if user.get("role") == "super_admin" or (user.get("email") or "").lower() in PMC_EMAILS or "sch_pmc_cards" in (user.get("staff_permissions") or []):
        return True
    return user.get("role") == "partner_user" and " ".join((user.get("name") or "").lower().split()) in PMC_PARTNER_NAMES


def card_scope(user: dict) -> dict:
    """Cards a person sees: Super Admins all; PMCs (quality control) their cards plus every note card; everyone else only cards they're on."""
    if is_sa(user):
        return {}
    if is_pmc(user):
        return {"$or": [{"member_ids": user.get("id")}, {"dispatch_id": {"$nin": [None, ""]}}]}
    return {"member_ids": user.get("id")}


def can_open(user: dict, c: dict) -> bool:
    return is_sa(user) or user.get("id") in c["member_ids"] or (bool(c.get("dispatch_id")) and is_pmc(user))


def is_sa(user: dict) -> bool:
    return user.get("role") == "super_admin"


def _who(u: dict) -> dict:
    return {"id": u.get("id"), "name": u.get("name") or u.get("email")}


DAY = r"^\d{4}-\d{2}-\d{2}$"


def _real_day(v):
    if v is not None:
        try:
            date.fromisoformat(v)
        except ValueError:
            raise ValueError("Not a real calendar date") from None
    return v


Day = Annotated[str, AfterValidator(_real_day)]


class CardIn(BaseModel):
    title: str = Field(min_length=1, max_length=160)
    description: str = Field("", max_length=4000)
    member_ids: List[str] = []
    start_date: Day = Field(pattern=DAY)
    resolve_by: Day = Field(pattern=DAY)
    resolver_id: str = Field(min_length=1)


class CardPatch(BaseModel):
    title: Optional[str] = Field(None, min_length=1, max_length=160)
    description: Optional[str] = Field(None, max_length=4000)
    member_ids: Optional[List[str]] = None


class MsgIn(BaseModel):
    body: str = Field(min_length=1, max_length=4000)
    resolve_by: Optional[Day] = Field(None, pattern=DAY)


def _dates(c: dict) -> dict:
    """Cards made before Start Date existed fall back to the day they were created (Eastern)."""
    if not c.get("start_date"):
        c["start_date"] = datetime.fromisoformat(c["created_at"]).astimezone(ZoneInfo(TZ)).date().isoformat()
    c.setdefault("resolve_by", None)
    c.setdefault("resolve_history", [])
    c.setdefault("resolver_id", None)
    return c


class ResolverIn(BaseModel):
    user_id: str = Field(min_length=1)


class ItemIn(BaseModel):
    title: str = Field(min_length=1, max_length=200)
    due_date: str = Field(pattern=r"^\d{4}-\d{2}-\d{2}$")
    start_time: Optional[str] = None  # set both start and end → an event: blocks the time on everyone's calendar
    end_time: Optional[str] = None


class ItemPatch(BaseModel):
    title: Optional[str] = Field(None, min_length=1, max_length=200)
    due_date: Optional[str] = Field(None, pattern=r"^\d{4}-\d{2}-\d{2}$")
    start_time: Optional[str] = None
    end_time: Optional[str] = None
    done: Optional[bool] = None


def _times(due: str, s: Optional[str], e: Optional[str]) -> dict:
    if bool(s) != bool(e):
        raise HTTPException(status_code=400, detail="Give both a start and an end time, or neither")
    if not s:
        day = datetime.fromisoformat(due).replace(tzinfo=ZoneInfo(TZ))
        return {"start_time": to_utc(day.isoformat()), "end_time": to_utc((day + timedelta(days=1)).isoformat()), "all_day": True}
    st, en = (to_utc(x if re.search(r"(Z|[+-]\d{2}:\d{2})$", x) else datetime.fromisoformat(x).replace(tzinfo=ZoneInfo(TZ)).isoformat()) for x in (s, e))  # no offset → Eastern
    if en <= st:
        raise HTTPException(status_code=400, detail="End time must be after the start time")
    return {"start_time": st, "end_time": en, "all_day": False}


async def calendar_entries(db, user: dict, start: Optional[str], end: Optional[str]) -> list:
    """Action items of active cards as calendar entries: full detail for members, a bare 'Busy' block for timed events otherwise."""
    q = {"archived": {"$ne": True}}
    if start:
        q["end_time"] = {"$gt": to_utc(start)}
    if end:
        q["start_time"] = {"$lt": to_utc(end)}
    items = await db[ITEMS].find(q, {"_id": 0}).to_list(2000)
    cards = {c["id"]: c async for c in db[CARDS].find({"id": {"$in": list({i["card_id"] for i in items})}, "archived": {"$ne": True}}, {"_id": 0, "id": 1, "title": 1, "member_ids": 1})}
    out = []
    for i in items:
        c = cards.get(i["card_id"])
        if not c:
            continue
        base = {"id": f"comm-{i['id']}", "start_time": i["start_time"], "end_time": i["end_time"], "all_day": i.get("all_day", False), "readonly": True,
                "status": "completed" if i.get("done") else "active"}
        if is_sa(user) or user.get("id") in c["member_ids"]:
            out.append({**base, "title": i["title"], "category": "comm", "event_type": "comm_action", "comm_card_id": c["id"], "comm_card_title": c["title"],
                        "done": i.get("done", False), "location": c["title"]})
        elif not i.get("all_day"):
            out.append({**base, "title": "Busy", "category": "busy", "event_type": "busy", "busy": True})
    return out


def build_comm(db, get_user, send_email) -> APIRouter:
    r = APIRouter(prefix="/sch/comm", tags=["scheduler-comm"])

    async def _card(cid: str, user: dict, pmc: bool = False) -> dict:
        c = await db[CARDS].find_one({"id": cid}, {"_id": 0})
        if not c or not can_open(user, c):
            raise HTTPException(status_code=404, detail="Card not found")
        if pmc and not is_pmc(user):
            raise HTTPException(status_code=403, detail="Only PMC can do this")
        return c

    async def _members(ids: List[str], me: dict, add_me: bool = True) -> List[str]:
        ids = list(dict.fromkeys([me["id"], *ids] if add_me else ids))
        found = set(await db.users.distinct("id", {"id": {"$in": ids}}))
        if found != set(ids):
            raise HTTPException(status_code=400, detail="Some assigned people weren't found")
        return ids

    async def _notify(c: dict, me: dict, subject: str, line: str):
        to = [u["email"] async for u in db.users.find({"id": {"$in": [m for m in c["member_ids"] if m != me.get("id")]}, "email": {"$nin": [None, ""]}}, {"_id": 0, "email": 1})]
        if to:
            body = (f"<p><b>{html.escape(me.get('name') or me.get('email') or 'Someone')}</b> · {html.escape(c['title'])}</p><p>{html.escape(line).replace(chr(10), '<br>')}</p>"
                    "<p style='color:#888'>Open the Scheduler → Communications to reply.</p>")
            t = asyncio.create_task(send_email(to, subject, body))
            _BG.add(t)
            t.add_done_callback(_BG.discard)

    async def _names(ids) -> dict:
        return {u["id"]: u.get("name") or u["email"] async for u in db.users.find({"id": {"$in": list(ids)}}, {"_id": 0, "id": 1, "name": 1, "email": 1})}

    def _text_resolver(c: dict, rid: str, me: dict):
        if rid and rid != me.get("id"):
            text_people(db, msg=f"TEA: {me.get('name') or 'Someone'} made you responsible for resolving \"{c['title'][:60]}\" by {c.get('resolve_by') or 'the due date'}. Open Communications in the portal.",
                        category="comm_resolver", trigger="comm_board", actor=me, related={"type": "comm_card", "id": c["id"]}, user_ids=[rid], skip=[me.get("id")])

    @r.get("/people")
    async def people(user=Depends(get_user)):
        from roles import leader_desk_user  # noqa: PLC0415
        async for x in db.re_residents.find({"resident_leader": True, "status": "active"}, {"_id": 0}):
            await leader_desk_user(db, x)  # Resident Leaders can be put on cards before their first desk sign-in
        us = await db.users.find({"active": {"$ne": False}, "status": {"$nin": ["disabled", "archived"]}}, {"_id": 0, "id": 1, "name": 1, "email": 1, "role": 1, "resident_leader_id": 1}).sort("name", 1).to_list(1000)
        return {"pmc": is_pmc(user), "people": [{"id": u["id"], "name": u.get("name") or u["email"], "kind": "resident_leader" if u.get("resident_leader_id") else ("partner" if u.get("role") == "partner_user" else "staff"),
                                                 "pmc": is_pmc(u)} for u in us]}

    @r.get("/cards")
    async def cards(archived: bool = False, q: Optional[str] = None, user=Depends(get_user)):
        f = {"archived": True if archived else {"$ne": True}, "$and": [card_scope(user)]}
        q = re.escape(q.strip()) if q and q.strip() else None
        if q:
            f["$and"].append({"$or": [{"title": {"$regex": q, "$options": "i"}}, {"description": {"$regex": q, "$options": "i"}}]})
        rows = await db[CARDS].find(f, {"_id": 0}).sort("last_activity_at", -1).to_list(500)
        reads = {x["card_id"]: x["at"] async for x in db[READS].find({"user_id": user.get("id")}, {"_id": 0})}
        ids = [c["id"] for c in rows]
        if q and archived:  # search inside the thread too
            hit = set(await db[MSGS].distinct("card_id", {"body": {"$regex": q, "$options": "i"}}))
            more = await db[CARDS].find({**card_scope(user), "id": {"$in": list(hit - set(ids))}, "archived": True}, {"_id": 0}).to_list(500)
            rows += more
            ids += [c["id"] for c in more]
        for c in rows:
            c["unread"] = await db[MSGS].count_documents({"card_id": c["id"], "author.id": {"$ne": user.get("id")}, "at": {"$gt": reads.get(c["id"], "")}})
            c["open_items"] = await db[ITEMS].count_documents({"card_id": c["id"], "done": {"$ne": True}, "deleted": {"$ne": True}})
            _dates(c)
        names = await _names({m for c in rows for m in c["member_ids"]})
        for c in rows:
            c["members"] = [{"id": m, "name": names.get(m, "Removed user")} for m in c["member_ids"]]
        rows.sort(key=lambda c: c["unread"] == 0)  # cards with new messages first, otherwise latest activity
        return {"pmc": is_pmc(user), "cards": rows}

    @r.get("/unread")
    async def unread(user=Depends(get_user)):
        reads = {x["card_id"]: x["at"] async for x in db[READS].find({"user_id": user.get("id")}, {"_id": 0})}
        n = 0
        async for c in db[CARDS].find({**({} if is_sa(user) else {"member_ids": user.get("id")}), "archived": {"$ne": True}}, {"_id": 0, "id": 1}):
            n += await db[MSGS].count_documents({"card_id": c["id"], "author.id": {"$ne": user.get("id")}, "at": {"$gt": reads.get(c["id"], "")}})
        return {"unread": n}

    @r.post("/cards")
    async def create(body: CardIn, user=Depends(get_user)):
        if not is_pmc(user):
            raise HTTPException(status_code=403, detail="Only PMC can create project cards")
        if body.resolve_by < body.start_date:
            raise HTTPException(status_code=422, detail="Resolve By can't be before the Start Date")
        members = await _members(body.member_ids, user)
        if body.resolver_id not in members:
            raise HTTPException(status_code=422, detail="The person to resolve must be on the card")
        ts = now()
        c = {"id": new_id(), "title": body.title.strip(), "description": body.description.strip(), "member_ids": members,
             "start_date": body.start_date, "resolve_by": body.resolve_by, "resolve_history": [], "resolver_id": body.resolver_id,
             "created_by": _who(user), "created_at": ts, "updated_at": ts, "last_activity_at": ts, "archived": False}
        await db[CARDS].insert_one({**c})
        await _notify(c, user, f"Added to project: {c['title']}", c["description"] or "You were added to this project card.")
        _text_resolver(c, c["resolver_id"], user)
        return c

    @r.put("/cards/{cid}/resolver")
    async def set_resolver(cid: str, body: ResolverIn, user=Depends(get_user)):
        """Any card member can switch who is responsible for resolving; the new person gets a text."""
        c = _dates(await _card(cid, user))
        if c.get("archived"):
            raise HTTPException(status_code=409, detail="This project is archived")
        if body.user_id not in c["member_ids"]:
            raise HTTPException(status_code=422, detail="Pick someone who is on this card")
        if body.user_id != c["resolver_id"]:
            await db[CARDS].update_one({"id": cid}, {"$set": {"resolver_id": body.user_id, "updated_at": now()}})
            _text_resolver(c, body.user_id, user)
        return {"resolver_id": body.user_id}

    @r.get("/cards/{cid}")
    async def get_card(cid: str, user=Depends(get_user)):
        c = _dates(await _card(cid, user))
        await db[READS].update_one({"card_id": cid, "user_id": user.get("id")}, {"$set": {"at": now()}}, upsert=True)
        names = await _names(c["member_ids"])
        return {**c, "pmc": is_pmc(user), "sms_muted": user.get("id") in (c.get("sms_muted_ids") or []), "members": [{"id": m, "name": names.get(m, "Removed user")} for m in c["member_ids"]],
                "messages": await db[MSGS].find({"card_id": cid}, {"_id": 0, "files.path": 0}).sort("at", 1).to_list(5000),
                "items": await db[ITEMS].find({"card_id": cid, "deleted": {"$ne": True}}, {"_id": 0}).sort([("done", 1), ("start_time", 1)]).to_list(500)}

    @r.patch("/cards/{cid}")
    async def edit(cid: str, body: CardPatch, user=Depends(get_user)):
        c = await _card(cid, user, pmc=True)
        if c.get("archived"):
            raise HTTPException(status_code=409, detail="Restore the card before editing it")
        if c.get("finalized_at"):
            raise HTTPException(status_code=409, detail="This note card was finalized as a PDF and is locked")
        patch = {k: v.strip() for k, v in body.model_dump(exclude_none=True, exclude={"member_ids"}).items()}
        if body.member_ids is not None:
            patch["member_ids"] = await _members(body.member_ids, user, add_me=user.get("id") in c["member_ids"] or not (is_sa(user) or is_pmc(user)))
            if c.get("resolver_id") and c["resolver_id"] not in patch["member_ids"]:
                patch["resolver_id"] = None  # removed from the card → someone needs to be picked again
        patch["updated_at"] = now()
        await db[CARDS].update_one({"id": cid}, {"$set": patch})
        added = set(patch.get("member_ids", [])) - set(c["member_ids"])
        if added:
            await _notify({**c, "member_ids": list(added)}, user, f"Added to project: {c['title']}", c["description"] or "You were added to this project card.")
        return {**c, **patch}

    @r.post("/cards/{cid}/archive")
    async def archive(cid: str, user=Depends(get_user)):
        await _card(cid, user, pmc=True)
        await db[CARDS].update_one({"id": cid}, {"$set": {"archived": True, "archived_at": now(), "archived_by": _who(user)}})
        await db[ITEMS].update_many({"card_id": cid}, {"$set": {"archived": True}})
        return {"ok": True}

    @r.post("/cards/{cid}/restore")
    async def restore(cid: str, user=Depends(get_user)):
        await _card(cid, user, pmc=True)
        await db[CARDS].update_one({"id": cid}, {"$set": {"archived": False, "updated_at": now()}, "$unset": {"archived_at": "", "archived_by": ""}})
        await db[ITEMS].update_many({"card_id": cid, "deleted": {"$ne": True}}, {"$set": {"archived": False}})
        return {"ok": True}

    class MuteIn(BaseModel):
        muted: bool

    @r.post("/cards/{cid}/mute")
    async def mute(cid: str, body: MuteIn, user=Depends(get_user)):
        """Each member can stop texts from a busy card (portal and email keep working)."""
        await _card(cid, user)
        op = "$addToSet" if body.muted else "$pull"
        await db[CARDS].update_one({"id": cid}, {op: {"sms_muted_ids": user.get("id")}})
        return {"sms_muted": body.muted}

    async def _post(cid: str, user: dict, body: str, files: list, resolve_by: Optional[str] = None) -> dict:
        c = _dates(await _card(cid, user))
        if c.get("archived"):
            raise HTTPException(status_code=409, detail="This project is archived")
        m = {"id": new_id(), "card_id": cid, "author": _who(user), "body": body.strip(), "at": now(), "files": files}
        card_set = {"last_activity_at": m["at"]}
        change = None
        if resolve_by and resolve_by != c["resolve_by"]:
            if not m["body"]:
                raise HTTPException(status_code=422, detail="Write a note explaining the new Resolve By date")
            if resolve_by < c["start_date"]:
                raise HTTPException(status_code=422, detail="Resolve By can't be before the Start Date")
            m["resolve_change"] = {"from": c["resolve_by"], "to": resolve_by}
            card_set["resolve_by"] = resolve_by
            change = {"from": c["resolve_by"], "to": resolve_by, "at": m["at"], "by": _who(user)}
        await db[MSGS].insert_one({**m})
        await db[CARDS].update_one({"id": cid}, {"$set": card_set, **({"$push": {"resolve_history": change}} if change else {})})
        await db[READS].update_one({"card_id": cid, "user_id": user.get("id")}, {"$set": {"at": m["at"]}}, upsert=True)
        line = m["body"] + (("\n" if m["body"] else "") + f"Attached: {', '.join(f['name'] for f in files)}" if files else "")
        if change:
            line += f"\nResolve By changed: {change['from'] or 'not set'} → {change['to']}"
        await _notify(c, user, f"New message · {c['title']}", line)
        text_people(db, msg=f"TEA: {user.get('name') or 'Someone'} posted a new message{' with a PDF' if files else ''} on \"{c['title'][:60]}\". Open Communications in the portal to read it.",
                    category="comm_message", trigger="comm_board", actor=user, related={"type": "comm_card", "id": cid}, user_ids=c["member_ids"], skip=[user.get("id"), *(c.get("sms_muted_ids") or [])])
        return {**m, "files": [{k: v for k, v in f.items() if k != "path"} for f in files]}

    @r.post("/cards/{cid}/messages")
    async def post_msg(cid: str, body: MsgIn, user=Depends(get_user)):
        return await _post(cid, user, body.body, [], body.resolve_by)

    @r.post("/cards/{cid}/messages/files")
    async def post_msg_files(cid: str, body: str = Form(""), files: List[UploadFile] = File(...), resolve_by: Optional[str] = Form(None, pattern=DAY), user=Depends(get_user)):
        """A note with up to 5 PDFs (20 MB each); only the card's members can open them."""
        from documents import APP_NAME, put_object  # noqa: PLC0415
        c = _dates(await _card(cid, user))
        if len(body) > 4000:
            raise HTTPException(status_code=422, detail="Message is too long (4000 characters max)")
        if resolve_by:
            try:
                _real_day(resolve_by)
            except ValueError:
                raise HTTPException(status_code=422, detail="Not a real calendar date") from None
            if resolve_by != c["resolve_by"] and not body.strip():
                raise HTTPException(status_code=422, detail="Write a note explaining the new Resolve By date")
            if resolve_by != c["resolve_by"] and resolve_by < c["start_date"]:
                raise HTTPException(status_code=422, detail="Resolve By can't be before the Start Date")
        if not files or len(files) > MAX_FILES:
            raise HTTPException(status_code=422, detail=f"Attach 1 to {MAX_FILES} PDFs")
        out = []
        for f in files:
            data = await f.read()
            name = f.filename or "document.pdf"
            if not data:
                raise HTTPException(status_code=422, detail=f"{name} is empty")
            if len(data) > MAX_BYTES:
                raise HTTPException(status_code=413, detail=f"{name} is larger than 20 MB")
            if not data.startswith(b"%PDF"):
                raise HTTPException(status_code=422, detail=f"{name} isn't a PDF · only PDFs can be attached")
            fid = new_id()
            path = f"{APP_NAME}/comm/{cid}/{fid}.pdf"
            await asyncio.to_thread(put_object, path, data, "application/pdf")
            out.append({"id": fid, "name": name, "size": len(data), "path": path})
        return await _post(cid, user, body, out, resolve_by)

    @r.get("/cards/{cid}/files/{fid}")
    async def get_file(cid: str, fid: str, user=Depends(get_user)):
        from documents import get_object  # noqa: PLC0415
        await _card(cid, user)
        m = await db[MSGS].find_one({"card_id": cid, "files.id": fid}, {"_id": 0, "files": 1})
        f = next((x for x in (m or {}).get("files") or [] if x["id"] == fid), None)
        if not f:
            raise HTTPException(status_code=404, detail="File not found")
        data, _ = await asyncio.to_thread(get_object, f["path"])
        safe = re.sub(r'[^\w. -]', "_", f["name"])
        return Response(content=data, media_type="application/pdf", headers={"Content-Disposition": f'inline; filename="{safe}"'})

    @r.post("/cards/{cid}/items")
    async def add_item(cid: str, body: ItemIn, user=Depends(get_user)):
        c = await _card(cid, user, pmc=True)
        if c.get("archived"):
            raise HTTPException(status_code=409, detail="This project is archived")
        i = {"id": new_id(), "card_id": cid, "title": body.title.strip(), "due_date": body.due_date, **_times(body.due_date, body.start_time, body.end_time),
             "done": False, "archived": False, "created_by": _who(user), "created_at": now()}
        await db[ITEMS].insert_one({**i})
        await db[CARDS].update_one({"id": cid}, {"$set": {"last_activity_at": i["created_at"]}})
        await _notify(c, user, f"New action item · {c['title']}", f"{i['title']} — due {i['due_date']}")
        text_people(db, msg=f"TEA: New action item on \"{c['title'][:60]}\", due {i['due_date']}. Open Communications in the portal for details.",
                    category="comm_item", trigger="comm_board", actor=user, related={"type": "comm_item", "id": i["id"]}, user_ids=c["member_ids"], skip=[user.get("id"), *(c.get("sms_muted_ids") or [])])
        return i

    @r.patch("/items/{iid}")
    async def edit_item(iid: str, body: ItemPatch, user=Depends(get_user)):
        i = await db[ITEMS].find_one({"id": iid, "deleted": {"$ne": True}}, {"_id": 0})
        if not i:
            raise HTTPException(status_code=404, detail="Action item not found")
        if (await _card(i["card_id"], user, pmc=True)).get("archived"):
            raise HTTPException(status_code=409, detail="This project is archived")
        patch = {k: v for k, v in body.model_dump(exclude_unset=True).items() if v is not None or k in ("start_time", "end_time")}
        if body.done is not None:
            patch["done_at"] = now() if body.done else None
        if {"due_date", "start_time", "end_time"} & set(patch):
            patch.update(_times(patch.get("due_date") or i["due_date"], patch.get("start_time", i.get("start_time") if not i.get("all_day") else None),
                                patch.get("end_time", i.get("end_time") if not i.get("all_day") else None)))
        await db[ITEMS].update_one({"id": iid}, {"$set": patch})
        return {**i, **patch}

    @r.delete("/items/{iid}")
    async def del_item(iid: str, user=Depends(get_user)):
        i = await db[ITEMS].find_one({"id": iid, "deleted": {"$ne": True}}, {"_id": 0})
        if not i:
            raise HTTPException(status_code=404, detail="Action item not found")
        if (await _card(i["card_id"], user, pmc=True)).get("archived"):
            raise HTTPException(status_code=409, detail="This project is archived")
        await db[ITEMS].update_one({"id": iid}, {"$set": {"deleted": True, "archived": True, "deleted_at": now(), "deleted_by": _who(user)}})
        return {"ok": True}

    return r
