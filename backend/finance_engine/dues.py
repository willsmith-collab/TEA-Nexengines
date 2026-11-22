"""Rent & case management dues. Every week (ending Friday) from move-in until the resident leaves owes $175 rent + $125
case management, paid from verified paychecks' rent / case_management split (counted in the week received, Eastern time).
Leadership can defer a week's rent or case management, which takes it off the total. Unpaid dues are the resident's
Line of Credit with The Exchange Alliance. Rent collected is held for the landlord; case management is the program's."""
import math
import re
from collections import defaultdict
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from typing import Literal

from resident_engine.access import has

from .common import C, RESIDENTS, actor, now
from typing import Optional

from .flow import _et, period, received_on

RENT, CM = 175.0, 125.0
PERM = "defer_dues"
DEFER = "fin_dues_deferrals"
FIXES = "fin_dues_week_fixes"  # SA 'Fix this week' log: moves between weeks, waive / re-open deferrals


def _need(user: dict) -> None:
    if not has(user, PERM):
        raise HTTPException(status_code=403, detail="Only a super admin or staff with the Defer dues permission can see or defer dues")


class DeferIn(BaseModel):
    week: str
    kind: Literal["rent", "cm"]
    deferred: bool
ET = ZoneInfo("America/New_York")


def received(p: dict) -> date | None:
    try:
        return received_on(p)
    except (TypeError, ValueError, KeyError):
        return _d(p.get("pay_period_end"))


def friday(d: date) -> date:
    return d + timedelta(days=(4 - d.weekday()) % 7)


def _d(v) -> date | None:
    try:
        return date.fromisoformat(str(v)[:10]) if v else None
    except ValueError:
        return None


def weeks(start: date, end: date) -> list:
    out, f = [], friday(start)
    while f <= end:
        out.append(f)
        f += timedelta(days=7)
    return out


# Rent is passed through to the landlord (paid weekly / every two weeks), less Wi-Fi and other costs paid first; tracked from the first statement.
LANDLORD_START = date(2026, 5, 1)
DEDUCT = re.compile(r"wi-?fi|internet|utilit|electric|water bill|cable|repair|out[- ]of[- ]pocket|expense", re.I)


async def report_checks(db, checks: list, t: date) -> tuple:
    """The latest employer/landlord portal report is the source of truth for landlord payments and Wi-Fi / reimbursable
    credits through its end date; app checks after that date still count."""
    rp = await db["fin_portal_reports"].find_one({"landlord_payments": {"$exists": True}}, {"_id": 0, "id": 1, "header": 1, "landlord_payments": 1, "reimbursables": 1},
                                                 sort=[("header.range_end", -1), ("created_at", -1)])
    if not rp:
        return checks, None
    lo, end, upto = LANDLORD_START.isoformat(), rp["header"]["range_end"], t.isoformat()
    rows = [{"id": f"rp:{rp['id']}:{i}", "date": x["date"], "amount": x["amount"], "notes": " · ".join(v for v in (x.get("property"), x["memo"]) if v), "legacy": False,
             "deduction": False, "from_report": True} for i, x in enumerate(rp["landlord_payments"]) if lo <= x["date"] <= upto]
    rows += [{"id": f"rb:{rp['id']}:{i}", "date": x["date"], "amount": x["amount"], "notes": f"{x['description']} (reimbursable credit)", "legacy": False,
              "deduction": True, "from_report": True} for i, x in enumerate(rp["reimbursables"]) if x["status"] == "applied" and lo <= x["date"] <= upto]
    later = [c for c in checks if c["date"] > end]
    return sorted(rows + later, key=lambda c: c["date"], reverse=True), {"id": rp["id"], "range_end": end}


def bad_intake(intake: date | None, created: date | None, today: date) -> bool:
    """A move-in more than a year before the record was made (a birth date or mistyped year) or in the future is wrong."""
    return bool(intake and (intake > today or (created and intake < created - timedelta(days=365))))


def move_in(r: dict, today: date) -> date:
    intake, created = _d(r.get("intake_date")), _d(r.get("created_at"))
    return (created if bad_intake(intake, created, today) else intake or created) or today


async def fix_bad_intake(db) -> None:
    """Clearly wrong move-in dates become the date the record was created; the old value is kept on the record."""
    today = date.today()
    async for r in db[RESIDENTS].find({"intake_date": {"$nin": [None, ""]}}, {"_id": 0, "id": 1, "intake_date": 1, "created_at": 1}):
        intake, created = _d(r["intake_date"]), _d(r.get("created_at"))
        if created and bad_intake(intake, created, today):
            await db[RESIDENTS].update_one({"id": r["id"]}, {"$set": {"intake_date": created.isoformat(), "intake_date_was": r["intake_date"], "intake_date_fixed_at": now(),
                                                                      "intake_date_fixed_reason": "Move-in date was clearly wrong — set to the date the record was created"}})


async def _residents(db) -> list:
    rows = await db[RESIDENTS].find({}, {"_id": 0, "id": 1, "first_name": 1, "last_name": 1, "status": 1, "intake_date": 1, "created_at": 1, "archived_at": 1}).to_list(5000)
    today = date.today()
    for r in rows:
        r["name"] = f"{r.get('first_name', '')} {r.get('last_name', '')}".strip()
        r["move_in"] = move_in(r, today)
        r["until"] = min(today, _d(r.get("archived_at")) or today) if r.get("status") == "archived" else today
        r["weeks"] = weeks(r["move_in"], friday(r["until"]))
    return rows


OVR = "resident_weekly_column_overrides"


def _iso_friday(iso_week: str) -> date:
    y, w = iso_week.split("-W")
    return date.fromisocalendar(int(y), int(w), 5)


FLOOR_GROSS = round(300 / 0.7, 2)  # $428.57: under this the Prorated Safety Floor takes 35% Rent + 35% PACT Fee


def floor_week(v: dict | None) -> float | None:
    """A week paid under the safety floor (gross < $428.57, Rent and PACT Fee each 35% of gross): the 35% amount IS what's due — no shortfall."""
    g = (v or {}).get("gross") or 0
    paid = lambda k: (v.get(k) or 0) + (v.get(f"{k}_pending") or 0) + (v.get(f"hold_{k}") or 0)  # noqa: E731
    if not g and v and 0.005 < paid("cm") < CM - 0.005 and abs(paid("rent") - paid("cm")) <= 0.02:
        return round(paid("cm"), 2)  # gross not on the week (moved / shifted money): equal Rent & PACT Fee under $125 only comes from the 35% rule
    if not (0 < g < FLOOR_GROSS - 0.005):
        return None
    due = round(0.35 * g, 2)
    return due if abs(paid("rent") - due) <= 0.02 and abs(paid("cm") - due) <= 0.02 else None


