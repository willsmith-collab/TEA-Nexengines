"""Sit-down session helpers: 'Fix with me' steps for one check-in area, and 'Is this a glitch?' which re-reads the raw records behind it."""
import asyncio
import json
import logging
import os
import re
import uuid
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

from fastapi import HTTPException

from finance_engine.paychecks_owed import owed_rows

PLATFORM = ("You help staff of The Exchange Alliance (TEA), a recovery-housing program, during a one-hour sit-down session with a resident. "
            "The session window has steps: Conversation, Money (Log paycheck with the resident, owed paychecks, rent), Work schedule (pick each "
            "day's shift on the time boxes, then Submit schedule), Pillars (assign / verify with AI reply styles), Life on campus (incidents, memos — use Close memo with a reason on each memo, "
            "room, intake), Weekly review (AI review, Save), Submit. Every item can be fixed inline in that step or given a short note on why not.")
HELP_SYS = PLATFORM + (" Given one item and its raw records, reply ONLY with JSON {\"steps\": [...], \"say\": \"...\"}: 2-5 short imperative steps "
                       "using the session's own buttons, fastest path first, and one sentence staff can say to the resident. No markdown.")
DIAG_SYS = PLATFORM + (" Decide if the item's status is a REAL issue for this resident or a SYSTEM GLITCH (the records show it is actually done, "
                       "or the card reads the wrong data, or the numbers contradict). Reply ONLY with JSON {\"verdict\": \"real\"|\"glitch\", "
                       "\"reason\": \"one or two plain sentences\", \"evidence\": [\"short fact from the records\", ...]}. Base it only on the records.")


def _slim(rows, keys):
    return [{k: r.get(k) for k in keys if r.get(k) not in (None, "", [])} for r in rows]


async def evidence(db, rec: dict, area: dict) -> dict:
    """The raw records behind one area, kept small enough to show and to send to the AI."""
    rid, key = rec["resident_id"], area["key"]
    today = datetime.now(ZoneInfo("America/New_York")).date()
    next_mon = (today + timedelta(days=7 - today.weekday())).isoformat()
    q = {"resident_id": rid}
    out = {"area": area["label"], "card_says": area["text"], "complete": area["ok"]}
    if key == "questions":
        out["answers_saved"] = len(rec.get("answers") or [])
    elif key == "review":
        out["reviews"] = [v async for v in db.re_resident_reviews.find(q, {"_id": 0, "reviewed_at": 1, "reviewed_by": 1}).sort("reviewed_at", -1).limit(3)]
        out["checkin_date"] = rec["checkin_date"]
    elif key == "schedule":
        out["next_week_starts"] = next_mon
        out["saved_work_week"] = await db.re_work_weeks.find_one({**q, "week_start": next_mon}, {"_id": 0, "days": 1, "submitted_at": 1, "submitted_by": 1})
        out["legacy_schedule"] = bool(await db.resident_employment_schedules.find_one({**q, "week_identifier": next_mon}, {"_id": 1}))
        lo = f"{next_mon}T00:00:00"
        hi = f"{(today + timedelta(days=14 - today.weekday())).isoformat()}T23:59:59"
        out["work_events_next_week"] = _slim(await db.sch_events.find({"assigned_resident_ids": rid, "category": "work", "status": "active", "start_time": {"$gte": lo, "$lte": hi}},
                                                                        {"_id": 0}).to_list(14), ["title", "start_time", "end_time"])
    elif key == "paychecks":
        out["owed_from_invoices"] = _slim(await owed_rows(db, [rid]), ["invoice_number", "period_start", "period_end", "line_pay", "legacy"])
        out["recent_paychecks"] = _slim(await db.fin_paychecks.find(q, {"_id": 0}).sort("created_at", -1).to_list(5), ["pay_period_start", "pay_period_end", "gross_amount", "status", "employer"])
    elif key == "rent":
        out["open_rent_rows"] = _slim(await db.fin_rent_roll.find({**q, "archived": {"$ne": True}, "status": {"$in": ["overdue", "unpaid", "partial", "open"]}}, {"_id": 0}).to_list(10),
                                      ["week_start", "period_start", "amount_due", "amount_paid", "status"])
        bal = {}
        async for t in db.fin_transactions.find({**q, "bucket": "escrow"}, {"_id": 0, "amount": 1, "direction": 1}):
            bal["escrow"] = round(bal.get("escrow", 0) + (t["amount"] if t["direction"] == "credit" else -t["amount"]), 2)
        out["rent_bucket_balance"] = bal.get("escrow", 0)
    elif key == "incidents":
        out["open_incidents"] = _slim(await db.re_incidents.find({"resident_ids": rid, "archived": {"$ne": True}, "status": {"$in": ["open", "in_progress"]}}, {"_id": 0}).to_list(10),
                                      ["incident_type", "status", "occurred_at", "created_at", "summary", "title"])
    elif key == "memos":
        out["open_memos"] = _slim(await db.re_memos.find({**q, "status": "open"}, {"_id": 0}).to_list(10), ["subject", "created_at", "from_resident", "status"])
    elif key == "room":
        out["active_room_assignments"] = _slim(await db.re_room_assignments.find({**q, "status": "active"}, {"_id": 0}).to_list(3), ["room_label", "property_id", "start_date", "status"])
    elif key == "intake":
        out["open_intake_flows"] = _slim(await db.intake_flows.find({**q, "archived": {"$ne": True}, "status": {"$in": ["sent", "in_progress", "awaiting_staff"]}}, {"_id": 0}).to_list(5), ["title", "status", "created_at"])
    elif key == "pillars":
        out["pillar_assignments"] = _slim(await db.re_pillar_assignments.find({**q, "archived": {"$ne": True}}, {"_id": 0}).sort("assigned_at", -1).to_list(8),
                                          ["pillar_id", "week_number", "status", "assigned_at", "staff_response_at"])
    return out


