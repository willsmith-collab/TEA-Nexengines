"""NCN board compliance warnings: staff tick residents, pick a deadline and each resident gets one text listing their own red pills
(what to do to fix each one) and what they're doing well. After the deadline, every pill still red becomes a $10 NCN on their line of
credit and they get ONE text listing all the infractions and the total. Run by the 15-minute SMS cron."""
import asyncio
import logging
from datetime import date, datetime, timedelta
from typing import List

from fastapi import HTTPException
from pydantic import BaseModel, Field

from .c2c_compliance import ET, NCN_AMOUNT, compliance
from .c2c_trend import LABEL, pills_on
from .common import RESIDENTS, new_id

WARN = "fin_c2c_warnings"
log = logging.getLogger("c2c_warn")
_BG: set = set()
LABELS = {**LABEL, "portal": "Portal", "ncn": "Open NCN"}
FIX = {
    "employed": "Get a job and give staff your employer's name (if you already work, tell staff where).",
    "schedule": "Get this week's work shifts on your schedule (send your work schedule to staff).",
    "paycheck": "Turn in this week's paycheck stub to staff or upload it in your portal.",
    "rent_pact": "Pay your past-due Rent and PACT Fee so your account is current.",
    "checkin": "Complete your weekly check-in in your PACT Life Pass portal.",
    "session": "Meet with your case manager for your weekly sit-down session.",
    "documents": "Sign every document waiting for you (use the link we texted/emailed or your portal).",
    "baseline": "Complete your C2C baseline with your case manager.",
    "portal": "Sign in to your PACT Life Pass portal at least once every 24 hours.",
    "ncn": "Settle your open NCN with staff.",
}
CHARGEABLE = [k for k in FIX if k != "ncn"]  # an open NCN is noted, never charged again


class WarnIn(BaseModel):
    resident_ids: List[str] = Field(min_length=1, max_length=300)
    deadline: str = Field(pattern=r"^\d{4}-\d{2}-\d{2}$")


def _who(u: dict) -> dict:
    return {"id": u.get("id"), "name": u.get("name") or u.get("email"), "email": u.get("email"), "role": u.get("role")}


async def live_pills(db, rids: list) -> dict:
    """{rid: {pill: bool}} right now, same rules as the board (portal = signed in within 24h)."""
    day = datetime.now(ET).date()
    allp = await pills_on(db, day, live=True)
    areas = await compliance(db, rids)
    out = {}
    for rid in rids:
        p = dict(allp.get(rid) or {})
        seen = (areas.get(rid) or {}).get("portal_seen")
        p["portal"] = bool(seen) and (datetime.now(ET) - datetime.fromisoformat(seen)) <= timedelta(hours=24)
        out[rid] = {k: bool(v) for k, v in p.items() if v is not None}
    return out


def _nice(d: str) -> str:
    return date.fromisoformat(d).strftime("%a %b %-d")


def warning_text(first: str, pills: dict, deadline: str) -> str:
    red = [k for k in FIX if pills.get(k) is False]
    green = [k for k in FIX if pills.get(k) is True]
    fees = len([k for k in red if k in CHARGEABLE])
    lines = [f"TEA Compliance Notice · {first}, here is what needs to be fixed by {_nice(deadline)}:"]
    lines += [f"- {LABELS[k]}: {FIX[k]}" for k in red]
    if green:
        lines.append(f"Doing well: {', '.join('No NCN' if k == 'ncn' else LABELS[k] for k in green)}. Keep it up!")
    lines.append(f"Not fixing an item by {_nice(deadline)} may result in an NCN (Non Compliance Notice) for each infraction, with a ${NCN_AMOUNT:,.0f} filing fee "
                 f"per infraction (up to ${fees * NCN_AMOUNT:,.2f}) added to your line of credit. Questions? Talk to your case manager.")
    return "\n".join(lines)


async def _send(db, rid: str, name: str, body: str, actor_email: str, trigger: str) -> str:
    from resident_engine.common import decrypt  # noqa: PLC0415
    from sms_engine import SmsNotificationEngine  # noqa: PLC0415
    res = await db[RESIDENTS].find_one({"id": rid}, {"_id": 0, "mobile_phone_enc": 1})
    phone = decrypt(res["mobile_phone_enc"]) if res and res.get("mobile_phone_enc") else None
    out = await SmsNotificationEngine(db).send(recipient_phone=phone, recipient_name=name, message_body=body, recipient_user_id=rid, recipient_kind="resident",
                                               category="staff_direct", actor_email=actor_email, related_entity={"type": "ncn_board", "id": rid}, trigger=trigger)
    return (out or {}).get("status") or "unknown"


