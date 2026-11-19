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
    "paycheck": "Turn in your paycheck stub from last Friday to staff or upload it in your portal.",
    "rent_pact": "Pay last Friday's Rent and PACT Fee (turn in your paycheck so it can be split).",
    "loc": "Pay something toward your line of credit every week (any amount from your paycheck or a payment to staff).",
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
    from .c2c_review import overrides  # noqa: PLC0415
    for rid, rev in (await overrides(db, rids)).items():  # staff-reviewed pills count as green (no warning line, no NCN)
        out.setdefault(rid, {}).update({k: True for k in rev})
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


def warning_sms(deadline: str) -> str:
    return f"TEA: You have a Compliance Notice that needs your review. Open your PACT Life Pass portal to see what to fix by {_nice(deadline)}."


def ncn_sms(deadline: str) -> str:
    return f"TEA: Your compliance deadline of {_nice(deadline)} has passed. Open your PACT Life Pass portal to review your NCN (Non Compliance Notice)."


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
               "sms_text": warning_sms(body.deadline), "sms_status": "sending", "status": "pending", "acknowledged_at": None}
        await db[WARN].update_many({"resident_id": rid, "status": "pending"}, {"$set": {"status": "replaced", "replaced_by": doc["id"]}})  # newest deadline wins, never charged twice
        await db[WARN].insert_one({**doc})
        docs.append(doc)
        out.append({"resident_id": rid, "name": name, "status": "sending", "red": len(red)})

    async def go():
        for d in docs:
            try:
                st = await _send(db, d["resident_id"], d["resident_name"], d["sms_text"], user.get("email"), "ncn_board_warning")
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
            st = await _send(db, d["resident_id"], d["resident_name"], ncn_sms(d["deadline"]), (d.get("sent_by") or {}).get("email"), "ncn_board_warning_ncn")
        except Exception as e:  # noqa: BLE001
            st = f"failure: {e}"[:80]
        await db[WARN].update_one({"id": d["id"]}, {"$set": {"status": "charged", "enforced_at": now.isoformat(), "charged": still, "penalty_ids": pens,
                                                             "total": total, "ncn_message": msg, "ncn_sms_status": st, "ncn_acknowledged_at": None}})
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


def _items(keys: list) -> list:
    return [{"key": k, "label": LABELS[k], "fix": FIX[k]} for k in keys]


def _portal_view(w: dict) -> dict:
    fees = len([k for k in w.get("red", []) if k in CHARGEABLE])
    return {"id": w["id"], "deadline": w["deadline"], "deadline_label": _nice(w["deadline"]), "sent_at": w["sent_at"], "status": w["status"],
            "red": _items(w.get("red", [])), "green": ["No NCN" if k == "ncn" else LABELS[k] for k in w.get("green", [])],
            "fee_each": NCN_AMOUNT, "max_total": round(fees * NCN_AMOUNT, 2), "acknowledged_at": w.get("acknowledged_at"),
            "ncn": {"charged": _items(w.get("charged", [])), "total": w.get("total", 0), "at": w.get("enforced_at"), "acknowledged_at": w.get("ncn_acknowledged_at")}
            if w.get("status") == "charged" else None}


async def portal_notices(db, rid: str) -> dict:
    """Home: notices not yet acknowledged. Banner: an acknowledged warning whose deadline is still ahead. More: acknowledged, still-open warnings."""
    ws = [_portal_view(w) for w in await db[WARN].find({"resident_id": rid, "status": {"$in": ["pending", "enforcing", "charged"]}}, {"_id": 0}).sort("sent_at", -1).to_list(20)]
    home = [w for w in ws if (w["status"] == "pending" and not w["acknowledged_at"]) or (w["ncn"] and not w["ncn"]["acknowledged_at"])]
    more = [w for w in ws if w["status"] == "pending" and w["acknowledged_at"]]
    return {"home": home, "more": more, "banner": {"deadline": more[0]["deadline"], "deadline_label": more[0]["deadline_label"], "count": len(more[0]["red"])} if more else None}


async def acknowledge(db, rid: str, wid: str, kind: str) -> dict:
    field = "ncn_acknowledged_at" if kind == "ncn" else "acknowledged_at"
    q = {"id": wid, "resident_id": rid, "status": "charged" if kind == "ncn" else "pending"}
    res = await db[WARN].update_one({**q, field: None}, {"$set": {field: datetime.now(ET).isoformat()}})
    if not res.matched_count and not await db[WARN].find_one(q, {"_id": 1}):
        raise HTTPException(status_code=404, detail="Notice not found")
    return await portal_notices(db, rid)


async def sms_states(db, rids: list) -> dict:
    """NCN board SMS pill: red = notice sent, not acknowledged; green = acknowledged in the last 24h; blue = neither."""
    cut = datetime.now(ET) - timedelta(hours=24)
    at = lambda x: datetime.fromisoformat(x) if x else None  # noqa: E731
    out = {}
    async for w in db[WARN].find({"resident_id": {"$in": rids}, "status": {"$in": ["pending", "enforcing", "charged", "cleared"]}},
                                 {"_id": 0, "resident_id": 1, "status": 1, "acknowledged_at": 1, "ncn_acknowledged_at": 1}):
        rid, st = w["resident_id"], out.get(w["resident_id"])
        if (w["status"] == "pending" and not w.get("acknowledged_at")) or (w["status"] == "charged" and not w.get("ncn_acknowledged_at")):
            out[rid] = "red"
        elif st != "red" and any(t and t >= cut for t in (at(w.get("acknowledged_at")), at(w.get("ncn_acknowledged_at")))):
            out[rid] = "green"
    return out