def due(v: dict | None, k: str) -> float:
    lk = ((v or {}).get("lock") or {}).get("values") or {}
    if f"{k}_due" in lk:  # typed by a super admin on a locked week
        return lk[f"{k}_due"]
    f = floor_week(v)
    return f if f is not None else (RENT if k == "rent" else CM)


def _blank():
    return {"rent": 0.0, "cm": 0.0, "rent_pending": 0.0, "cm_pending": 0.0, "source": None, "invoices": [], "refs": []}


async def _paid(db, rid: str | None = None) -> dict:
    """resident_id → week Friday → {rent, cm settled, rent/cm pending, source}. Employer labor invoices first (paid the Friday
    after the work week; case management first, then rent, biggest line first); a verified paycheck fills weeks with no invoice;
    old-site SA amounts override a column."""
    q = {"resident_id": rid} if rid else {}
    out = defaultdict(lambda: defaultdict(_blank))
    lines = await db["fin_invoice_lines"].find(q or {"resident_id": {"$ne": None}}, {"_id": 0, "id": 1, "resident_id": 1, "invoice_id": 1, "line_pay": 1, "covers_week": 1}).to_list(20000)
    inv = {i["id"]: i async for i in db[C["invoices"]].find({"id": {"$in": list({x["invoice_id"] for x in lines})}, "flow": "receivable", "voided": {"$ne": True}, "status": {"$ne": "voided"}},
                                                              {"_id": 0, "id": 1, "status": 1, "period_start": 1, "period_end": 1, "pay_date": 1, "invoice_date": 1, "invoice_number": 1, "flow": 1, "legacy_import": 1, "total_amount": 1, "paid_amount": 1, "board_week": 1, "pay_week_override": 1, "ministry": 1})}
    from .selflog_undo import pay_week  # noqa: PLC0415
    groups, worked = defaultdict(list), defaultdict(list)
    relinked = set(await db["fin_selflog_undo"].distinct("line_id", {**q, "status": "done"}))
    for x in lines:
        i = inv.get(x["invoice_id"]) if x.get("id") not in relinked else None
        end = i and (_d(i.get("period_end")) or _d(i.get("invoice_date")))
        if end:
            worked[x["resident_id"]].append((_d(i.get("period_start")) or end, end))
            groups[(x["resident_id"], pay_week({**i, "pay_week_override": x["covers_week"]} if x.get("covers_week") else i))].append((x.get("line_pay") or 0, i))
    from .cash_ledger import START  # noqa: PLC0415
    for (r, w), items in groups.items():
        v, need, g = out[r][w], {"cm": CM, "rent": RENT}, round(sum(a for a, _ in items), 2)
        if w and w >= date.fromisoformat(START) and 0 < g < CM + RENT - 0.005:  # Safety Floor: a short week's 35% Rent + 35% PACT Fee is paid in full
            need = {"cm": round(0.35 * g, 2), "rent": round(0.35 * g, 2)}
            v["gross"] = g
        v["source"] = "invoice"
        for amt, i in sorted(items, key=lambda z: -z[0]):
            left, done, got, pend = amt, i["status"] == "paid", {}, {}
            for k in ("cm", "rent"):
                take = min(left, need[k])
                need[k] -= take
                left -= take
                v[k if done else f"{k}_pending"] += take
                got[k] = take if done else 0.0
                pend[f"{k}_pending"] = 0.0 if done else take
                if k == "rent" and i.get("ministry"):  # covered by ministry: settled, never owed on to the landlord
                    v["ministry_rent"] = (v.get("ministry_rent") or 0) + take
            v["refs"].append({"kind": "invoice", "id": i["id"], "label": f"Labor invoice #{i.get('invoice_number')}", "funding": "received" if done else "pending_employer", "invoice_id": i["id"], **got, **pend})
            v["invoices"].append({"id": i["id"], "number": i.get("invoice_number"), "amount": round(amt, 2), "settled": done,
                                  "can_mark_paid": i.get("flow") == "receivable" and i["status"] == "approved", "invoice_date": i.get("invoice_date"),
                                  "balance_due": round((i.get("total_amount") or 0) - (i.get("paid_amount") or 0), 2)})
    from .funding import pending_paychecks  # noqa: PLC0415
    pend = await pending_paychecks(db, rid)
    async for p in db[C["paychecks"]].find({**q, "status": "verified", "archived": {"$ne": True}, "for_week": None}, {"_id": 0, "id": 1, "employer": 1, "gross_amount": 1, "resident_id": 1, "split": 1, "pay_period_end": 1, "self_reported_at": 1, "created_at": 1, "legacy_import": 1, "vendor_status": 1, "vendor_received_at": 1, "invoice_week": 1, "source": 1}):
        wait = p.get("vendor_status") == "waiting" or p["id"] in pend  # vendor check or employer invoice not paid yet: pending, not collected
        sp = p.get("split") or {}
        from .pc_place import pc_week  # noqa: PLC0415
        d = _d(p.get("invoice_week")) or (_d(p["vendor_received_at"]) if p.get("vendor_received_at") and not wait else pc_week(p))
        pe = _d(p.get("pay_period_end"))
        if pe and any(a <= pe <= b for a, b in worked.get(p["resident_id"], [])):
            continue
        if d and out[p["resident_id"]][friday(d)]["source"] in (None, "paycheck"):
            v = out[p["resident_id"]][friday(d)]
            v["source"] = "paycheck"
            v["gross"] = (v.get("gross") or 0) + (p.get("gross_amount") or 0)
            v["rent"] += sp.get("rent", 0) or 0  # an approved paycheck settles the week even before the employer pays (owner's rule)
            v["cm"] += sp.get("case_management", 0) or 0
            if p.get("source") == "ministry_work":  # covered internally: settles the week, but no money is owed on to the landlord
                v["ministry_rent"] = (v.get("ministry_rent") or 0) + (sp.get("rent", 0) or 0)
            v["refs"].append({"kind": "paycheck", "waiting": wait, "funding": "pending_employer" if wait else "received", "id": p["id"], "label": f"{p.get('employer') or 'Paycheck'} · gross ${p.get('gross_amount') or 0:,.2f} · period ending {p.get('pay_period_end')}",
                              "rent": sp.get("rent", 0) or 0, "cm": sp.get("case_management", 0) or 0})
    async for o in db[OVR].find({**q, "deleted_at": None, "column": {"$in": ["rent_collected", "cm_collected"]}, "value": {"$gt": 0}}, {"_id": 0}):
        k = "rent" if o["column"] == "rent_collected" else "cm"
        v = out[o["resident_id"]][_iso_friday(o["iso_week"])]
        v[k], v[f"{k}_pending"], v["override"] = o["value"], 0.0, True
        for x in v["refs"]:
            x[k] = 0.0
        v["refs"].append({"kind": "override", "id": o["id"], "label": f"Old-site {'rent' if k == 'rent' else 'case management'} amount · {o['iso_week']}", "rent": 0.0, "cm": 0.0, k: o["value"]})
        v["source"] = v["source"] or "override"
    return out


