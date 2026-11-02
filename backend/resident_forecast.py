"""Forecast Report — resident progress sections: homework, phases, portal logins, milestones, sessions, case notes,
room checks & schedules, incidents & conduct. All residents, past and present."""
from collections import defaultdict
from datetime import datetime, timedelta, timezone

ROMAN = {"1": "I", "2": "II", "3": "III", "4": "IV", "5": "V"}
ORDER = ["I", "II", "III", "IV", "V"]


def _phase(v):
    s = str(v or "").strip().upper().replace("PHASE_", "").replace("PHASE ", "")
    return ROMAN.get(s, s) or None


async def resident_sections(db, ctx) -> list:
    """ctx: today, n_weeks, day, flow, rate, level, series, gaps, active, proj_active."""
    today, day, flow, rate, gaps = ctx["today"], ctx["day"], ctx["flow"], ctx["rate"], ctx["gaps"]
    out = []
    pts = lambda rows, f: [(day(f(x)), 1.0) for x in rows if day(f(x))]  # noqa: E731

    # Homework
    hw = [x async for x in db.re_homework_tasks.find({}, {"_id": 0, "status": 1, "assigned_at": 1, "created_at": 1, "verified_at": 1, "completed_at": 1, "due_at": 1, "archived": 1})]
    h_as = pts(hw, lambda x: x.get("assigned_at") or x.get("created_at"))
    h_done = pts([x for x in hw if x.get("status") == "verified"], lambda x: x.get("verified_at") or x.get("completed_at"))
    now_iso = datetime.now(timezone.utc).isoformat()
    open_ = [x for x in hw if not x.get("archived") and x.get("status") not in ("verified",)]
    overdue = [x for x in open_ if x.get("status") == "overdue" or (x.get("status") in ("assigned", "pending_resident_response") and x.get("due_at") and str(x["due_at"]) < now_iso)]
    a_row, d_row = flow("hw_assigned", "Homework assigned", h_as, kind="flow"), flow("hw_done", "Homework completed (verified by staff)", h_done, kind="flow")
    open_proj = max(0.0, len(open_) + (a_row["projected"] or 0) - (d_row["projected"] or 0))
    od_share = len(overdue) / len(open_) if open_ else 0.0
    no_due = sum(1 for x in open_ if not x.get("due_at"))
    if no_due:
        gaps.append(f"Homework: {no_due} of {len(open_)} open homework item(s) have no due date, so they can never show as overdue.")
    out.append({"title": "Homework", "rows": [a_row, d_row,
        {"label": "Open homework (not yet verified)", "kind": "count", "now": len(open_), "projected_value": round(open_proj), "note": "now + projected assigned − projected completed"},
        {"label": "Homework overdue", "kind": "count", "now": len(overdue), "projected_value": round(open_proj * od_share), "note": f"projected open × today's overdue share ({od_share * 100:.1f}%)"},
        rate("hw_rate", "Homework completion rate", h_done, h_as)]})

    # Phase progression
    res = [x async for x in db.re_residents.find({}, {"_id": 0, "id": 1, "status": 1, "current_phase": 1, "intake_date": 1, "created_at": 1})]
    hist = defaultdict(list)
    async for p in db.re_phase_history.find({}, {"_id": 0, "resident_id": 1, "from_phase": 1, "to_phase": 1, "changed_at": 1}):
        hist[p["resident_id"]].append(p)
    by_phase, unset = defaultdict(int), 0
    for x in res:
        if x.get("status") == "active":
            ph = _phase(x.get("current_phase"))
            if ph:
                by_phase[ph] += 1
            else:
                unset += 1
    if unset:
        gaps.append(f"Phase progression: {unset} active resident(s) have no phase set.")
    def clean(hs):  # drop a move that is undone within a day (a correction, not a real phase change)
        hs = sorted(hs, key=lambda p: str(p.get("changed_at")))
        out_, i = [], 0
        while i < len(hs):
            a, b = hs[i], hs[i + 1] if i + 1 < len(hs) else None
            da, db_ = day(a.get("changed_at")), b and day(b.get("changed_at"))
            if b and da and db_ and (db_ - da).days <= 1 and _phase(b.get("to_phase")) == _phase(a.get("from_phase")) and a.get("from_phase"):
                i += 2
                continue
            out_.append(a)
            i += 1
        return out_
    hist = {rid: clean(hs) for rid, hs in hist.items()}
    promos = []
    for rid, hs in hist.items():
        for p in hs:
            f, t = _phase(p.get("from_phase")), _phase(p.get("to_phase"))
            if f in ORDER and t in ORDER and ORDER.index(t) > ORDER.index(f):
                promos.append((day(p.get("changed_at")), 1.0))
    spent = defaultdict(list)  # phase → days spent (finished phases)
    current = defaultdict(list)  # phase → days so far (active residents)
    for x in res:
        hs = hist.get(x["id"], [])
        start = day(x.get("intake_date") or x.get("created_at"))
        ph = (_phase(hs[0].get("from_phase")) or "I") if hs and hs[0].get("from_phase") else None
        for p in hs:
            t, at = _phase(p.get("to_phase")), day(p.get("changed_at"))
            if ph == t:
                continue
            if ph and start and at and (at - start).days > 0:
                spent[ph].append((at - start).days)
            ph, start = t, (at if ph else start) or start
        ph = ph or _phase(x.get("current_phase"))
        if x.get("status") == "active" and ph and start:
            current[ph].append((today - start).days)
    pr = flow("phase_promos", "Phase completions (moved up a phase)", promos, kind="flow")
    rows = [{"label": f"Active residents in Phase {ph}", "kind": "count", "now": by_phase.get(ph, 0),
             "projected_value": round(ctx["proj_active"] * by_phase.get(ph, 0) / max(sum(by_phase.values()), 1)),
             "note": "projected occupancy split by today's phase mix"} for ph in ORDER if by_phase.get(ph) or spent.get(ph)]
    for ph in ORDER:
        if spent.get(ph) or current.get(ph):
            s, c = spent.get(ph, []), current.get(ph, [])
            rows.append({"label": f"Average days in Phase {ph}", "kind": "count", "now": round(sum(s) / len(s)) if s else None,
                         "note": (f"{len(s)} finished stay(s)" if s else "no one has finished this phase yet") + (f" · active residents so far: {round(sum(c) / len(c))} days avg" if c else "")})
    rows.append(pr)
    if len(promos) < 5:
        gaps.append(f"Phase progression: only {len(promos)} phase move-up(s) are recorded, so projected phase completions and average time per phase are not reliable yet.")
    out.append({"title": "Phase Progression", "rows": rows})

    # Portal logins (PIN sign-ins)
    toks = [x async for x in db.re_portal_tokens.find({"source": "pin_login"}, {"_id": 0, "resident_id": 1, "created_at": 1, "last_used_at": 1})]
    lg = pts(toks, lambda x: x.get("created_at"))
    wk = today - timedelta(days=7)
    act7 = {x["resident_id"] for x in toks if (day(x.get("last_used_at")) or day(x.get("created_at")) or today - timedelta(days=99)) > wk}
    active_ids = {x["id"] for x in res if x.get("status") == "active"}
    act7 &= active_ids
    weekly = defaultdict(set)
    for x in toks:
        for v in (x.get("created_at"), x.get("last_used_at")):
            d = day(v)
            if d and x["resident_id"]:
                weekly[d - timedelta(days=d.weekday())].add(x["resident_id"])
    eng = [(w, float(len(s))) for w, s in weekly.items()]
    eng_weeks = ctx["series"](eng, today)
    lvl = ctx["level"](eng_weeks)
    proj_eng = min(lvl, ctx["proj_active"]) if lvl is not None else None
    never = len(active_ids - {x["resident_id"] for x in toks})
    if never:
        gaps.append(f"Portal logins: {never} active resident(s) have never signed in to the portal with their PIN.")
    out.append({"title": "Portal Logins", "rows": [flow("logins", "Portal logins (PIN sign-ins)", lg, kind="flow"),
        {"label": "Active residents (signed in during the last 7 days)", "kind": "count", "now": len(act7), "projected_value": round(proj_eng) if proj_eng is not None else None,
         "weekly_avg": round(sum(eng_weeks[-12:]) / len(eng_weeks[-12:]), 1) if eng_weeks else None, "trend_per_week": ctx["slope"](eng_weeks),
         "note": "projected = residents signing in per week at the horizon (avg + trend, capped at projected occupancy)"},
        {"label": "Share of active residents engaged (last 7 days)", "kind": "pct", "now": round(len(act7) / len(active_ids) * 100, 1) if active_ids else None,
         "projected_value": round(min(100.0, proj_eng / ctx["proj_active"] * 100), 1) if proj_eng is not None and ctx["proj_active"] else None}]})

    # Milestones
    ms = [x async for x in db.resident_milestones.find({"archived_at": None}, {"_id": 0, "status": 1, "created_at": 1, "completed_at": 1})]
    m_new, m_done = pts(ms, lambda x: x.get("created_at")), pts([x for x in ms if x.get("status") == "complete"], lambda x: x.get("completed_at"))
    m_open = sum(1 for x in ms if x.get("status") != "complete")
    out.append({"title": "Milestones", "rows": [flow("ms_new", "Milestones set", m_new, kind="flow"), flow("ms_done", "Milestones completed", m_done, kind="flow"),
        {"label": "Milestones open / in progress", "kind": "count", "now": m_open}, rate("ms_rate", "Milestone completion rate", m_done, m_new)]})

    # Case sessions & touchpoints
    cs = [x async for x in db.case_sessions.find({"deleted_at": None}, {"_id": 0, "session_type": 1, "completed_at": 1, "scheduled_at": 1, "created_at": 1})]
    done = [x for x in cs if x.get("completed_at")]
    upcoming = sum(1 for x in cs if not x.get("completed_at") and (day(x.get("scheduled_at")) or today) >= today)
    missed = sum(1 for x in cs if not x.get("completed_at") and day(x.get("scheduled_at")) and day(x.get("scheduled_at")) < today)
    tp = [x async for x in db.re_touchpoint_sessions.find({}, {"_id": 0, "completed_at": 1, "started_at": 1})]
    rows = [flow(f"cs_{t}", f"{t.replace('_', ' ').capitalize()} sessions completed", pts([x for x in done if x.get("session_type") == t], lambda x: x.get("completed_at")), kind="flow")
            for t in sorted({x.get("session_type") for x in done if x.get("session_type")})]
    rows += [flow("tp", "Touchpoint sessions (pillar check-ins)", pts(tp, lambda x: x.get("completed_at") or x.get("started_at")), kind="flow"),
             {"label": "Sessions scheduled, not yet held", "kind": "count", "now": upcoming},
             {"label": "Sessions past their date, never completed", "kind": "count", "now": missed}]
    if missed:
        gaps.append(f"Sessions: {missed} case session(s) are past their scheduled date with no completion recorded.")
    out.append({"title": "Case Sessions & Touchpoints", "rows": rows})

    # Case notes
    notes = [x async for x in db.re_case_notes.find({}, {"_id": 0, "created_at": 1})]
    out.append({"title": "Case Notes", "rows": [flow("notes", "Case notes written", pts(notes, lambda x: x.get("created_at")), kind="flow")]})

    # Room checks & schedule confirmations
    ci = [x async for x in db.re_check_ins.find({"type": {"$in": ["room_ready", "schedule"]}}, {"_id": 0, "type": 1, "status": 1, "occurred_at": 1, "created_at": 1})]
    when = lambda x: x.get("occurred_at") or x.get("created_at")  # noqa: E731
    rr = [x for x in ci if x["type"] == "room_ready" and x.get("status") in ("pass", "missed")]
    sc = [x for x in ci if x["type"] == "schedule" and x.get("status") in ("confirmed", "expired")]
    r_pass, r_all = pts([x for x in rr if x["status"] == "pass"], when), pts(rr, when)
    s_ok, s_all = pts([x for x in sc if x["status"] == "confirmed"], when), pts(sc, when)
    pend = sum(1 for x in ci if x.get("status") == "pending")
    out.append({"title": "Room Checks & Schedule Confirmations", "rows": [flow("room_pass", "Room checks passed", r_pass, kind="flow"),
        flow("room_missed", "Room checks missed", pts([x for x in rr if x["status"] == "missed"], when), kind="flow"), rate("room_rate", "Room check pass rate", r_pass, r_all),
        flow("sched_ok", "Work schedules confirmed", s_ok, kind="flow"), rate("sched_rate", "Schedule confirmation rate", s_ok, s_all),
        {"label": "Room checks / schedules still pending", "kind": "count", "now": pend}]})

    # Incidents & conduct
    inc = [x async for x in db.re_incidents.find({}, {"_id": 0, "status": 1, "incident_date": 1, "created_at": 1})]
    cd = [x async for x in db.re_conduct_ledger.find({"voided": {"$ne": True}}, {"_id": 0, "points": 1, "incident_at": 1, "created_at": 1})]
    i_open = sum(1 for x in inc if x.get("status") in ("open", "in_progress"))
    i_row = flow("incidents", "Incidents reported", pts(inc, lambda x: x.get("incident_date") or x.get("created_at")), kind="flow")
    out.append({"title": "Incidents & Conduct", "rows": [i_row,
        {"label": "Incidents still open", "kind": "count", "now": i_open, "note": "not resolved or closed"},
        flow("conduct_entries", "Conduct write-ups", pts(cd, lambda x: x.get("incident_at") or x.get("created_at")), kind="flow"),
        flow("conduct_points", "Conduct points given", [(day(x.get("incident_at") or x.get("created_at")), float(x.get("points") or 0)) for x in cd], kind="flow")]})
    if i_open > 100:
        gaps.append(f"Incidents: {i_open} incidents are still marked open — many are likely old and should be resolved or closed.")
    gaps.append("Resident progress: no drug tests, goals or graduation dates are recorded on the platform, so they can't be tracked or projected.")
    return out
