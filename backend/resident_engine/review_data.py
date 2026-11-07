"""Everything that happened with a resident in the last N days, as counts + plain-text lines for the AI review."""
from datetime import datetime, timedelta, timezone

from finance_engine.box_truth import display_balances
from finance_engine.common import derive_balances

from .common import C


def _clip(s, n=400):
    s = (s or "").strip().replace("\n", " ")
    return s if len(s) <= n else s[:n] + "…"


def _money(v):
    return f"${v:,.2f}"


async def _find(db, coll, flt, sort=None, limit=500):
    cur = db[coll].find(flt, {"_id": 0})
    if sort:
        cur = cur.sort(sort, 1)
    return await cur.to_list(limit)


def _job(j):
    return f"{j.get('employer')} ({j.get('title')}, ${j.get('hourly_rate')}/hr)"


def _profile(res, prop):
    v = res.get("vocation") or {}
    jobs = [j for j in v.get("jobs") or [] if j.get("status") == "active"]
    return ["PROFILE:", f"- Phase {res.get('current_phase') or '—'} · intake {str(res.get('intake_date') or '')[:10]} · housing {prop or '—'}",
            f"- Employer: {', '.join(_job(j) for j in jobs) or v.get('employer') or '—'}",
            f"- Vocation readiness: {(v.get('readiness') or {}).get('status', '—')} · work-ready: {(v.get('work_ready') or {}).get('value')} · "
            f"job sprint: {(v.get('sprint') or {}).get('status', '—')}"]


def _schedule(res, since_day):
    weeks = (res.get("vocation") or {}).get("schedules") or []
    first = (datetime.fromisoformat(since_day) - timedelta(days=6)).date().isoformat()
    inside = [w for w in weeks if w["week"] >= first]
    out = ["WORK SCHEDULE:"]
    if not inside and weeks:
        latest = max(weeks, key=lambda w: w["week"])
        out.append(f"- No schedule on file for this window. Latest schedule on file is the week of {latest['week']}.")
        inside = []
    for w in sorted(inside, key=lambda w: w["week"]):
        days = "; ".join(f"{d['day']} {d.get('start')}-{d.get('end')} {d.get('employer') or ''}"
                         f"{' (worked ' + str(d['actual_hours']) + 'h)' if d.get('actual_hours') is not None else ''}" for d in w["days"])
        out.append(f"- Week of {w['week']}: {len(w['days'])} shifts · {days}")
    return out, sum(len(w["days"]) for w in inside)


def answer_items(answers, homework, since):
    items = [{"id": f"a:{a['id']}", "kind": "Pillar answer", "pillar_id": a["pillar_id"], "week": a["program_week"],
              "question": _clip(a["node_snapshot"].get("question_text"), 300),
              "answer": " · ".join(x for x in [(a.get("selected_option") or {}).get("text"), a.get("resident_reason")] if x)}
             for a in answers if a.get("resident_reason") or a.get("selected_option")]
    items += [{"id": f"h:{h['id']}", "kind": "Homework reflection", "pillar_id": h.get("pillar_id"), "week": h.get("program_week"),
               "question": _clip(f"{h.get('title')}: {h.get('description') or ''}", 300), "answer": h["reflection_notes"]}
              for h in homework if h.get("reflection_notes") and (h.get("submitted_at") or "") >= since]
    return items