async def apply_moves(db, out, rid: str | None = None, extra: list | None = None, skip: list | None = None, pins: list | None = None, ledger: bool = True) -> None:
    """Staff 'Fix this week' moves, applied last (after statements) so they always win. Bucket moves into / out of Rent or
    Case Management count as paid / unpaid in the week they're dated."""
    from .funding import pending_paychecks  # noqa: PLC0415
    pend = await pending_paychecks(db, rid)
    async for p in db[C["paychecks"]].find({**({"resident_id": rid} if rid else {}), "status": "verified", "archived": {"$ne": True}, "for_week": {"$nin": [None, ""]}},
                                           {"_id": 0, "id": 1, "resident_id": 1, "employer": 1, "gross_amount": 1, "split": 1, "pay_period_end": 1, "for_week": 1, "vendor_status": 1, "source": 1}):
        wait, sp = p.get("vendor_status") == "waiting" or p["id"] in pend, p.get("split") or {}
        v = out[p["resident_id"]][date.fromisoformat(p["for_week"])]  # logged in 'Fix this week': counts in the picked week, on top of any statement
        v["gross"] = (v.get("gross") or 0) + (p.get("gross_amount") or 0)
        v["rent"] += sp.get("rent", 0) or 0  # approved = settled for the resident, employer pending or not
        v["cm"] += sp.get("case_management", 0) or 0
        if p.get("source") == "ministry_work":
            v["ministry_rent"] = (v.get("ministry_rent") or 0) + (sp.get("rent", 0) or 0)
        v["refs"].append({"kind": "paycheck", "waiting": wait, "funding": "pending_employer" if wait else "received", "id": p["id"], "label": f"{p.get('employer') or 'Paycheck'} · gross ${p.get('gross_amount') or 0:,.2f} · logged in Fix this week",
                          "rent": sp.get("rent", 0) or 0, "cm": sp.get("case_management", 0) or 0})
        v["source"] = v["source"] or "paycheck"
    found = await db[FIXES].find({**({"resident_id": rid} if rid else {}), "action": {"$in": ["move", "bucket", "adjust"]}, "undone": {"$ne": True}}, {"_id": 0}).to_list(5000)
    for m in [f for f in found if f["id"] not in set(skip or [])] + list(extra or []):
        if m["action"] == "adjust":
            k = {"rent_paid": "rent", "cm_paid": "cm"}.get(m["field"])
            if k:  # a typed Rent / CM settled amount counts as paid that week
                v = out[m["resident_id"]][date.fromisoformat(m["week"])]
                v[k] += m["delta"]
                v["refs"].append({"kind": "adjusted", "id": m["id"], "label": f"Typed by staff · {'rent' if k == 'rent' else 'case management'} {m['was']:,.2f} → {m['target']:,.2f}", "rent": 0.0, "cm": 0.0})
                v["source"] = v["source"] or "moved"
            continue
        if m["action"] == "bucket":
            v = out[m["resident_id"]][date.fromisoformat(m["week"])]
            for b, sign in ((m["to_bucket"], 1), (m["from_bucket"], -1)):
                k = {"escrow": "rent", "program_fee": "cm"}.get(b)
                if k:
                    v[k] += sign * m["amount"]
                    v["refs"].append({"kind": "moved_in" if sign > 0 else "moved_out", "id": m["id"], "label": f"Moved by staff · ${m['amount']:,.2f} {'into' if sign > 0 else 'out of'} {'rent' if k == 'rent' else 'case management'}", "rent": 0.0, "cm": 0.0})
                    v["source"] = v["source"] or "moved"
            continue
        src, dst = out[m["resident_id"]][date.fromisoformat(m["source_week"])], out[m["resident_id"]][date.fromisoformat(m["target_week"])]
        for k in ("rent", "cm"):
            a = m.get(k) or 0
            if a:
                src[k] -= a
                dst[k] += a
        lbl = f"Moved by staff · ${m.get('rent') or 0:,.0f} rent / ${m.get('cm') or 0:,.0f} CM"
        src["refs"].append({"kind": "moved_out", "id": m["id"], "label": f"{lbl} → week ending {m['target_week']}", "rent": -(m.get("rent") or 0), "cm": -(m.get("cm") or 0)})
        dst["refs"].append({"kind": "moved_in", "id": m["id"], "label": f"{lbl} ← week ending {m['source_week']}", "rent": m.get("rent") or 0, "cm": m.get("cm") or 0})
        dst["source"] = dst["source"] or "moved"
    from .selflog_undo import apply_pins  # noqa: PLC0415
    await apply_pins(db, out, rid, pins)
    if ledger:  # weeks from the cutover on read only the ledger
        from .ledger_weeks import ledger_override  # noqa: PLC0415
        await ledger_override(db, out, rid)
    from .week_locks import apply_locks  # noqa: PLC0415
    await apply_locks(db, out, rid)  # a super admin's locked week wins over everything
    from .legacy_mirror import apply_mirror  # noqa: PLC0415
    await apply_mirror(db, out, rid)  # weeks up to a resident's old-portal switch-over show the old portal exactly


