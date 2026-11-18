"""Heads-up texts for the Scheduler: new Communications messages / action items and calendar events / tasks reach the people on them."""
import asyncio
import logging
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

log = logging.getLogger("sch_sms")
_BG: set = set()


async def _phones(db, user_ids=(), partner_ids=(), resident_ids=()) -> list:
    """(id, name, phone, kind) for everyone given; staff use their mobile, partner logins fall back to the partner record's phone."""
    from resident_engine.common import decrypt  # noqa: PLC0415
    out, pids = [], set(partner_ids)
    async for u in db.users.find({"id": {"$in": list(user_ids)}, "status": {"$nin": ["disabled", "archived"]}}, {"_id": 0, "id": 1, "name": 1, "role": 1, "mobile_phone_number": 1, "partner_id": 1}):
        if u.get("mobile_phone_number"):
            out.append((u["id"], u.get("name"), u["mobile_phone_number"], "partner" if u.get("role") == "partner_user" else "staff"))
        elif u.get("partner_id"):
            pids.add(u["partner_id"])
    async for p in db.par_partners.find({"id": {"$in": list(pids)}, "status": {"$ne": "inactive"}}, {"_id": 0, "id": 1, "first_name": 1, "last_name": 1, "phone": 1}):
        if p.get("phone"):
            out.append((p["id"], f"{p.get('first_name', '')} {p.get('last_name', '')}".strip(), p["phone"], "partner"))
    async for r in db.re_residents.find({"id": {"$in": list(resident_ids)}}, {"_id": 0, "id": 1, "first_name": 1, "last_name": 1, "mobile_phone_enc": 1}):
        if r.get("mobile_phone_enc"):
            out.append((r["id"], f"{r.get('first_name', '')} {r.get('last_name', '')}".strip(), decrypt(r["mobile_phone_enc"]), "resident"))
    seen, uniq = set(), []
    for row in out:
        if row[2] not in seen:
            seen.add(row[2])
            uniq.append(row)
    return uniq


async def _send(db, rows: list, msg: str, category: str, trigger: str, actor: dict, related: dict) -> None:
    from sms_engine import SmsNotificationEngine  # noqa: PLC0415
    eng = SmsNotificationEngine(db)
    for rid, name, phone, kind in rows:
        try:
            await eng.send(recipient_phone=phone, recipient_name=name, recipient_user_id=rid, recipient_kind=kind, message_body=msg,
                           category=category, trigger=trigger, related_entity=related, actor_email=(actor or {}).get("email"))
        except Exception:  # noqa: BLE001
            log.exception("[sch_sms] text to %s failed", rid)


def text_people(db, *, msg: str, category: str, trigger: str, actor: dict, related: dict, user_ids=(), partner_ids=(), resident_ids=(), skip=()) -> None:
    """Fire-and-forget: the request never waits on the phone gateway."""
    async def run():
        rows = [x for x in await _phones(db, set(user_ids) - set(skip), set(partner_ids) - set(skip), set(resident_ids)) if x[0] not in set(skip)]
        if rows:
            await _send(db, rows, msg, category, trigger, actor, related)
    t = asyncio.create_task(run())
    _BG.add(t)
    t.add_done_callback(_BG.discard)


def _at(iso: str) -> str:
    return datetime.fromisoformat(iso.replace("Z", "+00:00")).astimezone(ZoneInfo("America/New_York")).strftime("%-I:%M %p")


async def send_reminders(db, now: datetime) -> int:
    """Run by the 15-minute SMS cron: one text per assignee about an hour before a calendar event or timed action item starts."""
    lo, hi = (now + timedelta(minutes=10)).isoformat(), (now + timedelta(minutes=75)).isoformat()
    sys_actor, n = {"name": "System", "email": None}, 0
    async for ev in db.sch_events.find({"status": "active", "start_time": {"$gt": lo, "$lte": hi}, "reminder_sent_at": {"$exists": False}}, {"_id": 0}):
        if not (await db.sch_events.update_one({"id": ev["id"], "reminder_sent_at": {"$exists": False}}, {"$set": {"reminder_sent_at": now.isoformat()}})).modified_count:
            continue
        rows = await _phones(db, ev.get("assigned_staff_ids") or [], [ev["partner_id"]] if ev.get("partner_id") else [], ev.get("assigned_resident_ids") or [])
        await _send(db, rows, f"TEA reminder: \"{(ev.get('title') or 'Calendar event')[:60]}\" starts at {_at(ev['start_time'])} (in about an hour).",
                    "event_reminder", "event_reminder", sys_actor, {"type": "sch_event", "id": ev["id"]})
        n += len(rows)
    async for it in db.sch_comm_items.find({"all_day": {"$ne": True}, "done": {"$ne": True}, "archived": {"$ne": True}, "deleted": {"$ne": True},
                                            "start_time": {"$gt": lo, "$lte": hi}, "reminder_sent_at": {"$exists": False}}, {"_id": 0}):
        if not (await db.sch_comm_items.update_one({"id": it["id"], "reminder_sent_at": {"$exists": False}}, {"$set": {"reminder_sent_at": now.isoformat()}})).modified_count:
            continue
        c = await db.sch_comm_cards.find_one({"id": it["card_id"], "archived": {"$ne": True}}, {"_id": 0, "title": 1, "member_ids": 1, "sms_muted_ids": 1})
        if not c:
            continue
        muted = set(c.get("sms_muted_ids") or [])
        rows = await _phones(db, [m for m in c["member_ids"] if m not in muted])
        await _send(db, rows, f"TEA reminder: \"{it['title'][:60]}\" on \"{c['title'][:40]}\" starts at {_at(it['start_time'])} (in about an hour).",
                    "comm_reminder", "event_reminder", sys_actor, {"type": "comm_item", "id": it["id"]})
        n += len(rows)
    return n
