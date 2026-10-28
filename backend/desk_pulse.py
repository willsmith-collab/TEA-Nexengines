"""Tier 1 desk pulse: resident & program tiles + money & operations tiles. Read-only pulls from the same sources as
their cards (check-ins, Pillar Board, phase history, ledger, Rent & case management board, incidents, Problems Inbox)."""
import logging
from datetime import date, datetime, timedelta, timezone

from fastapi import APIRouter, Depends, HTTPException, Query

from finance_engine.flow import ET
from grants_kpis import _utc, _verified, housed_ids
from resident_engine.common import PHASES

log = logging.getLogger("desk_pulse")
ON_TRACK_RULE = ("Housed resident with (1) no NCN in the last 14 days, (2) a counted weekly check-in in the last 14 days, "
                 "and (3) this week's rent / case management not rolled to Line of Credit.")


def _today() -> date:
    return datetime.now(ET).date()


def _monday(d: date) -> date:
    return d - timedelta(days=d.weekday())


async def on_track(db, rids: list) -> set:
    """THE shared 'Residents on track' rule (see ON_TRACK_RULE). Returns the ids of `rids` that are on track."""
    today = _today()
    since = (today - timedelta(days=13)).isoformat()
    ncn = set(await db.re_conduct_ledger.distinct("resident_id", {"resident_id": {"$in": rids}, "archived": {"$ne": True}, "voided": {"$ne": True},
                                                                  "incident_at": {"$gte": _utc(since)}}))
    ck = set(await db.re_checkins.distinct("resident_id", {"resident_id": {"$in": rids}, "counted": True, "checkin_date": {"$gte": since}}))
    rolled = set(await db.fin_transactions.distinct("resident_id", {"resident_id": {"$in": rids}, "type": "assessment_roll", "bucket": "loan", "direction": "debit",
                                                                    "voided": {"$ne": True}, "created_at": {"$gte": _utc(_monday(today).isoformat())}}))
    return {r for r in rids if r not in ncn and r in ck and r not in rolled}


async def _advances(db, f: str, t: str) -> int:
    rank = {p: i for i, p in enumerate(PHASES)}
    n = 0
    async for h in db.re_phase_history.find({"changed_at": {"$gte": f, "$lt": t}}, {"_id": 0, "from_phase": 1, "to_phase": 1}):
        a, b = rank.get(h.get("from_phase")), rank.get(h.get("to_phase"))
        if a is not None and b is not None and b > a:
            n += 1
    return n


async def program(db) -> dict:
    active = [r["id"] async for r in db.re_residents.find({"status": "active"}, {"_id": 0, "id": 1})]
    today = _today()
    out = {}

    async def tile(key, fn):
        try:
            out[key] = await fn()
        except Exception as e:  # noqa: BLE001
            log.warning("pulse tile %s failed: %s", key, e)
            out[key] = {"error": "Couldn't load this number"}

    async def checkins():
        return {"value": await db.re_checkins.count_documents({"status": "submitted"}), "sub": "submitted · waiting for Super Admin review"}

    async def pillars():
        housed = await housed_ids(db, active)
        n = len(await _verified(db, _monday(today).isoformat(), today.isoformat()))
        return {"value": n, "sub": f"of {len(housed) * 4} possible this week (housed × 4)"}

    async def phases():
        now = datetime.now(timezone.utc)
        cur = await _advances(db, (now - timedelta(days=30)).isoformat(), now.isoformat())
        prev = await _advances(db, (now - timedelta(days=60)).isoformat(), (now - timedelta(days=30)).isoformat())
        d = cur - prev
        return {"value": cur, "delta": d, "sub": f"{'+' if d >= 0 else ''}{d} vs prior 30 days"}

    async def track():
        housed = await housed_ids(db, active)
        ok = await on_track(db, housed)
        return {"value": len(ok), "sub": f"{round(len(ok) / len(housed) * 100) if housed else 0}% of {len(housed)} housed", "hint": ON_TRACK_RULE}

    for k, fn in (("checkins", checkins), ("pillars_week", pillars), ("phase_advances", phases), ("on_track", track)):
        await tile(k, fn)
    return out