async def ledger_loc(db, rid: str | None = None, upto: date | None = None) -> dict:
    """resident_id → Line of Credit owed (positive) from the ledger loan bucket — same rows as the resident's balances. As of a
    past date it counts by week like the week board: weekly LOC lines by their week, everything else by the week it's dated in;
    voided lines and their voids are left out so a later correction never changes an earlier week."""
    out = defaultdict(float)
    q = {**({"resident_id": rid} if rid else {"resident_id": {"$ne": None}}), "bucket": "loan", "excluded_from_balance": {"$ne": True}}
    if upto:
        q.update({"voided": {"$ne": True}, "void_of": None})
    async for t in db[C["transactions"]].find(q, {"_id": 0, "resident_id": 1, "amount": 1, "direction": 1, "created_at": 1, "week_loc_week": 1}):
        if upto and (t["week_loc_week"] > upto.isoformat() if t.get("week_loc_week") else not t.get("created_at") or friday(_et(t["created_at"])) > upto):
            continue
        out[t["resident_id"]] += (t.get("amount") or 0) * (1 if t.get("direction") == "debit" else -1)
    return out


async def _other_loan(db, rid: str | None = None) -> list:
    """LOC rows that aren't rent / CM weeks (fees, advances, repayments, moves); voided pairs and replaced arrears left out."""
    from .week_loc import REF, replaced  # noqa: PLC0415
    rows = await db[C["transactions"]].find({**({"resident_id": rid} if rid else {"resident_id": {"$ne": None}}), "bucket": "loan", "excluded_from_balance": {"$ne": True},
                                             "voided": {"$ne": True}, "void_of": None, "reference_type": {"$ne": REF}},
                                            {"_id": 0, "resident_id": 1, "amount": 1, "direction": 1, "created_at": 1, "description": 1, "reference_type": 1, "adj_field": 1, "dues_week": 1}).to_list(50000)
    return [t for t in rows if t.get("created_at") and not replaced(t)]


PEN_ROW = re.compile(r"^(Restitution Fee|NCN|Penalty added to line of credit)")


def _loc_weeks(rows: list) -> dict:
    """week Friday → {owed, paid, ncn, behalf} from the non-week LOC rows, by their Eastern date."""
    out = defaultdict(lambda: {"owed": 0.0, "paid": 0.0, "ncn": 0.0, "behalf": 0.0, "typed": 0.0})
    for t in rows:
        v, a = out[date.fromisoformat(t["dues_week"]) if t.get("dues_week") else friday(_et(t["created_at"]))], t.get("amount") or 0
        if t.get("adj_field") in ("loc_owed", "loc_paid"):  # typed on the week card: lowering a figure lowers that same figure
            s = 1 if t["direction"] == ("debit" if t["adj_field"] == "loc_owed" else "credit") else -1
            v["owed" if t["adj_field"] == "loc_owed" else "paid"] += s * a
            if t["adj_field"] == "loc_owed":
                v["typed"] += s * a
            continue
        if t["direction"] == "debit":
            v["owed"] += a
            v["ncn" if PEN_ROW.match(t.get("description") or "") else "behalf"] += a
        else:
            v["paid"] += a
    return out


async def _other_credit(db, rid: str | None = None, upto: date | None = None) -> dict:
    """resident_id → LOC from everything except the rent / CM weeks (weeks are counted directly)."""
    out = defaultdict(float)
    for t in await _other_loan(db, rid):
        if not upto or friday(_et(t["created_at"])) <= friday(upto):
            out[t["resident_id"]] += (t.get("amount") or 0) * (1 if t["direction"] == "debit" else -1)
    return out


async def seed_first_week(db, res: list) -> int:
    """Every resident's move-in week is free: tick Defer on its rent and case management once (staff can untick later)."""
    done = set(await db.fin_dues_first_week.distinct("resident_id"))
    n = 0
    for x in res:
        if x["id"] in done or not x["weeks"]:
            continue
        for kind in ("rent", "cm"):
            k = {"resident_id": x["id"], "week": x["weeks"][0].isoformat(), "kind": kind}
            n += bool((await db[DEFER].update_one(k, {"$setOnInsert": {**k, "by": {"name": "System · first week free"}, "at": now(), "source": "first_week_free"}}, upsert=True)).upserted_id)
        await db.fin_dues_first_week.insert_one({"resident_id": x["id"], "week": x["weeks"][0].isoformat(), "at": now()})
    return n


async def import_overrides(db) -> None:
    """One-time: old-site weeks where an SA set rent or case management to $0 become deferred weeks."""
    key = "dues_overrides_as_deferrals_v1"
    if await db.sys_migrations.find_one({"key": key}):
        return
    n = 0
    async for o in db[OVR].find({"deleted_at": None, "column": {"$in": ["rent_collected", "cm_collected"]}, "value": 0}, {"_id": 0}):
        k = {"resident_id": o["resident_id"], "week": _iso_friday(o["iso_week"]).isoformat(), "kind": "rent" if o["column"] == "rent_collected" else "cm"}
        res = await db[DEFER].update_one(k, {"$setOnInsert": {**k, "by": {"id": o.get("locked_by_id"), "name": o.get("locked_by_name"), "email": o.get("locked_by_email")},
                                                              "at": o.get("locked_at"), "source": "old_site_override"}}, upsert=True)
        n += bool(res.upserted_id)
    await db.sys_migrations.insert_one({"key": key, "imported": n, "at": now()})


async def _deferred(db, rid: str | None = None) -> dict:
    """resident_id → {(week Friday, kind)}"""
    out = defaultdict(set)
    async for d in db[DEFER].find({"resident_id": rid} if rid else {}, {"_id": 0, "resident_id": 1, "week": 1, "kind": 1}):
        out[d["resident_id"]].add((date.fromisoformat(d["week"]), d["kind"]))
    return out


def cut(r: dict, t: date) -> dict:
    """The resident as of the period end: only weeks through `t` count."""
    return {**r, "weeks": [w for w in r["weeks"] if w <= t]}


def in_stay(r: dict, t: date) -> bool:
    """Living in the program at the end of the period (moved in by then and not yet archived)."""
    if r["move_in"] > t:
        return False
    return r["status"] == "active" or (r["status"] == "archived" and (_d(r.get("archived_at")) or date.min) > t)


