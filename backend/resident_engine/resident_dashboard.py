"""Tier 3 · Resident Dashboard: the Sanctuary Dashboard pills totaled across every active resident, grouped by the engine
staff work out of (Pillars, Finance, Schedule, Campus). Each pill: who needs action vs. who's done, plus a Needs Help score."""
from datetime import date, datetime, timedelta, timezone
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Depends

from finance_engine.paychecks_owed import owed_rows

from .access import resident_scope
from .common import C

PILLARS = [("PILLAR_1_INNER", "case_mgmt", "Case Mgmt"), ("PILLAR_2_VOCATION", "life_skills", "Life Skills"),
           ("PILLAR_3_SPIRIT", "spiritual", "Spiritual"), ("PILLAR_4_DAILY", "checkin_pillar", "Check-In")]
STATE = {"pending": "Pending response", "resident_submitted": "Needs verification", "staff_assessed": "Verified"}
CARDS = [  # (key, engine, label, window to work it in)
    ("pillar_verification", "Pillars", "Pillar Verification", "pillar_board"), ("pillar_assignment", "Pillars", "Pillar Assignment", "pillar_board"),
    ("case_mgmt", "Pillars", "Case Mgmt", "pillar_board"), ("life_skills", "Pillars", "Life Skills", "pillar_board"),
    ("spiritual", "Pillars", "Spiritual", "pillar_board"), ("checkin_pillar", "Pillars", "Check-In Pillar", "pillar_board"),
    ("review", "Pillars", "Weekly Review", "re_checkins"),
    ("rent", "Finance", "Rent", "fin_rent_roll"), ("money", "Finance", "Money Dashboard", "fin_paychecks"),
    ("schedule", "Schedule", "Next-Week Schedule", "sch_calendar"), ("weekly_checkin", "Schedule", "Weekly Check-In", "re_checkins"),
    ("room", "Campus", "Room Assigned", "re_room_assignments"), ("property", "Campus", "On Property", "campus_residents"),
    ("room_ready", "Campus", "Room Ready · Today", "campus_residents"), ("intake", "Campus", "Intake", "resident_intake"),
    ("incidents", "Campus", "Incidents", "re_incidents"), ("memos", "Campus", "Memos", "re_memos"), ("portal", "Campus", "Portal Access", "campus_residents"),
]
WAIT_DAYS = 7
WEIGHT = {"incidents": 15, "pillar_verification": 8, "pillar_assignment": 6, "schedule": 6, "money": 6, "room_ready": 6, "review": 3, "property": 2}


def _age(ts, today: date):
    return (today - date.fromisoformat(ts[:10])).days if ts else None


def _checkin_text(last, counted_on, ck) -> str:
    """Latest weekly check-in and its state, so a draft or a not-counted one is visible on the card."""
    base = "Never counted" if ck is None else f"Last counted {counted_on} ({ck}d ago)"
    if not last or last["checkin_date"] == counted_on:
        return "Never checked in" if not last else base
    if last["status"] == "draft":
        return f"Last check-in {last['checkin_date']} · saved as draft, not submitted · {base}"
    if not last.get("counted"):
        return f"Last check-in {last['checkin_date']} · submitted, not counted ({last.get('not_counted_reason') or 'too soon'}) · {base}"
    return base