async def money(db, user: dict, only: set | None = None) -> dict:
    from finance_engine.dues import DUES  # noqa: PLC0415
    active = [r["id"] async for r in db.re_residents.find({"status": "active"}, {"_id": 0, "id": 1})]
    out = {}

    async def tile(key, fn):
        try:
            out[key] = await fn()
        except HTTPException as e:
            out[key] = {"error": e.detail}
        except Exception as e:  # noqa: BLE001
            log.warning("pulse tile %s failed: %s", key, e)
            out[key] = {"error": "Couldn't load this number"}

    async def dues():
        today = _today()
        b = await DUES["board"](month=None, week=today.isoformat(), user=user)
        m = b["month_totals"]
        charged = round(m["rent_expected"] + m["cm_expected"], 2)
        got = round(m["rent_collected"] + m["cm_collected"], 2)
        floating = round(m["rent_pending"] + m["cm_pending"], 2)
        return {"value": got, "charged": charged, "pct": round(got / charged * 100) if charged else None, "week": b["week"],
                "rent_received": round(m["rent_collected"], 2), "cm_received": round(m["cm_collected"], 2), "rent_pending": round(m["rent_pending"], 2), "cm_pending": round(m["cm_pending"], 2),
                "sub": f"{round(got / charged * 100) if charged else 0}% received · ${floating:,.2f} awaiting employer · week ending {b['week']} · rolled to Line of Credit counts as not collected"}

    async def loc():
        owed, n = 0.0, 0
        async for g in db.fin_transactions.aggregate([
                {"$match": {"resident_id": {"$in": active}, "bucket": "loan", "excluded_from_balance": {"$ne": True}}},
                {"$group": {"_id": "$resident_id", "s": {"$sum": {"$cond": [{"$eq": ["$direction", "credit"]}, "$amount", {"$multiply": ["$amount", -1]}]}}}}]):
            if g["s"] < -0.005:
                owed += -g["s"]
                n += 1
        return {"value": round(owed, 2), "sub": f"{n} resident{'s' if n != 1 else ''} with a balance"}

    async def incidents():
        q = {"status": {"$in": ["open", "escalated"]}}
        return {"value": await db.re_incidents.count_documents(q), "sub": f"{await db.re_incidents.count_documents({'status': 'escalated'})} escalated"}

    async def problems():
        from problems import visible  # noqa: PLC0415
        items = await visible(db)
        old = (datetime.now(timezone.utc) - timedelta(days=7)).isoformat()
        return {"value": len(items), "sub": f"{sum(1 for x in items if x.get('since') and str(x['since']) < old)} older than 7 days"}

    for k, fn in (("dues_week", dues), ("loc_owed", loc), ("incidents", incidents), ("problems", problems)):
        if only is None or k in only:  # hidden tiles don't run their queries
            await tile(k, fn)
    return out