def _line(r: dict, paid: dict, dfr: set, other: float = 0.0, loc: float | None = None) -> dict:
    n, ws = len(r["weeks"]), set(r["weeks"])
    dr, dc = sum(1 for w, k in dfr if k == "rent" and w in ws), sum(1 for w, k in dfr if k == "cm" and w in ws)
    tot = {k: sum(v[k] for w, v in paid.items() if w in r["weeks"]) for k in ("rent", "cm", "rent_pending", "cm_pending")}
    ro = round(sum(due(paid.get(w), "rent") for w in r["weeks"] if (w, "rent") not in dfr), 2)
    co = round(sum(due(paid.get(w), "cm") for w in r["weeks"] if (w, "cm") not in dfr), 2)
    br, bc = round(ro - tot["rent"] - tot["rent_pending"], 2), round(co - tot["cm"] - tot["cm_pending"], 2)
    return {"id": r["id"], "name": r["name"], "status": r["status"], "move_in": r["move_in"].isoformat(), "weeks": n,
            "paid_weeks": sum(1 for w, v in paid.items() if w in r["weeks"] and v["source"]),
            "rent_owed": ro, "rent_paid": round(tot["rent"], 2), "rent_pending": round(tot["rent_pending"], 2), "rent_deferred": dr * RENT, "weeks_in_program": n,
            "rent_behind": max(br, 0), "rent_weeks_behind": math.ceil(round(max(br, 0) / RENT, 4)),
            "cm_owed": co, "cm_paid": round(tot["cm"], 2), "cm_pending": round(tot["cm_pending"], 2), "cm_deferred": dc * CM,
            "cm_behind": max(bc, 0), "cm_weeks_behind": math.ceil(round(max(bc, 0) / CM, 4)),
            "other_credit": round(other, 2), "week_line_of_credit": round(max(br, 0) + max(bc, 0) + other, 2),
            "line_of_credit": round(loc if loc is not None else max(br, 0) + max(bc, 0) + other, 2)}


SRC_LABEL = {"ledger": "Ledger (money actually posted)", "invoice": "Employer labor invoices", "outside": "Residents' outside work (logged paychecks)", "statement": "From the statement PDF", "override": "Old-site amounts"}


def _in_period(r: dict, paid: dict, dfr: set, f: date, t: date, other: float) -> dict:
    """What this resident owed and paid for weeks inside the picked period only, and how much Line of Credit it added."""
    ws = [w for w in r["weeks"] if f <= w <= t]
    out = {"weeks": len(ws)}
    for k, rate in (("rent", RENT), ("cm", CM)):
        owe = sum(due(paid.get(w), k) for w in ws if (w, k) not in dfr)
        got = sum((paid.get(w) or _blank())[k] + (paid.get(w) or _blank())[f"{k}_pending"] for w in ws)
        out.update({f"{k}_due": round(owe, 2), f"{k}_paid": round(got, 2), f"{k}_short": round(max(owe - got, 0), 2)})
    out["other"] = round(other, 2)
    out["added"] = round(out["rent_short"] + out["cm_short"] + other, 2)
    out["late"] = out["rent_short"] > 0 or out["cm_short"] > 0
    return out


async def _week_cash(db, rid: str) -> tuple:
    """week Friday → paychecks logged (gross) and what reached Cash in Hand from them (ledger checking rows), by received week."""
    logged, cash, recv = await _week_cash_map(db, rid)
    return logged, cash


async def _week_cash_map(db, rid: str) -> tuple:
    logged, cash, recv = defaultdict(float), defaultdict(float), {}
    async for p in db[C["paychecks"]].find({"resident_id": rid}, {"_id": 0, "id": 1, "status": 1, "archived": 1, "gross_amount": 1, "vendor_status": 1, "vendor_received_at": 1,
                                                                   "pay_period_end": 1, "self_reported_at": 1, "created_at": 1, "legacy_import": 1, "for_week": 1, "invoice_week": 1}):
        from .pc_place import pc_week  # noqa: PLC0415
        wk = pc_week(p)  # same week rule everywhere: Fix-this-week pick, invoice week, else the week worked
        if not wk:
            continue
        recv[p["id"]] = wk
        if p.get("status") == "verified" and not p.get("archived"):
            logged[wk] += p.get("gross_amount") or 0
    async for t in db[C["transactions"]].find({"resident_id": rid, "bucket": "checking", "excluded_from_balance": {"$ne": True}, "reference_id": {"$in": list(recv)}},
                                              {"_id": 0, "amount": 1, "direction": 1, "reference_id": 1}):
        cash[recv[t["reference_id"]]] += t["amount"] if t["direction"] == "credit" else -t["amount"]
    async for t in db[C["transactions"]].find({"resident_id": rid, "bucket": "checking", "excluded_from_balance": {"$ne": True}, "reference_type": "dues_week_adjust"},
                                              {"_id": 0, "amount": 1, "direction": 1, "dues_week": 1}):
        cash[date.fromisoformat(t["dues_week"])] += t["amount"] if t["direction"] == "credit" else -t["amount"]  # typed on the week card
    return logged, cash, recv


