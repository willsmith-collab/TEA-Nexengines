"""SMS control panel: who gets texts (on/off, STOP/START), the sent log (every text incl. skipped), delivery callbacks from
SMSGate, and simple automatic rules (weekly dues reminder, check-in due, sit-down session, NCN notice) with quiet hours.
Every send still goes through SmsNotificationEngine.send, which checks the switch and writes one log row."""
import asyncio
import csv
import hmac
import io
import logging
import os
import re
import secrets
from datetime import datetime, timedelta, timezone
from typing import List, Optional
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Depends, Header, HTTPException, Request
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field

from resident_engine.access import has
from resident_engine.common import decrypt
from sms_engine import is_valid_e164, normalize_e164

log = logging.getLogger("sms_panel")
ET = ZoneInfo("America/New_York")
LOG, PREFS, RULES, META = "sms_dispatch_audit", "sms_recipients", "sms_rules", "sms_settings"
STOP_WORDS = {"STOP", "STOPALL", "UNSUBSCRIBE", "CANCEL", "END", "QUIT"}
START_WORDS = {"START", "UNSTOP", "YES"}
TRIGGERS = {
    "dues_reminder": {"label": "Weekly dues reminder", "day": 0, "time": "18:00", "event": False,
                      "message": "Hi {first_name}, reminder: this week's rent ($175) and case management ($125) are due."},
    "checkin_due": {"label": "Check-in due", "day": 5, "time": "10:00", "event": False,
                    "message": "Hi {first_name}, your weekly check-in is due. Please complete it today."},
    "sitdown_session": {"label": "Sit-down session", "day": 1, "time": "09:00", "event": False,
                        "message": "Hi {first_name}, reminder: your weekly sit-down session is coming up."},
    "fin_admin_friday": {"label": "Financial Admin · Friday PACT recap", "day": 5, "time": "17:00", "event": False, "staff": True,
                         "message": "Hi {first_name}, {recap}"},
    "pact_owed": {"label": "PACT still owed · Wednesday nudge", "day": 3, "time": "13:00", "event": False,
                  "message": "Hi {first_name}, your PACT Fee for the week ending {week} still has ${amount} unpaid. Please pay before Friday."},
    "ncn_notice": {"label": "NCN notice", "day": None, "time": None, "event": True,
                   "message": "Hi {first_name}, a Non-Compliance Notice was recorded on your file. Please see staff."},
}
TRIGGER_OF = {"direct_message": "manual", **{k: k for k in TRIGGERS}, "comm_message": "comm_board", "comm_item": "comm_board", "comm_resolver": "comm_board",
              "calendar_task": "calendar_assign", "calendar_event": "calendar_assign", "event_reminder": "event_reminder", "comm_reminder": "event_reminder"}
SENT = {"sent", "queued", "accepted", "pending"}
FAILED = {"failure", "gateway_error", "invalid_phone", "no_gateway", "failed"}
ENGINE = {}


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def label_status(s: str) -> str:
    if s in SENT:
        return "Sent"
    if s == "delivered":
        return "Delivered"
    if s in FAILED:
        return "Failed"
    return {"skipped_sms_off": "Skipped - SMS off", "skipped_quiet": "Skipped - quiet hours", "skipped_disabled": "Skipped - SMS disabled",
            "skipped_optout": "Skipped - SMS off", "skipped_no_phone": "Skipped - no phone"}.get(s, s or "—")


def mask(phone: Optional[str]) -> str:
    return f"•••-•••-{phone[-4:]}" if phone and len(phone) >= 4 else ""


def quiet(dt: datetime) -> bool:
    h = dt.astimezone(ET).hour
    return h >= 21 or h < 8


def can_log(user) -> bool:
    return bool(user.get("card_grant")) or (user.get("role") not in ("partner_user", "resident") and has(user, "sms_view_log"))


def can_manage(user) -> bool:
    return user.get("card_grant") == "edit" or (user.get("role") not in ("partner_user", "resident") and has(user, "sms_manage"))


