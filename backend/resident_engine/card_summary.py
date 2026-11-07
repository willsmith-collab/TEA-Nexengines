"""One-line live status per resident-file card (phone/tablet card layout)."""
from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, Depends

from finance_engine.box_truth import display_balances
from finance_engine.common import derive_balances

from .access import PARTNER_CARD_PERM, desk_partner, partner_resident, resident_for
from .baseline import DRAFT, REC


def _day(iso):
    return (iso or "")[:10] or None


def _ago(iso):
    if not iso:
        return None
    try:
        t = datetime.fromisoformat(str(iso).replace("Z", "+00:00"))
        d = (datetime.now(timezone.utc) - (t if t.tzinfo else t.replace(tzinfo=timezone.utc))).days
    except ValueError:
        return _day(iso)
    return "today" if d <= 0 else "1 day ago" if d == 1 else f"{d} days ago"


async def _ged(db, rid, res):
    from .ged import progress, summary  # noqa: PLC0415
    if not res.get("ged_enabled"):
        return {"stat": "Off", "note": "GED Pathway not enabled"}
    s = summary(await progress(db, rid))
    f = next((x for x in s["subjects"] if x["key"] == s["focus"]), None)
    return {"stat": f"Step {min(s['current_step'], 5)}/5" if not s["ready"] else "Exam ready",
            "note": f"Focus {f['name']} · {f['score']}" if f else "No baseline scores yet", "alert": s["ready_eligible"] and not s["ready"]}


def build(db, get_user) -> APIRouter:
    r = APIRouter(prefix="/re/residents", tags=["resident-engine"])

    @r.get("/{rid}/cards")
    async def cards(rid: str, user=Depends(get_user)):
        partner = desk_partner(user)
        res = await (partner_resident(db, user, rid) if partner else resident_for(db, user, rid))
        q = {"resident_id": rid}
        now = datetime.now(timezone.utc)
        voc = res.get("vocation") or {}
        rec = await db[REC].find_one({**q, "superseded_at": None}, {"_id": 0, "completed_at": 1})
        draft = await db[DRAFT].find_one(q, {"_id": 0, "answers": 1})
        events = await db.sch_events.count_documents({"assigned_resident_ids": rid, "status": "active",
                                                      "start_time": {"$gte": now.isoformat(), "$lt": (now + timedelta(days=7)).isoformat()}})
        ls_done = await db.re_life_skills_progress.count_documents({**q, "status": "complete"})
        hw_open = await db.re_homework_tasks.count_documents({**q, "archived": {"$ne": True}, "status": {"$in": ["pending_resident_response", "overdue", "awaiting_verification", "flagged"]}})
        bal = await display_balances(rid, db)
        notes = await db.re_case_notes.count_documents({**q, "archived": {"$ne": True}})
        last_note = await db.re_case_notes.find_one({**q, "archived": {"$ne": True}}, {"_id": 0, "created_at": 1}, sort=[("created_at", -1)])
        memos = await db.re_memos.count_documents({**q, "status": "open"})
        ck = await db.re_check_ins.find_one({**q, "archived": {"$ne": True}, "occurred_at": {"$lte": now.isoformat()}}, {"_id": 0, "occurred_at": 1}, sort=[("occurred_at", -1)])
        wk = await db.re_checkins.find_one({**q, "checkin_date": {"$lte": now.date().isoformat()}}, {"_id": 0, "checkin_date": 1}, sort=[("checkin_date", -1)])
        last_ck = max([x for x in [(ck or {}).get("occurred_at"), (wk or {}).get("checkin_date")] if x], default=None)
        ph = await db.re_phase_history.find_one(q, {"_id": 0, "changed_at": 1}, sort=[("changed_at", -1)])
        docs = await db.re_documents.count_documents({**q, "status": "active"})
        rv = await db.re_resident_reviews.find_one(q, {"_id": 0, "reviewed_at": 1}, sort=[("reviewed_at", -1)])
        rv_n = await db.re_resident_reviews.count_documents(q)
        pv = await db.re_pillar_assignments.count_documents({**q, "status": "verified", "archived": {"$ne": True}})
        arch = sum([await db[c].count_documents({**q, "archived": True}) for c in ("fin_transactions", "fin_savings_requests", "fin_resident_expenses", "re_case_notes")])
        answered = sum(1 for a in (draft or {}).get("answers", []) if a.get("current") and a.get("target"))
        money = lambda v: f"${v:,.0f}"  # noqa: E731
        out = {
            "profile": {"stat": (res.get("status") or "—").title(), "note": f"Intake {(res.get('intake_status') or 'not started').replace('_', ' ')}"},
            "vocation": {"stat": voc.get("employer") or "No employer", "note": ((voc.get("readiness") or {}).get("status") or voc.get("trade_track") or "Not set").replace("_", " ")},
            "roadmap": {"stat": "Baseline done" if rec else f"{answered}/30" if draft else "Not started", "note": f"Completed {_day(rec.get('completed_at'))}" if rec else "C2C baseline"},
            "calendar": {"stat": str(events), "note": "events in the next 7 days"},
            "lifeskills": {"stat": str(ls_done), "note": f"chapters done · {hw_open} homework open"},
            "financial": {"stat": money(bal.get("savings", 0)), "note": f"savings · line of credit {money(abs(bal.get('loan', 0)))}", "alert": bal.get("loan", 0) != 0},
            "notes": {"stat": str(notes), "note": f"last {_ago(last_note['created_at'])}" if last_note else "no notes yet"},
            "memos": {"stat": str(memos), "note": "open threads", "alert": memos > 0},
            "checkins": {"stat": _ago(last_ck) or "None", "note": "last check-in"},
            "phase": {"stat": f"Phase {res.get('current_phase') or 'I'}", "note": f"since {_day(ph['changed_at'])}" if ph else "no changes yet"},
            "documents": {"stat": str(docs), "note": "active documents"},
            "reviews": {"stat": str(rv_n), "note": f"last {_ago(rv['reviewed_at'])}" if rv else "no reviews yet"},
            "impact": {"stat": f"${pv * 75:,.0f}", "note": f"{pv} verified pillar{'s' if pv != 1 else ''} · ${pv * 37.5:,.2f} program / ${pv * 37.5:,.2f} resident"},
            "archive": {"stat": str(arch), "note": "archived items"},
            "ged": await _ged(db, rid, res),
            "lifepass": {"stat": "Live" if res.get("status") == "active" else "Off", "note": "open their PACT Life Pass as they see it"},
        }
        if partner:
            granted = set(user.get("partner_permissions") or [])
            out = {k: v for k, v in out.items() if PARTNER_CARD_PERM.get(k) in granted}
        return out

    @r.get("/{rid}/partner-finance")
    async def partner_finance(rid: str, user=Depends(get_user)):
        """Read-only balances and recent ledger lines for a partner with Resident financial records access."""
        await partner_resident(db, user, rid, "view_resident_finance")
        rows = await db.fin_transactions.find({"resident_id": rid, "excluded_from_balance": {"$ne": True}, "archived": {"$ne": True}},
                                              {"_id": 0, "id": 1, "bucket": 1, "type": 1, "direction": 1, "amount": 1, "description": 1, "created_at": 1}).sort("created_at", -1).to_list(50)
        return {"balances": await display_balances(rid, db), "recent": rows}

    return r