async def compute_pills(db, res: list) -> tuple:
    """Every dashboard pill per resident: {rid: {key: (need, text)}} plus open rent per resident."""
    ids = [x["id"] for x in res]
    q = {"resident_id": {"$in": ids}}
    now_utc = datetime.now(timezone.utc)
    today = now_utc.astimezone(ZoneInfo("America/New_York")).date()
    et_today = today.isoformat()
    next_mon = (today + timedelta(days=7 - today.weekday())).isoformat()
    pa = {}
    async for a in db.re_pillar_assignments.find({**q, "archived": {"$ne": True}}, {"_id": 0, "resident_id": 1, "pillar_id": 1, "status": 1, "staff_response_at": 1, "assigned_at": 1}).sort("assigned_at", 1):
        pa[(a["resident_id"], a["pillar_id"])] = {**a, "verified_at": a.get("staff_response_at") if a["status"] == "staff_assessed" else pa.get((a["resident_id"], a["pillar_id"]), {}).get("verified_at")}
    reviews = {}
    for coll in ("re_resident_reviews", "resident_reviews"):
        async for v in db[coll].find(q, {"_id": 0, "resident_id": 1, "reviewed_at": 1}):
            reviews[v["resident_id"]] = max(reviews.get(v["resident_id"], ""), v.get("reviewed_at") or "")
    rent = {}
    async for x in db.fin_rent_roll.find({**q, "archived": {"$ne": True}, "status": {"$in": ["overdue", "unpaid", "partial", "open"]}}, {"_id": 0, "resident_id": 1, "amount_due": 1}):
        rent.setdefault(x["resident_id"], []).append(x.get("amount_due") or 0)
    sched = {s["resident_id"]: s async for s in db.resident_employment_schedules.find({**q, "week_identifier": next_mon}, {"_id": 0, "resident_id": 1, "weekly_template": 1})}
    async for w in db.re_work_weeks.find({**q, "week_start": next_mon}, {"_id": 0, "resident_id": 1, "days": 1}):  # weeks saved in the new system
        sched[w["resident_id"]] = {"weekly_template": {d["date"]: {"scheduled": True} for d in w.get("days") or []}}
    counted = {c["resident_id"]: c["checkin_date"] async for c in db.re_checkins.find({**q, "counted": True}, {"_id": 0, "resident_id": 1, "checkin_date": 1}).sort("checkin_date", 1)}
    latest = {c["resident_id"]: c async for c in db.re_checkins.find(q, {"_id": 0, "resident_id": 1, "checkin_date": 1, "status": 1, "counted": 1, "not_counted_reason": 1}).sort("checkin_date", 1)}
    owed = {}
    for o in await owed_rows(db, ids):
        owed[o["resident_id"]] = owed.get(o["resident_id"], 0) + 1
    rooms = set(await db.re_room_assignments.distinct("resident_id", {**q, "status": "active"}))
    off = {c["resident_id"]: c for c in await db.re_campus_checkouts.find({**q, "returned_at": None}, {"_id": 0, "resident_id": 1, "destination": 1, "left_at": 1}).to_list(None)}
    rr = {x["resident_id"]: x for x in await db.re_room_ready.find({**q, "date_et": et_today}, {"_id": 0}).to_list(None)}
    intake = {}
    async for f in db.intake_flows.find({**q, "archived": {"$ne": True}, "status": {"$in": ["sent", "in_progress", "awaiting_staff"]}}, {"_id": 0, "resident_id": 1, "status": 1, "title": 1}):
        intake.setdefault(f["resident_id"], []).append(f)
    inc = {}
    async for i in db.re_incidents.find({"resident_ids": {"$in": ids}, "archived": {"$ne": True}, "status": {"$in": ["open", "in_progress"]}}, {"_id": 0, "resident_ids": 1}):
        for rid in i["resident_ids"]:
            inc[rid] = inc.get(rid, 0) + 1
    memos = {}
    async for m in db[C["memos"]].find({**q, "status": "open"}, {"_id": 0, "resident_id": 1}):  # same source as the resident's Memo Board tab
        memos[m["resident_id"]] = memos.get(m["resident_id"], 0) + 1
    seen = {}
    for coll in ("re_portal_tokens", "resident_portal_tokens"):
        async for t in db[coll].find({**q, "last_used_at": {"$ne": None}}, {"_id": 0, "resident_id": 1, "last_used_at": 1}):
            seen[t["resident_id"]] = max(seen.get(t["resident_id"], ""), t["last_used_at"])

    from .mistakes import active_overrides  # noqa: PLC0415
    cleared = await active_overrides(db, ids)
    out = {}
    for x in res:
        rid = x["id"]
        pills = {}
        states, fresh = [], []
        for pid, key, _ in PILLARS:
            a = pa.get((rid, pid))
            st = a["status"] if a else "unassigned"
            states.append(st)
            age = _age((a or {}).get("verified_at"), today)
            good = st == "staff_assessed" and age is not None and age <= 14
            fresh.append(good)
            if st == "pending":  # with the resident: hidden until they answer, back as a problem after day 7
                waited = _age(a.get("assigned_at"), today) or 0
                late = waited > WAIT_DAYS
                pills[key] = (True, f"Overdue · no answer in {waited}d") if late else (None, "")
                continue
            pills[key] = (not good, f"{STATE.get(st, 'Unassigned')} · {'never verified' if age is None else f'verified {age}d ago'}")
        sub = states.count("resident_submitted")
        done_v = "staff_assessed" in states
        pills["pillar_verification"] = (True, f"{sub} pillar(s) answered · needs your reply") if sub else (False, "All answers verified") if done_v else (None, "")
        un = states.count("unassigned")
        stale = sum(1 for st, ok in zip(states, fresh) if st == "staff_assessed" and not ok)
        todo = ", ".join(t for t in (f"{un} unassigned" if un else "", f"{stale} verified over 14d ago · assign next week" if stale else "") if t)
        pills["pillar_assignment"] = (bool(todo), todo or "All 4 assigned")
        rv = _age(reviews.get(rid), today)
        pills["review"] = (rv is None or rv >= 8, "Never reviewed" if rv is None else f"Reviewed {rv}d ago")
        due = sum(rent.get(rid, []))
        pills["rent"] = (due > 0, f"Owes ${due:,.0f} · {len(rent.get(rid, []))} wk" if due else "Paid up")
        n_owed = owed.get(rid, 0)
        pills["money"] = (n_owed > 0, f"{n_owed} paycheck(s) owed from invoices · not logged" if n_owed else "Every invoiced week has a paycheck")
        s = sched.get(rid)
        working = s and any((d or {}).get("scheduled") for d in (s.get("weekly_template") or {}).values())
        pills["schedule"] = (not s, f"Week of {next_mon}: " + ("incomplete" if not s else "submitted" if working else "off all week"))
        ck = _age(counted.get(rid), today)
        pills["weekly_checkin"] = (ck is None or ck >= 7, _checkin_text(latest.get(rid), counted.get(rid), ck))
        pills["room"] = (rid not in rooms, "No room" if rid not in rooms else "Room and bed assigned")
        o = off.get(rid)
        pills["property"] = (bool(o), f"Off property · {o.get('destination') or 'no destination'} · left {(o.get('left_at') or '')[:16]}" if o else "On property")
        t = rr.get(rid)
        rstate = "Not tapped" if not t else "Missed" if t.get("missed") else (t.get("result") or "ready").title()
        pills["room_ready"] = (rstate in ("Not tapped", "Missed", "Fail"), rstate)
        fl = intake.get(rid, [])
        pills["intake"] = (bool(fl), ", ".join(f"{f['title']} · {f['status'].replace('_', ' ')}" for f in fl) if fl else "Complete")
        pills["incidents"] = (inc.get(rid, 0) > 0, f"{inc.get(rid, 0)} open")
        pills["memos"] = (memos.get(rid, 0) > 0, f"{memos.get(rid, 0)} open thread(s)")
        hrs = int((now_utc - datetime.fromisoformat(seen[rid])).total_seconds() // 3600) if seen.get(rid) else None
        pills["portal"] = (hrs is None or hrs > 72, "Never opened" if hrs is None else f"Last opened {hrs}h ago")
        for k, why in cleared.get(rid, {}).items():
            if pills.get(k, (None,))[0]:
                pills[k] = (False, f"Cleared as mistake · {why}")
        out[rid] = pills
    return out, rent, inc


def build(db, get_user) -> APIRouter:
    r = APIRouter(prefix="/re", tags=["resident-dashboard"])

    @r.get("/resident-dashboard")
    async def dashboard(user=Depends(get_user)):
        res = await db.re_residents.find({"status": "active", **resident_scope(user)}, {"_id": 0, "id": 1, "first_name": 1, "last_name": 1, "preferred_name": 1, "current_phase": 1}).to_list(2000)
        all_pills, rent, inc = await compute_pills(db, res)
        cards = {k: {"need": [], "done": []} for k, *_ in CARDS}
        people = []
        for x in res:
            rid = x["id"]
            name = f"{x.get('preferred_name') or x.get('first_name', '')} {x.get('last_name', '')}".strip()
            pills = all_pills[rid]
            score = sum(WEIGHT.get(k, 1) * (inc.get(rid, 1) if k == "incidents" else 1) for k, (need, _) in pills.items() if need)
            reds = sum(1 for need, _ in pills.values() if need)
            for k, (need, text) in pills.items():
                if need is None:
                    continue
                cards[k]["need" if need else "done"].append({"id": rid, "name": name, "text": text, "score": score})
            people.append({"id": rid, "reds": reds, "score": score})
        from .welcome_video import video_status  # noqa: PLC0415
        vids = await video_status(db, [x["id"] for x in res])
        for p in cards["portal"]["need"] + cards["portal"]["done"]:
            p["video"] = vids.get(p["id"], {"state": "never", "at": None, "staff": False})
        out = []
        for k, engine, label, window in CARDS:
            need = sorted(cards[k]["need"], key=lambda p: -p["score"])
            extra = {"owed": round(sum(sum(rent.get(p["id"], [])) for p in need), 2)} if k == "rent" else {}
            out.append({"key": k, "engine": engine, "label": label, "window": window, "need_count": len(need), "done_count": len(cards[k]["done"]),
                        "need": need, "done": sorted(cards[k]["done"], key=lambda p: p["name"]), **extra})
        return {"active": len(res), "all_clear": sum(1 for p in people if not p["reds"]), "need_some": sum(1 for p in people if 1 <= p["reds"] <= 2),
                "need_many": sum(1 for p in people if p["reds"] >= 3), "cards": out, "engines": ["Pillars", "Finance", "Schedule", "Campus"]}

    return r