async def weeks_for(db, rid: str, upto: date | None = None, sim: dict | None = None, sync: bool = False) -> dict:
    """One resident's week-by-week rent & case management picture (also feeds the paycheck waterfall).
    sim = {"fixes": [...], "loan_rows": [...]} previews a change without writing anything."""
    from . import week_loc  # noqa: PLC0415
    from .ledger_weeks import ledger_week  # noqa: PLC0415
    x = next((y for y in await _residents(db) if y["id"] == rid), None)
    if not x:
        raise HTTPException(status_code=404, detail="Resident not found")
    await seed_first_week(db, [x])
    if upto:
        x = cut(x, upto)
    from .statements import statement_paid  # noqa: PLC0415
    allp = await _paid(db, rid)
    await statement_paid(db, allp, rid, (sim or {}).get("placed"))
    await apply_moves(db, allp, rid, extra=(sim or {}).get("fixes"), skip=(sim or {}).get("skip_fixes"), pins=(sim or {}).get("pins"))
    paid, dfr = allp.get(rid, {}), (await _deferred(db, rid)).get(rid, set())
    weeks_all = sorted(set(x["weeks"]) | {w for w, v in paid.items() if v["source"] and (not upto or w <= upto)})
    from .box_truth import outside_employment  # noqa: PLC0415
    today = datetime.now(ET).date()
    wait_wk = {w for w in weeks_all if w >= today and not (paid.get(w) or {}).get("source")} if await outside_employment(db, rid) else set()  # work week not over: its paycheck isn't due yet
    lp = week_loc.plan([{"week": w, "charge": {k: (0 if (w, k) in dfr or w not in x["weeks"] or w in wait_wk else due(paid.get(w), k)) for k in ("rent", "cm")},
                         "paid": {k: (paid.get(w) or _blank())[k] + (paid.get(w) or _blank())[f"{k}_pending"] + ((paid.get(w) or {}).get(f"hold_{k}") or 0) for k in ("rent", "cm")}} for w in weeks_all])
    if sync and not upto and not sim and x["status"] == "active":  # only the scheduled roll writes; a board load never does
        await week_loc.sync(db, rid, lp, dfr)
    others = [t for t in await _other_loan(db, rid) + list((sim or {}).get("loan_rows") or []) if not upto or friday(_et(t["created_at"])) <= upto]
    other = round(sum((t.get("amount") or 0) * (1 if t["direction"] == "debit" else -1) for t in others), 2)
    lw = _loc_weeks(others)
    logged, cash = await _week_cash(db, rid)
    from .pc_place import went_to  # noqa: PLC0415
    went = await went_to(db, rid)
    sav = sorted([(date.fromisoformat(t["dues_week"]) if t.get("dues_week") else friday(_et(t["created_at"])), t["amount"] if t["direction"] == "credit" else -t["amount"])
                  async for t in db[C["transactions"]].find({"resident_id": rid, "bucket": "savings", "excluded_from_balance": {"$ne": True}}, {"_id": 0, "amount": 1, "direction": 1, "created_at": 1, "dues_week": 1})
                  if t.get("created_at")], key=lambda z: z[0])
    smoves = defaultdict(list)  # staff money moves, grouped per move, on the week they count in
    async for t in db[C["transactions"]].find({"resident_id": rid, "reference_type": "staff_money_move", "voided": {"$ne": True}},
                                              {"_id": 0, "id": 1, "bucket": 1, "direction": 1, "amount": 1, "description": 1, "created_at": 1, "dues_week": 1, "move_id": 1, "created_by": 1}).sort("created_at", 1):
        g = smoves[t.get("move_id") or f"{(t.get('created_by') or {}).get('email')}|{t['created_at'][:18]}"]
        g.append(t)
    moves_by_week = defaultdict(list)
    for ts in smoves.values():
        wk = date.fromisoformat(ts[0]["dues_week"]) if ts[0].get("dues_week") else friday(_et(ts[0]["created_at"]))
        moves_by_week[wk].append({"txn_ids": [t["id"] for t in ts], "amount": ts[0]["amount"], "entered": ts[0]["created_at"][:10], "moved": bool(ts[0].get("dues_week")),
                                  "from": next((t["bucket"] for t in ts if t["direction"] == "debit"), None), "to": next((t["bucket"] for t in ts if t["direction"] == "credit"), None),
                                  "label": (ts[0].get("description") or "")[:90]})
    if x["status"] == "active":
        loc = round(other + sum(v["rent_owed"] + v["cm_owed"] - v["rent_repaid"] - v["cm_repaid"] for v in lp.values()), 2)
    else:
        loc = (await ledger_loc(db, rid, upto)).get(rid, 0.0)
    waived = {(date.fromisoformat(d["week"]), d["kind"]) async for d in db[DEFER].find({"resident_id": rid, "status": "waived"}, {"_id": 0, "week": 1, "kind": 1})}
    fixes = defaultdict(list)
    async for fx in db[FIXES].find({"resident_id": rid}, {"_id": 0}).sort("at", 1):
        for w in {fx.get("week"), fx.get("source_week"), fx.get("target_week")} - {None}:
            fixes[w].append(fx)
    rows, br, bc, lb, loc_shift, sav_shift = [], 0.0, 0.0, 0.0, 0.0, 0.0
    extra = {w for w in lw if not upto or w <= upto}
    for w in sorted(set(weeks_all) | extra):
        in_stay = w in x["weeks"]
        dr, dc = (w, "rent") in dfr, (w, "cm") in dfr
        v = paid.get(w) or _blank()
        if not v.get("ledger") and not v.get("lock") and ledger_week(w):  # an empty week from the cutover is still a ledger week
            v = {**_blank(), "ledger": True, "logged": 0.0, "cash": 0.0, "went": []}
        if v.get("ledger"):
            logged[w], cash[w] = v["logged"], v["cash"]
        lk = (v.get("lock") or {}).get("values") or {}
        logged[w], cash[w] = lk.get("paycheck_logged", logged.get(w, 0.0)), lk.get("cash_in_hand", cash.get(w, 0.0))
        if in_stay:
            br += (0 if dr else due(v, "rent")) - v["rent"] - v["rent_pending"]
            bc += (0 if dc else due(v, "cm")) - v["cm"] - v["cm_pending"]
        o, pw = lw.get(w, {"owed": 0.0, "paid": 0.0, "ncn": 0.0, "behalf": 0.0, "typed": 0.0}), lp.get(w) or {"rent_owed": 0, "cm_owed": 0, "rent_repaid": 0, "cm_repaid": 0}
        lo = {"owed": o["owed"] + pw["rent_owed"] + pw["cm_owed"], "paid": o["paid"] + pw["rent_repaid"] + pw["cm_repaid"]}
        for k in ("owed", "paid"):
            if f"loc_{k}" in lk:  # locked: exactly what was typed; the difference carries into the running and total LOC
                loc_shift += (lk[f"loc_{k}"] - lo[k]) * (1 if k == "owed" else -1)
                lo[k] = lk[f"loc_{k}"]
        lb += lo["owed"] - lo["paid"]
        fw = floor_week(v)
        rows.append({"floor": fw is not None, "rent_due": due(v, "rent"), "cm_due": due(v, "cm"), "week_rent_owed": pw["rent_owed"], "week_cm_owed": pw["cm_owed"], "week_rent_repaid": pw["rent_repaid"], "week_cm_repaid": pw["cm_repaid"],
                     "loc_other_owed": round(o["owed"], 2), "loc_other_paid": round(o["paid"], 2), "loc_ncn": round(o["ncn"], 2), "loc_behalf": round(o["behalf"], 2), "loc_typed": round(o["typed"], 2),
                     "paycheck_logged": round(logged.get(w, 0.0), 2), "cash_in_hand": round(cash.get(w, 0.0), 2),
                     "paychecks_went": v["went"] if v.get("ledger") else went.get(w.isoformat(), []), "ledger": bool(v.get("ledger")), "awaiting": bool(v.get("awaiting")),
                     "old_rent": v.get("old_rent"), "old_cm": v.get("old_cm"), "hold_rent": v.get("hold_rent") or 0.0, "hold_cm": v.get("hold_cm") or 0.0, "gap_rent": v.get("gap_rent") or 0.0, "gap_cm": v.get("gap_cm") or 0.0,
                     "not_in_ledger": [f["id"] for f in fixes.get(w.isoformat(), []) if v.get("ledger") and f["action"] in ("adjust", "move")], "savings_to_date": round(sum(a for d_, a in sav if d_ <= w), 2),"week_ending": w.isoformat(), "relinked": bool(v.get("relinked")), "due": in_stay, "paycheck": bool(v["source"]), "source": v["source"], "override": bool(v.get("override")),
                     "invoices": v["invoices"], "rent_deferred": dr, "cm_deferred": dc, "rent_waived": (w, "rent") in waived, "cm_waived": (w, "cm") in waived,
                     "rent_paid": round(v["rent"], 2), "cm_paid": round(v["cm"], 2), "rent_pending": round(v["rent_pending"], 2), "cm_pending": round(v["cm_pending"], 2),
                     "rent_balance": round(br, 2), "cm_balance": round(bc, 2),
                     "loc_owed": round(lo["owed"], 2), "loc_paid": round(lo["paid"], 2), "loc_balance": round(lb, 2),
                     "refs": [r for r in v.get("refs", []) if r["kind"] in ("moved_in", "moved_out")], "fixes": fixes.get(w.isoformat(), []),
                     "locked": bool(v.get("lock")), "lock": v.get("lock"), "old_portal": bool((v.get("lock") or {}).get("old_portal"))})
        sw = round(sum(a for d_, a in sav if d_ == w), 2)
        if "savings_week" in lk:  # locked: the typed amount is this week's savings; the difference carries into savings to date
            sav_shift += lk["savings_week"] - sw
            sw = lk["savings_week"]
        rows[-1].update(savings_week=sw, savings_to_date=round(rows[-1]["savings_to_date"] + sav_shift, 2), staff_moves=moves_by_week.get(w, []))
    if x["status"] == "active":
        loc = round(loc + loc_shift, 2)
    from .landlord_payables import passed, passthrough  # noqa: PLC0415
    pt, ticks = await passthrough(db, rid)
    for row in rows:
        row["landlord_paid"], row["landlord_through"] = passed(pt, ticks, rid, row["week_ending"], row.get("rent_paid") or 0), row["week_ending"] <= pt and (rid, row["week_ending"]) not in ticks
    hold = {k: round(sum((v.get(f"gap_{k}") or 0) for v in paid.values()), 2) for k in ("rent", "cm")}
    return {**_line(x, paid, dfr, other, loc), "ledger_line_of_credit": round(loc, 2), "undecided_hold": hold, "weeks_detail": rows[::-1]}


