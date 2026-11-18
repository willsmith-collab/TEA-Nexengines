"""Heads-up texts for the Scheduler: new Communications messages / action items and calendar events / tasks reach the people on them."""
import asyncio
import logging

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