async def people(db) -> List[dict]:
    """Residents, staff and partner contacts with a normalized phone (None when missing or invalid)."""
    out = []

    def add(kind, pid, name, raw, extra=None):
        ph = normalize_e164(raw) if raw else None
        out.append({"key": f"{kind}:{pid}", "type": kind, "id": pid, "name": (name or "").strip() or "—", "phone": ph if ph and is_valid_e164(ph) else None,
                    "raw_phone": bool(raw), **(extra or {})})
    async for r in db.re_residents.find({"status": {"$ne": "archived"}}, {"_id": 0, "id": 1, "first_name": 1, "last_name": 1, "mobile_phone_enc": 1, "phase": 1, "status": 1}):
        try:
            ph = decrypt(r["mobile_phone_enc"]) if r.get("mobile_phone_enc") else None
        except Exception:  # noqa: BLE001
            ph = None
        add("resident", r["id"], f"{r.get('first_name', '')} {r.get('last_name', '')}", ph, {"phase": r.get("phase"), "first_name": r.get("first_name") or ""})
    async for u in db.users.find({"role": {"$nin": ["partner_user", "resident"]}}, {"_id": 0, "id": 1, "name": 1, "mobile_phone_number": 1, "role": 1, "role_id": 1, "status": 1, "staff_permissions": 1}):
        add("staff", u["id"], u.get("name"), u.get("mobile_phone_number"), {"role": u.get("role"), "role_id": u.get("role_id"), "status": u.get("status"), "perms": u.get("staff_permissions") or [],
                                                                           "first_name": (u.get("name") or "").split(" ")[0]})
    async for p in db.par_partners.find({"status": {"$ne": "voided"}}, {"_id": 0, "id": 1, "first_name": 1, "last_name": 1, "phone": 1}):
        add("partner", p["id"], f"{p.get('first_name', '')} {p.get('last_name', '')}", p.get("phone"))
    return out


async def check_and_tag(db, audit: dict, phone: Optional[str]) -> bool:
    """Called by the engine before any send. Returns False (and marks the row skipped) when this person's SMS is off."""
    audit["trigger"] = audit.get("trigger") or TRIGGER_OF.get(audit.get("category"), "other")
    audit["history"] = [{"status": "queued", "at": audit["at"]}]
    if not phone:
        return True
    phone = normalize_e164(phone) or phone
    pref = await db[PREFS].find_one({"phone": phone}, {"_id": 0})
    if pref and (pref.get("opted_out") or pref.get("sms_on") is False):
        audit["status"] = "skipped_sms_off"
        audit["error"] = "Replied STOP" if pref.get("opted_out") else "SMS switched off for this person"
        return False
    return True


async def audience(db, rule: dict) -> List[dict]:
    if rule.get("trigger") == "fin_admin_friday":  # the Financial Admin role holders + every super admin
        roles = set(await db.sys_roles.distinct("id", {"audience": "staff", "permissions": "financial_admin"}))
        return [p for p in await people(db) if p["type"] == "staff" and p.get("status") != "disabled" and (p.get("role") == "super_admin" or p.get("role_id") in roles or "financial_admin" in p["perms"])]
    if rule.get("trigger") == "pact_owed":
        from finance_engine.fin_admin import pact_owed  # noqa: PLC0415
        owed = await pact_owed(db)
        return [{**p, **owed[p["id"]]} for p in await people(db) if p["type"] == "resident" and p["id"] in owed]
    a = rule.get("audience") or {"kind": "all_residents"}
    res = [p for p in await people(db) if p["type"] == "resident"]
    if a["kind"] == "phase":
        res = [p for p in res if str(p.get("phase")) == str(a.get("value"))]
    elif a["kind"] == "person":
        res = [p for p in res if p["id"] == a.get("value")]
    elif a["kind"] == "partner":
        ids = set(await db.par_assignments.distinct("resident_id", {"partner_id": a.get("value"), "status": "active"}))
        res = [p for p in res if p["id"] in ids]
    return res


def next_slot(rule: dict, now: datetime) -> Optional[datetime]:
    if rule.get("day") is None or not rule.get("time"):
        return None
    hh, mm = (int(x) for x in rule["time"].split(":"))
    loc = now.astimezone(ET)
    d = loc.date() + timedelta(days=(int(rule["day"]) - (loc.weekday() + 1) % 7) % 7)  # day: 0 = Sunday
    slot = datetime(d.year, d.month, d.day, hh, mm, tzinfo=ET)
    return slot if slot > loc else slot + timedelta(days=7)