async def ask_json(system: str, text: str, fallback: str | None = None) -> dict:
    """JSON reply from the model; `fallback` = key to put a plain-prose reply under instead of failing."""
    from emergentintegrations.llm.chat import LlmChat, UserMessage  # noqa: PLC0415
    from resident_engine.reviews import MODEL  # noqa: PLC0415
    last = None
    for _ in range(2):  # one retry on a timeout / unparsable reply
        chat = LlmChat(api_key=os.environ["EMERGENT_LLM_KEY"], session_id=f"ss-{uuid.uuid4().hex}", system_message=system).with_model(*MODEL)
        try:
            raw = await asyncio.wait_for(chat.send_message(UserMessage(text=text)), timeout=50)
            m = re.search(r"\{.*\}", raw or "", re.S)
            if not m and fallback and (raw or "").strip():
                return {fallback: raw.strip()}
            return json.loads(m.group(0))
        except Exception as e:  # noqa: BLE001
            last = e
            logging.getLogger("ai").warning("ask_json failed: %s", e)
    raise HTTPException(status_code=502, detail="Couldn't reach the AI right now. Try again in a minute.") from last


async def help_steps(db, rec: dict, area: dict) -> dict:
    ev = await evidence(db, rec, area)
    out = await ask_json(HELP_SYS, json.dumps(ev, default=str)[:6000])
    return {"steps": [str(s) for s in out.get("steps") or []][:5], "say": str(out.get("say") or ""), "evidence": ev}


async def diagnose(db, rec: dict, area: dict, user: dict) -> dict:
    ev = await evidence(db, rec, area)
    if area["ok"]:
        return {"verdict": "real", "reason": "This item is already complete — nothing to fix.", "evidence": [area["text"]], "records": ev, "complete": True}
    out = await ask_json(DIAG_SYS, json.dumps(ev, default=str)[:6000])
    verdict = "glitch" if str(out.get("verdict")).lower() == "glitch" else "real"
    res = {"verdict": verdict, "reason": str(out.get("reason") or ""), "evidence": [str(x) for x in out.get("evidence") or []][:6], "records": ev}
    if verdict == "glitch":
        gid = uuid.uuid4().hex[:12]
        await db.sys_glitch_reports.insert_one({"id": gid, "status": "open", "area": area["key"], "area_label": area["label"], "resident_id": rec["resident_id"],
                                                "checkin_id": rec["id"], "reason": res["reason"], "evidence": res["evidence"], "records": json.loads(json.dumps(ev, default=str)),
                                                "reported_by": user.get("name") or user.get("email"), "at": datetime.now(timezone.utc).isoformat()})
        res["report_id"] = gid
    return res