async def since_move_in(db, rid: str, out: dict) -> None:
    """Owner rule: the Line of Credit charges every stay week since move-in (the resident header's figure). The week card's running
    Balance carries the gap from before the ledger weeks as an opening amount, so its latest Balance and the LOC total match the header."""
    from .box_truth import paycheck_boxes  # noqa: PLC0415
    rows = out.get("weeks_detail") or []
    if not rows or out.get("status", "active") == "archived":
        return
    head = (await paycheck_boxes(db, rid))["line_of_credit"]
    carry = round(head - (rows[0].get("loc_balance") or 0), 2)  # rows are newest first
    if abs(carry) < 0.005:
        return
    for w in rows:
        w["loc_balance"], w["loc_opening"] = round((w.get("loc_balance") or 0) + carry, 2), carry
    out["line_of_credit"], out["loc_opening"] = round(head, 2), carry


DUES = {}  # the Rent & case management board, for read-only reuse (desk pulse)


def build(db, get_user) -> APIRouter:
    r = APIRouter(prefix="/fin/flow/dues", tags=["finance-flow"])

    @r.get("")
    async def dues(month: Optional[str] = None, week: Optional[str] = None, user=Depends(get_user)):
        _need(user)
        f, t = (date.fromisoformat(x) for x in period(month, week)[:2])
        res = await _residents(db)
        await seed_first_week(db, res)
        paid, dfr, oth = await _paid(db), await _deferred(db), await _other_credit(db, upto=t)
        from .statements import statement_checks, statement_paid  # noqa: PLC0415
        await statement_paid(db, paid)
        await apply_moves(db, paid)
        m = {"rent_expected": 0.0, "rent_collected": 0.0, "cm_expected": 0.0, "cm_collected": 0.0, "rent_deferred": 0.0, "cm_deferred": 0.0, "rent_pending": 0.0, "cm_pending": 0.0}
        for x in res:
            ws, dx = [w for w in x["weeks"] if f <= w <= t], dfr.get(x["id"], set())
            px = paid.get(x["id"], {})
            for k, rate in (("rent", RENT), ("cm", CM)):
                d = sum(1 for w in ws if (w, k) in dx)
                m[f"{k}_expected"] += sum(due(px.get(w), k) for w in ws if (w, k) not in dx)
                m[f"{k}_deferred"] += d * rate
        by_src = defaultdict(lambda: {"rent": 0.0, "cm": 0.0, "rent_pending": 0.0, "cm_pending": 0.0})
        for weeks_paid in paid.values():
            for w, v in weeks_paid.items():
                if f <= w <= t:
                    src = by_src[{"invoice": "invoice", "paycheck": "outside"}.get(v["source"], v["source"] or "other")]
                    for k in ("rent", "cm", "rent_pending", "cm_pending"):
                        src[k] += v[k]
                    m["rent_collected"] += v["rent"]
                    m["cm_collected"] += v["cm"]
                    m["rent_pending"] += v["rent_pending"]
                    m["cm_pending"] += v["cm_pending"]
        rent_all = sum(v["rent"] for wp in paid.values() for w, v in wp.items() if LANDLORD_START <= w <= t)
        rent_float_all = sum(v["rent_pending"] for wp in paid.values() for w, v in wp.items() if LANDLORD_START <= w <= t)
        cm_float_all = sum(v["cm_pending"] for wp in paid.values() for w, v in wp.items() if w <= t)
        cm_all = sum(v["cm"] for wp in paid.values() for w, v in wp.items() if w <= t)
        landlord_ids = [v["id"] async for v in db[C["vendors"]].find({"type": "landlord"}, {"_id": 0, "id": 1})]
        checks = [{"id": e["id"], "date": e["occurred_at"][:10], "amount": round(e.get("amount") or 0, 2), "notes": e.get("notes") or "", "legacy": bool(e.get("legacy_import")), "keep": e.get("source") == "pay_landlord"}
                  async for e in db["fin_landlord_escrow"].find({"kind": "debit", "voided": {"$ne": True}, "archived": {"$ne": True}, "occurred_at": {"$lt": (t + timedelta(days=1)).isoformat()}}, {"_id": 0}).sort("occurred_at", -1)]
        checks = [{**c, "deduction": bool(DEDUCT.search(c["notes"]))} for c in await statement_checks(db, checks, t.isoformat()) if c["date"] >= LANDLORD_START.isoformat()]
        checks, report = await report_checks(db, checks, t)
        landlord_paid = sum(c["amount"] for c in checks if not c["deduction"])
        deducted = sum(c["amount"] for c in checks if c["deduction"])
        oth_before = await _other_credit(db, upto=f - timedelta(days=1))
        locs = await ledger_loc(db, upto=t)
        lines = [{**_line(cut(x, t), paid.get(x["id"], {}), dfr.get(x["id"], set()), oth.get(x["id"], 0.0), locs.get(x["id"], 0.0)),
                  "period": _in_period(x, paid.get(x["id"], {}), dfr.get(x["id"], set()), f, t, oth.get(x["id"], 0.0) - oth_before.get(x["id"], 0.0))}
                 for x in res if in_stay(x, t)]
        in_p = [c for c in checks if f.isoformat() <= c["date"] <= t.isoformat()]
        p_paid, p_ded = sum(c["amount"] for c in in_p if not c["deduction"]), sum(c["amount"] for c in in_p if c["deduction"])
        from .org_ledger import rent_escrow_received  # noqa: PLC0415
        esc = await rent_escrow_received(db, f.isoformat(), t.isoformat())  # monthly landlord payables follow the money (same as the TEA Organization Ledger)
        safe = round(esc - p_paid - p_ded, 2) + 0.0
        pt = {"rent_collected": round(m["rent_collected"], 2), "landlord_paid": round(p_paid, 2), "deducted": round(p_ded, 2), "rent_escrow_received": esc,
              "rent_received": round(m["rent_collected"], 2), "rent_pending": round(m["rent_pending"], 2), "cm_received": round(m["cm_collected"], 2), "cm_pending": round(m["cm_pending"], 2),
              "safe_to_write_check": max(safe, 0.0), "paid_ahead_of_funds": round(max(-safe, 0.0), 2) + 0.0, "floating_rent": round(m["rent_pending"], 2),
              "cm_available_for_operations": round(m["cm_collected"], 2),
              "owed_to_landlord": safe, "cm_collected": round(m["cm_collected"], 2),
              "line_of_credit_added": round(sum(x["period"]["added"] for x in lines), 2), "late": sum(1 for x in lines if x["period"]["late"]),
              "rent_late": sum(1 for x in lines if x["period"]["rent_short"] > 0), "cm_late": sum(1 for x in lines if x["period"]["cm_short"] > 0),
              "due": sum(1 for x in lines if x["period"]["weeks"]), "checks": len(in_p),
              "paid_by": [{"key": k, "label": SRC_LABEL.get(k, k.title()), **{a: round(b, 2) for a, b in v.items()}} for k, v in sorted(by_src.items(), key=lambda z: list(SRC_LABEL).index(z[0]) if z[0] in SRC_LABEL else 9)]}
        return {"month": month, "week": week and t.isoformat(), "rates": {"rent": RENT, "cm": CM}, "month_totals": {k: round(v, 2) for k, v in m.items()},
                "to_date": {"rent_collected": round(rent_all, 2), "landlord_paid": round(landlord_paid, 2), "owed_to_landlord": round(rent_all - landlord_paid - deducted, 2),
                            "deducted": round(deducted, 2), "since": LANDLORD_START.isoformat(),
                            "rent_pending": round(rent_float_all, 2), "cm_pending": round(cm_float_all, 2),
                            "safe_to_write_check": round(max(rent_all - landlord_paid - deducted, 0.0), 2), "paid_ahead_of_funds": round(max(landlord_paid + deducted - rent_all, 0.0), 2),
                            "landlord_tracked": bool(landlord_ids), "report": report, "landlord_checks": checks, "cm_collected": round(cm_all, 2)},
                "period": {"date_from": f.isoformat(), "date_to": t.isoformat(), **pt},
                "counts": {"active": len(lines), "rent_unpaid": sum(1 for x in lines if x["rent_weeks_behind"] >= 1), "cm_unpaid": sum(1 for x in lines if x["cm_weeks_behind"] >= 1)}, "line_of_credit": round(sum(x["line_of_credit"] for x in lines), 2),
                "residents": sorted(lines, key=lambda x: -x["line_of_credit"])}

    DUES["board"] = dues

    async def _weeks(rid: str, upto: date | None = None) -> dict:
        return await weeks_for(db, rid, upto)

    @r.get("/{rid}")
    async def resident_weeks(rid: str, month: Optional[str] = None, week: Optional[str] = None, user=Depends(get_user)):
        _need(user)
        from .invoice_pc_sync import sync  # noqa: PLC0415
        await sync(db, rid)
        out = await _weeks(rid, date.fromisoformat(period(month, week)[1]) if month or week else None)
        await since_move_in(db, rid, out)
        if user.get("role") in ("partner_user", "resident"):  # out-of-order reason is staff-only
            for w in out.get("weeks_detail") or []:
                for p in w.get("paychecks_went") or []:
                    p.pop("order_note", None)
        return out

    @r.post("/{rid}/defer")
    async def defer(rid: str, body: DeferIn, user=Depends(get_user)):
        _need(user)
        try:
            w = date.fromisoformat(body.week)
        except ValueError:
            raise HTTPException(status_code=422, detail="Week must be a date like 2026-10-16")
        if w != friday(w):
            raise HTTPException(status_code=422, detail="Week must be a week-ending Friday")
        x = next((y for y in await _residents(db) if y["id"] == rid), None)
        if not x or w not in x["weeks"]:
            raise HTTPException(status_code=404, detail="That week isn't in this resident's stay")
        if await db["fin_dues_week_locks"].find_one({"resident_id": rid, "week": w.isoformat(), "active": True}, {"_id": 1}):
            raise HTTPException(status_code=409, detail="This week was manually corrected and is locked — unlock it first to defer it")
        key = {"resident_id": rid, "week": w.isoformat(), "kind": body.kind}
        if body.deferred:
            await db[DEFER].update_one(key, {"$setOnInsert": {**key, "by": actor(user), "at": now()}}, upsert=True)
        else:
            await db[DEFER].delete_one(key)
        return await _weeks(rid)

    return r