def build(db, get_user) -> APIRouter:
    r = APIRouter(prefix="/desk/pulse", tags=["desk-pulse"])

    def staff(user):
        if user.get("role") in ("partner_user", "resident"):
            raise HTTPException(status_code=403, detail="Staff only")

    @r.get("/program")
    async def get_program(user=Depends(get_user)):
        staff(user)
        return {"tiles": await program(db), "on_track_rule": ON_TRACK_RULE}

    @r.get("/money")
    async def get_money(only: str | None = None, user=Depends(get_user)):
        staff(user)
        return {"tiles": await money(db, user, set(only.split(",")) if only is not None else None)}

    @r.get("/cash")
    async def get_cash(period: str = Query("week", pattern="^(week|month|all)$"), at: str | None = Query(None, max_length=10), only: str | None = None, user=Depends(get_user)):
        """Real money that came in: Total = the Finance Report's Money In; Rent / CM / LOC Paid = money landed in those buckets."""
        if user.get("role") != "super_admin":
            raise HTTPException(status_code=403, detail="Super admins only")
        from finance_engine.flow import FLOW, named_range  # noqa: PLC0415
        rg = named_range(period, at)
        want = set(only.split(",")) if only is not None else {"total_cash", "rent_paid", "cm_paid", "loc_paid"}
        out = {}
        if "total_cash" in want:
            s = await FLOW["totals"](rg["from"], rg["to"])
            out["total_cash"] = {"value": s["in"], "sub": f"{rg['label']} · same as Finance Report Money in"}
        if want & {"rent_paid", "cm_paid", "loc_paid"}:
            c = await FLOW["collected"](rg["from"], rg["to"])
            hint = "Ledger money posted in this period. The Rent & case management board counts by the week owed, so its numbers can differ."
            for k, ck, what in (("rent_paid", "rent", "into Rent"), ("cm_paid", "cm", "into Case Management"), ("loc_paid", "loc", "paid toward Line of Credit")):
                if k in want:
                    out[k] = {"value": c[ck], "sub": f"{rg['label']} · {what}", "hint": hint}
            if want & {"rent_paid", "cm_paid"}:
                await _cash_out_lines(out, rg, c, user)
        return {"tiles": out, "range": rg}

    async def _cash_out_lines(out: dict, rg: dict, c: dict, user: dict) -> None:
        """Rent: real cash paid to the landlord and what's still due. CM: all cash paid out except rent (operations) and what's
        left or overdrawn. Same Finance Report rows (Money out parts), strictly for the selected Week / Month / All time."""
        from finance_engine.flow import FLOW  # noqa: PLC0415

        def split(s: dict) -> tuple:
            ll = sum(x["amount"] for x in s["out_parts"] if x["key"] == "landlord")
            return round(ll, 2), round(s["out"] - ll, 2)

        per = await FLOW["totals"](rg["from"], rg["to"])
        ll, ops = split(per)
        pay = round(sum(x["amount"] for x in per["out_parts"] if x["key"] == "payouts"), 2)
        if "rent_paid" in out:
            from finance_engine.landlord_pay import rent_waiting  # noqa: PLC0415
            # same rent / landlord figures as the Rent & case management board and Pay landlord, for this period
            from finance_engine.dues import DUES  # noqa: PLC0415
            b = await DUES["board"](month=None if rg["period"] == "week" else (rg["to"] if rg["period"] == "all" else rg["from"])[:7], week=rg["to"] if rg["period"] == "week" else None, user=user)
            bp = b["to_date"] if rg["period"] == "all" else b["period"]
            wt = (await rent_waiting(b["to_date"]["since"] if rg["period"] == "all" else rg["from"], rg["to"]))["waiting"]
            due = round(bp["rent_collected"] - wt - bp["landlord_paid"] - bp["deducted"], 2)
            out["rent_paid"]["lines"] = [{"key": "rent_waiting", "label": "On invoices not paid yet (held back)", "value": wt, "tone": "dim"},
                                         {"key": "landlord_paid", "label": "Paid to landlord", "value": bp["landlord_paid"]},
                                         {"key": "landlord_costs", "label": "Costs landlord reimburses (Wi-Fi etc.)", "value": bp["deducted"], "tone": "dim"},
                                         {"key": "landlord_due", "label": "Due to landlord from money received" if due >= 0 else "Paid ahead to landlord", "value": abs(due), "tone": "warn" if due > 0 else "ok"}]
        if "cm_paid" in out:
            left = round(c["cm"] - ops, 2)
            out["cm_paid"]["lines"] = [{"key": "ops_paid", "label": "Paid out for operations (all cash out except rent)", "value": ops},
                                       {"key": "ops_payouts", "label": "· of which resident payouts (net wages)", "value": pay, "tone": "dim"},
                                       {"key": "ops_spending", "label": "· of which program & staff spending", "value": round(ops - pay, 2), "tone": "dim"},
                                       {"key": "cm_left", "label": "Left" if left >= 0 else "Overdrawn", "value": abs(left), "tone": "ok" if left >= 0 else "bad"},]

    @r.get("/partners")
    async def get_partners(user=Depends(get_user)):
        staff(user)
        n = await db.par_partners.count_documents({"status": "active"})
        pending = await db.par_partners.count_documents({"status": "pending"})
        return {"tiles": {"active_partners": {"value": n, "sub": f"{pending} invite{'s' if pending != 1 else ''} pending · counted with or without residents placed"}}}

    return r