async def gather(db, rid: str, days: int) -> tuple[dict, str, list]:
    since = (datetime.now(timezone.utc) - timedelta(days=days)).isoformat()
    day = since[:10]
    q = lambda f: {"resident_id": rid, f: {"$gte": since}}  # noqa: E731
    res = await db[C["residents"]].find_one({"id": rid}, {"_id": 0}) or {}
    prop = await db[C["properties"]].find_one({"id": (res.get("housing") or {}).get("property_id")}, {"_id": 0, "name": 1})
    notes = await _find(db, C["case_notes"], {**q("created_at"), "category": {"$ne": "memo"}}, "created_at", 300)
    conduct = await _find(db, C["conduct_ledger"], q("incident_at"), "incident_at")
    incidents = await _find(db, C["incidents"], {"resident_ids": rid, "incident_date": {"$gte": day}}, "incident_date")
    answers = await _find(db, C["pillar_assignments"], {"resident_id": rid, "$or": [{"submitted_at": {"$gte": since}}, {"staff_response_at": {"$gte": since}}]})
    homework = await _find(db, C["homework_tasks"], {"resident_id": rid, "$or": [{"verified_at": {"$gte": since}}, {"submitted_at": {"$gte": since}},
                                                                             {"status": "overdue"}]})
    memos = await _find(db, C["memos"], q("created_at"), "created_at", 100)
    checkins = await _find(db, C["check_ins"], q("occurred_at"), "occurred_at")
    events = await _find(db, "sch_events", {"assigned_resident_ids": rid, "start_time": {"$gte": since}}, "start_time")
    paychecks = await _find(db, "fin_paychecks", {"resident_id": rid, "$or": [{"pay_period_end": {"$gte": day}}, {"created_at": {"$gte": since}}]}, "pay_period_end")
    labor = await _find(db, "fin_invoice_lines", {"resident_id": rid, "created_at": {"$gte": since}}, "created_at")
    txns = await _find(db, "fin_transactions", {**q("created_at"), "excluded_from_balance": {"$ne": True},
                                                "reference_type": {"$ne": "legacy:balance_reconciliation"}}, "created_at", 1000)
    savings_req = await _find(db, "fin_savings_requests", q("requested_at"), "requested_at")
    docs = await _find(db, C["documents"], {"resident_id": rid, "$or": [{"uploaded_at": {"$gte": since}},
                                            {"uploaded_at": {"$exists": False}, "created_at": {"$gte": since}}]}, "created_at")
    phases = await _find(db, C["phase_history"], q("changed_at"), "changed_at")
    bal = await display_balances(rid, db)

    by_cat, flow = {}, {}
    for n in notes:
        by_cat[n.get("category") or "general"] = by_cat.get(n.get("category") or "general", 0) + 1
    for t in txns:
        f = flow.setdefault(t["bucket"], [0.0, 0.0])
        f[0 if t["direction"] == "credit" else 1] += t["amount"]
    live = [c for c in conduct if not c.get("voided")]
    good_pay = [p for p in paychecks if p.get("status") not in ("voided", "flagged")]
    missed = [c for c in checkins if c.get("status") in ("missed", "pending", "failed")]
    sched_lines, shifts = _schedule(res, day)
    counts = {"notes": len(notes), "notes_by_category": by_cat, "demerits": len(live), "demerit_points": sum(c.get("points") or 0 for c in live),
              "voided_demerits": len(conduct) - len(live), "incidents": len(incidents), "pillar_answers": len(answers),
              "homework_verified": sum(1 for h in homework if h.get("verified_at", "") >= since),
              "homework_overdue": sum(1 for h in homework if h.get("status") == "overdue"), "memos": len(memos),
              "shifts_scheduled": shifts, "paychecks": len(good_pay), "gross_income": round(sum(p["gross_amount"] for p in good_pay), 2),
              "savings_change": round(flow.get("savings", [0, 0])[0] - flow.get("savings", [0, 0])[1], 2), "savings_balance": bal.get("savings", 0.0),
              "checking_balance": bal.get("checking", 0.0), "check_ins": len(checkins), "check_ins_missed": len(missed),
              "appointments": len(events), "documents_added": len(docs)}

    L = [f"WINDOW: last {days} days (since {day})"] + _profile(res, prop and prop.get("name")) + sched_lines
    L += ["CALENDAR / APPOINTMENTS:"] + [f"- {e['start_time'][:16].replace('T', ' ')} {e.get('title')} ({e.get('event_type')}) {_clip(e.get('notes'), 160)}" for e in events]
    L += ["PAYCHECKS (gross, split to rent / case mgmt / savings / cash in hand):"] + [
        f"- {p['pay_period_start']}→{p['pay_period_end']} {p.get('employer') or ''} {_money(p['gross_amount'])} · status {p.get('status')} · "
        f"split {', '.join(f'{k} {_money(v)}' for k, v in (p.get('split') or {}).items() if v)}" for p in paychecks]
    L += ["LABOR HOURS BILLED TO EMPLOYERS:"] + [f"- {_clip(x.get('description'), 120)} · {_money(x.get('line_total') or 0)}" for x in labor]
    L += ["MONEY MOVEMENT IN WINDOW (by bucket, in / out):"] + [f"- {b}: in {_money(v[0])}, out {_money(v[1])}" for b, v in flow.items()]
    L += ["LEDGER ENTRIES:"] + [f"- {t['created_at'][:10]} {t['bucket']} {t['direction']} {_money(t['amount'])} · {_clip(t.get('description'), 100)}" for t in txns[-40:]]
    L += ["BALANCES NOW: " + ", ".join(f"{b} {_money(v)}" for b, v in bal.items() if b not in ("program_fee", "payroll", "overhead"))]
    L += ["SAVINGS REQUESTS:"] + [f"- {s['requested_at'][:10]} {s['request_type']} {_money(s['amount'])} · {s.get('status')} · {_clip(s.get('reason'), 80)}" for s in savings_req]
    L += ["CHECK-INS (room ready, curfew etc.):"] + [f"- {c['occurred_at'][:10]} {c.get('type')} · {c.get('status')} {_clip(c.get('notes'), 80)}" for c in checkins]
    L += ["CASE NOTES:"] + [f"- {n['created_at'][:10]} [{n.get('category')}] {(n.get('author') or {}).get('name', '')}: {_clip(n.get('body'))}" for n in notes]
    L += ["NCNs (Non Compliance Notices):"] + [f"- {c['incident_at'][:10]} {c.get('infraction_label')} · {c.get('points')} pts{' · VOIDED' if c.get('voided') else ''} · "
                          f"{_clip(c.get('notes'), 200)}" for c in conduct]
    L += ["INCIDENTS:"] + [f"- {i['incident_date']} {i.get('incident_type')} ({i.get('severity') or 'n/a'}): {_clip(i.get('summary') or i.get('description'))}"
                           for i in incidents]
    L += ["PILLAR ANSWERS:"] + [f"- {a['pillar_id']} wk {a['program_week']} · {a['status']} · Q: {_clip(a['node_snapshot'].get('question_text'), 160)} · "
                                f"answer {(a.get('selected_option') or {}).get('letter', '-')}: {_clip(a.get('resident_reason'), 300)} · staff: {_clip(a.get('staff_response'), 200)}"
                                for a in answers]
    L += ["HOMEWORK:"] + [f"- {h.get('pillar_id')} wk {h.get('program_week')} · {h.get('status')} · {_clip(h.get('title'), 120)}" for h in homework]
    L += ["MEMOS:"] + [f"- {m['created_at'][:10]} {m.get('subject')}: {_clip(m.get('body'), 200)} ({len(m.get('replies') or [])} replies)" for m in memos]
    L += ["DOCUMENTS ADDED:"] + [f"- {d['created_at'][:10]} {d.get('document_type')} · {d.get('label') or d.get('file_name')}" for d in docs]
    L += ["PHASE CHANGES:"] + [f"- {p['changed_at'][:10]} {p.get('from_phase')} → {p.get('to_phase')} · {_clip(p.get('reason'), 100)}" for p in phases]
    return counts, "\n".join(L), answer_items(answers, homework, since)