async def run_rule(db, rule: dict, only: Optional[List[str]] = None) -> dict:
    engine, n = ENGINE["sms"], {"sent": 0, "skipped": 0}
    if quiet(datetime.now(timezone.utc)) and not rule.get("urgent"):
        targets = [p for p in await audience(db, rule) if not only or p["id"] in only]
        for p in targets:
            await engine._audit({"id": secrets.token_hex(16), "category": rule["trigger"], "trigger": rule["trigger"], "recipient_kind": "resident", "recipient_user_id": p["id"],
                                 "recipient_name": p["name"], "recipient_phone": p["phone"], "message_preview": rule["message"][:240], "provider": engine.provider,
                                 "at": _now(), "status": "skipped_quiet", "error": "Quiet hours (9 PM to 8 AM)", "actor_email": "automatic rule"})
        return {"sent": 0, "skipped": len(targets)}
    msg = rule["message"]
    if "{recap}" in msg:
        from finance_engine.fin_admin import friday_text  # noqa: PLC0415
        msg = msg.replace("{recap}", await friday_text(db))
    for p in await audience(db, rule):
        if only and p["id"] not in only:
            continue
        res = await engine.send(recipient_phone=p["phone"], recipient_name=p["name"], recipient_user_id=p["id"], recipient_kind=p["type"],
                                message_body=msg.replace("{first_name}", p.get("first_name") or "there").replace("{name}", p["name"]).replace("{week}", p.get("week") or "").replace("{amount}", f"{p['amount']:,.2f}" if "amount" in p else ""),
                                category=rule["trigger"], actor_email="automatic rule")
        n["sent" if res.get("status") in SENT else "skipped"] += 1
    return n


async def fire_event(db, trigger: str, resident_id: str) -> None:
    """Event triggers (NCN notice): send to this one resident if the rule is on and they are in its audience."""
    rule = await db[RULES].find_one({"trigger": trigger, "enabled": True}, {"_id": 0})
    if rule and "sms" in ENGINE:
        asyncio.create_task(run_rule(db, rule, only=[resident_id]))


class ToggleIn(BaseModel):
    keys: List[str] = Field(min_length=1, max_length=2000)
    on: bool
    note: str = Field(default="", max_length=300)


class RuleIn(BaseModel):
    enabled: bool = False
    audience: dict = {"kind": "all_residents"}
    day: Optional[int] = Field(default=None, ge=0, le=6)
    time: Optional[str] = Field(default=None, pattern=r"^\d{2}:\d{2}$")
    message: str = Field(min_length=1, max_length=480)
    urgent: bool = False


class ConnectIn(BaseModel):
    base_url: str


class ReplyIn(BaseModel):
    phone: str
    text: str