async def send_warnings(db, user: dict, body: WarnIn) -> dict:
    today = datetime.now(ET).date()
    if date.fromisoformat(body.deadline) < today:
        raise HTTPException(status_code=422, detail="Pick a deadline of today or later")
    rids = list(dict.fromkeys(body.resident_ids))
    res = {r["id"]: r async for r in db[RESIDENTS].find({"id": {"$in": rids}}, {"_id": 0, "id": 1, "first_name": 1, "last_name": 1, "mobile_phone_enc": 1})}
    pills = await live_pills(db, list(res))
    out, docs = [], []
    for rid in rids:
        r = res.get(rid)
        if not r:
            out.append({"resident_id": rid, "status": "not_found"})
            continue
        name = f"{r.get('first_name', '')} {r.get('last_name', '')}".strip()
        p = pills.get(rid) or {}
        red = [k for k in FIX if p.get(k) is False]
        if not red:
            out.append({"resident_id": rid, "name": name, "status": "all_green"})
            continue
        if not r.get("mobile_phone_enc"):
            out.append({"resident_id": rid, "name": name, "status": "no_phone"})
            continue
        doc = {"id": new_id(), "resident_id": rid, "resident_name": name, "deadline": body.deadline, "sent_at": datetime.now(ET).isoformat(), "sent_by": _who(user),
               "red": red, "green": [k for k in FIX if p.get(k) is True], "message": warning_text(r.get("first_name") or name, p, body.deadline),
               "sms_status": "sending", "status": "pending"}
        await db[WARN].update_many({"resident_id": rid, "status": "pending"}, {"$set": {"status": "replaced", "replaced_by": doc["id"]}})  # newest deadline wins, never charged twice
        await db[WARN].insert_one({**doc})
        docs.append(doc)
        out.append({"resident_id": rid, "name": name, "status": "sending", "red": len(red)})

    async def go():
        for d in docs:
            try:
                st = await _send(db, d["resident_id"], d["resident_name"], d["message"], user.get("email"), "ncn_board_warning")
            except Exception as e:  # noqa: BLE001
                log.exception("compliance warning failed")
                st = f"failure: {e}"[:80]
            await db[WARN].update_one({"id": d["id"]}, {"$set": {"sms_status": st}})
    t = asyncio.create_task(go())
    _BG.add(t)
    t.add_done_callback(_BG.discard)
    return {"results": out, "sending": len(docs)}


async def enforce(db, now: datetime) -> int:
    """Deadlines that have passed (the ET day is over): one $10 NCN per pill still red, one text with the list and total."""
    from .c2c_compliance import _give_ncn  # noqa: PLC0415
    today = now.astimezone(ET).date().isoformat()
    due = await db[WARN].find({"status": "pending", "deadline": {"$lt": today}}, {"_id": 0}).to_list(500)
    if not due:
        return 0
    pills = await live_pills(db, list({d["resident_id"] for d in due}))
    for d in due:
        claim = await db[WARN].update_one({"id": d["id"], "status": "pending"}, {"$set": {"status": "enforcing"}})
        if not claim.modified_count:
            continue
        p = pills.get(d["resident_id"]) or {}
        still = [k for k in d["red"] if k in CHARGEABLE and p.get(k) is False]
        if not still:
            await db[WARN].update_one({"id": d["id"]}, {"$set": {"status": "cleared", "enforced_at": now.isoformat(), "charged": [], "total": 0}})
            continue
        pens, done = [], []
        try:
            for k in still:
                pens.append(await _give_ncn(db, d["sent_by"], d["resident_id"], f"{LABELS[k]} not fixed by {d['deadline']}", "ncn_board_warning"))
                done.append(k)
        except Exception as e:  # noqa: BLE001
            log.exception("compliance NCN failed for %s", d["resident_id"])
            await db[WARN].update_one({"id": d["id"]}, {"$set": {"status": "error", "error": f"{type(e).__name__}: {e}"[:300], "enforced_at": now.isoformat(),
                                                                 "charged": done, "penalty_ids": pens, "total": round(len(done) * NCN_AMOUNT, 2)}})
            continue
        total = round(len(still) * NCN_AMOUNT, 2)
        first = d["resident_name"].split(" ")[0]
        msg = (f"TEA NCN (Non Compliance Notice) · {first}, your compliance deadline of {_nice(d['deadline'])} has passed and {len(still)} "
               f"item{'s were' if len(still) > 1 else ' was'} not fixed: {', '.join(LABELS[k] for k in still)}. {len(still)} NCN{'s' if len(still) > 1 else ''} "
               f"x ${NCN_AMOUNT:,.2f} filing fee = ${total:,.2f} has been added to your line of credit. Talk to your case manager to get back on track.")
        try:
            st = await _send(db, d["resident_id"], d["resident_name"], msg, (d.get("sent_by") or {}).get("email"), "ncn_board_warning_ncn")
        except Exception as e:  # noqa: BLE001
            st = f"failure: {e}"[:80]
        await db[WARN].update_one({"id": d["id"]}, {"$set": {"status": "charged", "enforced_at": now.isoformat(), "charged": still, "penalty_ids": pens,
                                                             "total": total, "ncn_message": msg, "ncn_sms_status": st}})
    return len(due)


async def history(db, rid: str) -> dict:
    warns = await db[WARN].find({"resident_id": rid}, {"_id": 0, "message": 0, "ncn_message": 0}).sort("sent_at", -1).to_list(10)
    last = await db.sms_dispatch_audit.find_one({"recipient_user_id": rid, "trigger": {"$regex": "^ncn_board"}}, {"_id": 0, "at": 1, "status": 1, "trigger": 1, "message_preview": 1},
                                                sort=[("at", -1)])
    nq = {"resident_id": rid, "voided": {"$ne": True}, "archived": {"$ne": True}}
    ncns = await db["fin_penalties"].find(nq, {"_id": 0, "id": 1, "amount": 1, "reason": 1, "status": 1, "issued_at": 1, "penalty_type": 1}
                                          ).sort("issued_at", -1).to_list(10)
    return {"warnings": [{**w, "red_labels": [LABELS[k] for k in w.get("red", [])], "charged_labels": [LABELS[k] for k in w.get("charged", [])]} for w in warns],
            "last_text": last, "ncns": ncns, "ncn_total": await db["fin_penalties"].count_documents(nq)}