def build(db, get_user, sms_engine) -> APIRouter:
    ENGINE["sms"] = sms_engine
    r = APIRouter(prefix="/sms", tags=["sms"])

    def need(ok: bool):
        if not ok:
            raise HTTPException(status_code=403, detail="You don't have access to SMS")

    def sa(user):
        need(user.get("role") == "super_admin")

    async def lasts() -> dict:
        return {g["_id"]: g async for g in db[LOG].aggregate([{"$sort": {"at": -1}}, {"$group": {"_id": "$recipient_phone", "at": {"$first": "$at"}, "status": {"$first": "$status"}}}])}

    @r.get("/me")
    async def me(user=Depends(get_user)):
        return {"view_log": can_log(user), "manage": can_manage(user), "rules": user.get("role") == "super_admin"}

    @r.get("/people")
    async def list_people(user=Depends(get_user)):
        need(can_manage(user) or bool(user.get("card_grant")))
        prefs = {p["phone"]: p async for p in db[PREFS].find({}, {"_id": 0})}
        last = await lasts()
        out = []
        for p in await people(db):
            pr, ls = prefs.get(p["phone"]) or {}, last.get(p["phone"]) or {}
            state = "no_phone" if not p["phone"] else "off" if pr.get("opted_out") or pr.get("sms_on") is False else "on"
            out.append({**p, "phone_display": p["phone"] or "", "state": state, "opted_out": bool(pr.get("opted_out")), "reason": pr.get("reason"),
                        "changed_by": pr.get("changed_by"), "changed_at": pr.get("changed_at"), "note": pr.get("note"), "invalid_phone": p["raw_phone"] and not p["phone"],
                        "last_at": ls.get("at"), "last_status": label_status(ls.get("status")) if ls else None})
        return {"people": sorted(out, key=lambda x: x["name"].lower())}

    @r.post("/people/toggle")
    async def toggle(body: ToggleIn, user=Depends(get_user)):
        need(can_manage(user))
        by = {p["key"]: p for p in await people(db)}
        who, ts, done, blocked = {"name": user.get("name") or user.get("email"), "email": user.get("email")}, _now(), 0, []
        for k in body.keys:
            p = by.get(k)
            if not p or not p["phone"]:
                blocked.append({"key": k, "reason": "No phone"})
                continue
            cur = await db[PREFS].find_one({"phone": p["phone"]}, {"_id": 0}) or {}
            if cur.get("opted_out") and body.on:
                blocked.append({"key": k, "reason": "They must reply START"})
                continue
            await db[PREFS].update_one({"phone": p["phone"]}, {"$set": {"phone": p["phone"], "sms_on": body.on, "reason": None if body.on else "Switched off by staff",
                                                                         "changed_by": who, "changed_at": ts, "note": body.note.strip() or None},
                                                               "$push": {"history": {"on": body.on, "by": who, "at": ts, "note": body.note.strip()}}}, upsert=True)
            done += 1
        return {"changed": done, "blocked": blocked}

    def log_q(q, status, type_, trigger, date_from, date_to, person):
        flt = {}
        if q:
            rx = re.escape(q)
            flt["$or"] = [{"recipient_name": {"$regex": rx, "$options": "i"}}, {"recipient_phone": {"$regex": re.escape("".join(c for c in q if c.isdigit()) or q)}}]
        if status:
            flt["status"] = {"$in": {"sent": list(SENT), "delivered": ["delivered"], "failed": list(FAILED), "skipped": ["skipped_sms_off", "skipped_optout", "skipped_quiet", "skipped_disabled", "skipped_no_phone"]}.get(status, [status])}
        if type_:
            flt["recipient_kind"] = {"$in": ["staff"] if type_ == "staff" else ["resident"] if type_ == "resident" else ["partner"] if type_ == "partner" else [type_]}
        if trigger:
            flt["$and"] = [{"$or": [{"trigger": trigger}, {"category": {"$in": [k for k, v in TRIGGER_OF.items() if v == trigger]}}]}] if trigger != "other" else [{"category": {"$nin": list(TRIGGER_OF)}}]
        if date_from or date_to:
            flt["at"] = {**({"$gte": date_from} if date_from else {}), **({"$lte": f"{date_to}T23:59:59.999999+00:00"} if date_to else {})}
        if person:
            flt["recipient_phone"] = person
        return flt

    async def log_rows(user, flt, limit=500):
        all_people = [p for p in await people(db) if p["phone"]]
        kinds = {p["phone"]: p["type"] for p in all_people}
        names = {p["phone"]: p["name"] for p in all_people}
        show = can_manage(user)
        out = []
        async for x in db[LOG].find(flt, {"_id": 0}).sort("at", -1).limit(limit):
            hist = list(x.get("history") or [])
            if not hist or hist[0].get("status") != x.get("status") and not any(h.get("status") == x.get("status") for h in hist):
                hist.insert(1 if hist else 0, {"status": x.get("status"), "at": x.get("at")})
            hist = [{**h, "label": "Queued" if h.get("status") == "queued" else label_status(h.get("status"))} for h in hist]
            out.append({"id": x["id"], "at": x.get("at"), "name": x.get("recipient_name") or names.get(x.get("recipient_phone")) or "—", "type": kinds.get(x.get("recipient_phone")) or x.get("recipient_kind") or "contact",
                        "phone": x.get("recipient_phone") if show else mask(x.get("recipient_phone")), "message": x.get("message_preview") or "",
                        "status": label_status(x.get("status")), "raw_status": x.get("status"), "reason": x.get("error"), "sent_by": x.get("actor_email") or "system",
                        "trigger": x.get("trigger") or TRIGGER_OF.get(x.get("category"), "other"), "category": x.get("category"), "history": hist})
        return out

    @r.get("/log")
    async def sent_log(q: str = "", status: str = "", type: str = "", trigger: str = "", date_from: str = "", date_to: str = "", person: str = "", user=Depends(get_user)):  # noqa: A002
        need(can_log(user))
        return {"rows": await log_rows(user, log_q(q, status, type, trigger, date_from, date_to, person)), "triggers": ["manual", *TRIGGERS, "other"]}

    @r.get("/log.csv")
    async def export(q: str = "", status: str = "", type: str = "", trigger: str = "", date_from: str = "", date_to: str = "", user=Depends(get_user)):  # noqa: A002
        need(can_log(user))
        buf = io.StringIO()
        w = csv.writer(buf)
        w.writerow(["date_time", "name", "type", "phone", "message", "status", "reason", "trigger", "sent_by"])
        for x in await log_rows(user, log_q(q, status, type, trigger, date_from, date_to, ""), limit=20000):
            w.writerow([x["at"], x["name"], x["type"], x["phone"], x["message"], x["status"], x["reason"] or "", x["trigger"], x["sent_by"]])
        return StreamingResponse(iter([buf.getvalue()]), media_type="text/csv", headers={"Content-Disposition": "attachment; filename=sms-log.csv"})

    async def mark(mid: str, status: str, reason: Optional[str], at: str):
        upd = {"$set": {"status": status, **({"error": reason} if reason else {})}, "$push": {"history": {"status": status, "at": at, **({"reason": reason} if reason else {})}}}
        res = await db[LOG].update_one({"$or": [{"id": mid}, {"provider_message_id": mid}]}, upd)
        await db.sms_message_logs.update_one({"$or": [{"id": mid}, {"provider_message_id": mid}]}, {"$set": upd["$set"]})
        return res.modified_count

    async def opt(phone: str, text: str, at: str) -> Optional[str]:
        word = (text or "").strip().upper().split(" ")[0] if text else ""
        if word in STOP_WORDS:
            await db[PREFS].update_one({"phone": phone}, {"$set": {"phone": phone, "sms_on": False, "opted_out": True, "reason": "Replied STOP", "changed_by": {"name": "Replied STOP"}, "changed_at": at},
                                                          "$push": {"history": {"on": False, "by": {"name": "Replied STOP"}, "at": at}}}, upsert=True)
            return "opted_out"
        if word in START_WORDS:
            await db[PREFS].update_one({"phone": phone}, {"$set": {"phone": phone, "sms_on": True, "opted_out": False, "reason": "Replied START", "changed_by": {"name": "Replied START"}, "changed_at": at},
                                                          "$push": {"history": {"on": True, "by": {"name": "Replied START"}, "at": at}}}, upsert=True)
            return "opted_in"
        return None

    async def inbound(phone_raw: str, text: str, at: str) -> Optional[str]:
        phone = normalize_e164(phone_raw) or phone_raw
        await db.sms_message_logs.insert_one({"id": secrets.token_hex(16), "direction": "inbound", "provider": sms_engine.provider, "recipient_phone": phone,
                                              "message_preview": (text or "")[:240], "status": "received", "at": at})
        return await opt(phone, text, at)

    @r.post("/webhook/{token}")
    async def webhook(token: str, request: Request):
        conf = await db[META].find_one({"key": "webhook"}, {"_id": 0}) or {}
        if not conf.get("token") or not hmac.compare_digest(token, conf["token"]):
            raise HTTPException(status_code=401, detail="Unauthorized")
        raw = await request.body()
        key = os.environ.get("SMSGATE_WEBHOOK_SIGNING_KEY")
        if key:
            sig = hmac.new(key.encode(), raw + request.headers.get("x-timestamp", "").encode(), "sha256").hexdigest()
            if not hmac.compare_digest(sig, request.headers.get("x-signature", "")):
                raise HTTPException(status_code=401, detail="Bad signature")
        try:
            ev = await request.json()
        except Exception:  # noqa: BLE001
            raise HTTPException(status_code=400, detail="Invalid body") from None
        p, kind, at = ev.get("payload") or {}, ev.get("event"), _now()
        if kind == "sms:delivered":
            await mark(p.get("messageId") or "", "delivered", None, p.get("deliveredAt") or at)
        elif kind == "sms:failed":
            await mark(p.get("messageId") or "", "failed", p.get("reason") or "Not delivered", p.get("failedAt") or at)
        elif kind == "sms:received":
            await inbound(p.get("sender") or p.get("phoneNumber") or "", p.get("message") or "", p.get("receivedAt") or at)
        return {"ok": True}

    @r.get("/webhooks")
    async def webhook_status(user=Depends(get_user)):
        sa(user)
        conf = await db[META].find_one({"key": "webhook"}, {"_id": 0, "token": 0}) or {}
        return {"connected": bool(conf.get("registered")), "base_url": conf.get("base_url"), "registered_at": conf.get("registered_at"), "provider": sms_engine.provider}

    @r.post("/webhooks/connect")
    async def connect(body: ConnectIn, user=Depends(get_user)):
        """Ask SMSGate to send delivered / failed / incoming-text callbacks to this app."""
        sa(user)
        if sms_engine.provider != "smsgate_cloud":
            raise HTTPException(status_code=409, detail="SMSGate Cloud isn't configured")
        import httpx  # noqa: PLC0415
        conf = await db[META].find_one({"key": "webhook"}, {"_id": 0}) or {}
        token = conf.get("token") or secrets.token_urlsafe(24)
        url = f"{body.base_url.rstrip('/')}/api/sms/webhook/{token}"
        auth, done = httpx.BasicAuth(sms_engine.smsgate_username, sms_engine.smsgate_password), []
        async with httpx.AsyncClient(timeout=15) as c:
            for ev in ("sms:delivered", "sms:failed", "sms:received"):
                res = await c.post(f"{sms_engine.smsgate_base_url}/webhooks", json={"id": f"tea-{ev.split(':')[1]}", "url": url, "event": ev}, auth=auth)
                if res.status_code >= 300:
                    raise HTTPException(status_code=502, detail=f"SMSGate refused the {ev} callback (HTTP {res.status_code})")
                done.append(ev)
        await db[META].update_one({"key": "webhook"}, {"$set": {"key": "webhook", "token": token, "base_url": body.base_url, "registered": done, "registered_at": _now()}}, upsert=True)
        return {"connected": True, "events": done}

    @r.post("/simulate-reply")
    async def simulate(body: ReplyIn, user=Depends(get_user)):
        """Super admin test: pretend this phone texted us (e.g. STOP / START)."""
        sa(user)
        return {"result": await inbound(body.phone, body.text, _now())}

    @r.get("/rules")
    async def rules(user=Depends(get_user)):
        need(can_manage(user))
        saved = {x["trigger"]: x async for x in db[RULES].find({}, {"_id": 0})}
        now = datetime.now(timezone.utc)
        out = []
        for k, d in TRIGGERS.items():
            x = {"trigger": k, "label": d["label"], "event": d["event"], "enabled": False, "audience": {"kind": "all_residents"}, "day": d["day"], "time": d["time"],
                 "message": d["message"], "urgent": False, **saved.get(k, {})}
            ns = next_slot(x, now)
            x["next_at"] = ns.isoformat() if ns and x["enabled"] else None
            out.append(x)
        return {"rules": out, "quiet_hours": "9 PM to 8 AM Eastern"}

    @r.put("/rules/{trigger}")
    async def save_rule(trigger: str, body: RuleIn, user=Depends(get_user)):
        sa(user)
        if trigger not in TRIGGERS:
            raise HTTPException(status_code=404, detail="Unknown trigger")
        if body.audience.get("kind") not in ("all_residents", "phase", "person", "partner", "fin_admin", "pact_owed"):
            raise HTTPException(status_code=422, detail="Pick who gets it")
        if not TRIGGERS[trigger]["event"]:
            if body.day is None or not body.time:
                raise HTTPException(status_code=422, detail="Pick a day and time")
            if quiet(datetime(2026, 1, 4, *(int(v) for v in body.time.split(":")), tzinfo=ET)) and not body.urgent:
                raise HTTPException(status_code=422, detail="That time is inside quiet hours (9 PM to 8 AM). Pick another time or mark it urgent.")
        doc = {"trigger": trigger, **body.model_dump(), "updated_by": user.get("email"), "updated_at": _now()}
        await db[RULES].update_one({"trigger": trigger}, {"$set": doc}, upsert=True)
        return doc

    @r.get("/rules/{trigger}/preview")
    async def preview(trigger: str, user=Depends(get_user)):
        need(can_manage(user))
        if trigger not in TRIGGERS:
            raise HTTPException(status_code=404, detail="Unknown trigger")
        rule = await db[RULES].find_one({"trigger": trigger}, {"_id": 0}) or {"trigger": trigger, "audience": {"kind": "all_residents"}, "day": TRIGGERS[trigger]["day"], "time": TRIGGERS[trigger]["time"]}
        prefs = {p["phone"]: p async for p in db[PREFS].find({}, {"_id": 0})}
        rows = []
        for p in await audience(db, rule):
            pr = prefs.get(p["phone"]) or {}
            st = "No phone" if not p["phone"] else "Skipped - SMS off" if pr.get("opted_out") or pr.get("sms_on") is False else "Will get it"
            rows.append({"name": p["name"], "phone": p["phone"] if can_manage(user) else mask(p["phone"]), "status": st})
        ns = next_slot(rule, datetime.now(timezone.utc))
        return {"next_at": ns.isoformat() if ns else None, "people": rows, "will_send": sum(1 for x in rows if x["status"] == "Will get it")}

    @r.post("/cron/sms-rules", status_code=202)
    async def cron(request: Request, authorization: str = Header(default=""), x_webhook_id: str = Header(default="")):
        # Cron endpoints must ack 2xx immediately; enqueue/background the actual work.
        if not authorization.startswith("Bearer ") or not hmac.compare_digest(authorization[7:], os.environ["WEBHOOK_CRON_SECRET"]):
            raise HTTPException(status_code=401, detail="Unauthorized")
        try:
            body = await request.json()
        except Exception:  # noqa: BLE001
            body = {}
        if not isinstance(body, dict):
            raise HTTPException(status_code=400, detail="Invalid body")
        run_key = x_webhook_id or body.get("run_id") or _now()
        res = await db[META].update_one({"key": f"cron:{run_key}"}, {"$setOnInsert": {"key": f"cron:{run_key}", "at": _now()}}, upsert=True)
        if res.upserted_id is None:
            return {"accepted": True, "duplicate": True}

        async def work():
            from data_sync import mirror_on  # noqa: PLC0415
            if await mirror_on(db):  # a preview that copies live nightly: live sends these texts, so the preview stays quiet
                return
            now = datetime.now(timezone.utc)
            from sch_engine.transport import tick as transport_tick  # noqa: PLC0415
            try:
                log.info("transport texts: %s", await transport_tick(db, now))
            except Exception:  # noqa: BLE001
                log.exception("transport texts failed")
            from finance_engine.c2c_trend import morning  # noqa: PLC0415
            try:
                log.info("ncn compliance snapshot: %s", await morning(db, now))
            except Exception:  # noqa: BLE001
                log.exception("ncn compliance snapshot failed")
            from finance_engine.c2c_warn import enforce  # noqa: PLC0415
            try:
                log.info("compliance deadlines enforced: %s", await enforce(db, now))
            except Exception:  # noqa: BLE001
                log.exception("compliance deadline enforcement failed")
            from sch_engine.sms_notify import send_reminders  # noqa: PLC0415
            try:
                log.info("event reminders sent: %s", await send_reminders(db, now))
            except Exception:  # noqa: BLE001
                log.exception("event reminders failed")
            async for rule in db[RULES].find({"enabled": True}, {"_id": 0}):
                if TRIGGERS.get(rule["trigger"], {}).get("event"):
                    continue
                slot = next_slot(rule, now) - timedelta(days=7)  # the most recent slot
                if now - slot > timedelta(minutes=60) or rule.get("last_slot") == slot.isoformat():
                    continue
                claim = await db[RULES].update_one({"trigger": rule["trigger"], "last_slot": {"$ne": slot.isoformat()}}, {"$set": {"last_slot": slot.isoformat()}})
                if claim.modified_count:
                    n = await run_rule(db, rule)
                    log.info("sms rule %s ran: %s", rule["trigger"], n)
        asyncio.create_task(work())
        return {"accepted": True}

    return r
