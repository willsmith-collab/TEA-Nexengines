"""Ledger-only week board (weeks ending on/after the Oct 1, 2026 cutover). Each week runs Monday 12:00 AM ET to the next Monday.
Rent / CM settled, Cash in Hand, Savings and 'Paycheck went to' come only from fin_transactions; typed fixes and saved placements
are never money here. Voided rows and their void counters drop out together; partial counters count. Nothing is written."""
import re
from collections import defaultdict
from datetime import date, timedelta

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from pymongo.errors import DuplicateKeyError

from .common import C, actor, new_id, now, post_row, require_super
from .flow import _et

CUTOVER = date(2026, 10, 1)
NOT_MONEY = {"weekly_assessment", "week_loc", "week_loc_pair", "dues_week_adjust", "rent_roll"}  # charges, LOC rolls, typed-fix mirrors, Rent roll bill settlements
PAY_REFS = {"fin_paychecks", "legacy:paycheck_backfill", "paycheck_correction", "selflog_undo"}
PART = {"program_fee": "PACT Fee", "escrow": "Rent", "loan": "Line of Credit", "checking": "Cash in Hand", "savings": "Savings", "tithe": "Tithe"}
DIFF = "fin_ledger_diff"


def wk_of(d: date) -> date:
    return d - timedelta(days=d.weekday()) + timedelta(days=4)


def ledger_week(w: date) -> bool:
    return w >= CUTOVER


_PRE: dict = {}


async def _pre_refs(db) -> set:
    """Statement references counted in weeks before the cutover; cached until any statement changes."""
    sig = tuple(sorted([(st["id"], len(st.get("log") or []), st.get("updated_at") or "") async for st in db["fin_statements"].find(
        {"status": "ready", "archived": {"$ne": True}}, {"_id": 0, "id": 1, "log": 1, "updated_at": 1})]))
    if _PRE.get("sig") != sig:
        pre = set()
        async for st in db["fin_statements"].find({"status": "ready", "archived": {"$ne": True}}, {"_id": 0, "lines": 1}):
            for ln in st["lines"]:
                dd = ln.get("date_moved") or ln.get("date_earned")
                if ln.get("kind") in ("rent", "cm") and not ln.get("removed") and dd and wk_of(date.fromisoformat(dd[:10])) < CUTOVER:
                    pre.add((ln.get("reference") or "").upper())
        _PRE.update(sig=sig, refs=pre)
    return _PRE["refs"]


async def ledger_map(db, rid: str | None = None) -> dict:
    """{rid: {week: {rent, cm, rent_pending, cm_pending, cash, savings, logged, went, invoices, refs, source, ledger}}} for ledger weeks."""
    q = {"resident_id": rid} if rid else {"resident_id": {"$ne": None}}
    since = (CUTOVER - timedelta(days=7)).isoformat()
    pcs = {p["id"]: p async for p in db[C["paychecks"]].find(q, {"_id": 0, "history": 0})}
    rows = await db[C["transactions"]].find({**q, "bucket": {"$in": list(PART) + ["payroll"]}, "excluded_from_balance": {"$ne": True}, "voided": {"$ne": True}, "void_of": None,
                                             "$or": [{"created_at": {"$gte": since}}, {"dues_week": {"$gte": CUTOVER.isoformat()}}, {"reference_id": {"$in": list(pcs)}}]},
                                            {"_id": 0, "legacy": 0}).to_list(200000)
    fund = {}
    async for e in db["fin_funding_events"].find({"txn_id": {"$in": [t["id"] for t in rows if t["bucket"] in ("escrow", "program_fee")]}}, {"_id": 0, "txn_id": 1, "status": 1, "changed_at": 1}).sort("changed_at", 1):
        fund[e["txn_id"]] = e["status"]
    from .selflog_undo import lines_for, pay_week, pinned  # noqa: PLC0415
    pins = {p["line_id"]: date.fromisoformat(p["week"]) for p in await pinned(db, rid)}
    lpc = {x["id"]: x.get("paycheck_id") async for x in db[C["invoice_lines"]].find(q, {"_id": 0, "id": 1, "paycheck_id": 1})}
    from .selflog_undo import unpaid  # noqa: PLC0415
    lns = await lines_for(db, rid)
    inv_wk = {lpc[x["id"]]: pins.get(x["id"]) or pay_week(x["inv"]) for x in lns if lpc.get(x["id"])}  # employer-invoice pay lands in the invoice's pay week
    waiting = {lpc[x["id"]] for x in lns if lpc.get(x["id"]) and unpaid(x["inv"])}  # employer hasn't paid the invoice yet
    from .selflog_undo import _refs  # noqa: PLC0415
    pre = await _pre_refs(db)  # paychecks the old statements already counted before the cutover: their rows must not count twice
    pre_pc = {pid for pid, p in pcs.items() if _refs(p) & pre}
    from .pc_place import pc_week  # noqa: PLC0415
    first = {}  # fallback only: week of a paycheck's earliest ledger row when it has no received/for-week date
    for t in rows:
        if t.get("reference_id") in pcs and t.get("reference_type") in ("fin_paychecks", "legacy:paycheck_backfill"):
            d = _et(t["created_at"])
            first[t["reference_id"]] = min(first.get(t["reference_id"], d), d)
    pc_wk = {pid: pc_week(p) for pid, p in pcs.items()}  # same week the board, Fix it with me and undo-selflog plan() use
    out = defaultdict(lambda: defaultdict(lambda: {"rent": 0.0, "cm": 0.0, "rent_pending": 0.0, "cm_pending": 0.0, "cash": 0.0, "savings": 0.0, "logged": 0.0,
                                                   "went": {}, "invoices": [], "refs": [], "source": None, "ledger": True}))
    for t in rows:
        pid = t.get("reference_id") if t.get("reference_id") in pcs else None
        if t.get("dues_week"):
            w = date.fromisoformat(t["dues_week"])
        elif pid and inv_wk.get(pid):
            w = inv_wk[pid]
        elif pid and pc_wk.get(pid):
            w = pc_wk[pid]
        elif pid and pid in first:
            w = wk_of(first[pid])
        else:
            w = wk_of(_et(t["created_at"]))
        if not ledger_week(w) or t.get("reference_type") in NOT_MONEY or t.get("type") == "assessment" or (pid in pre_pc and t["bucket"] in ("escrow", "program_fee")):
            continue
        v, a = out[t["resident_id"]][w], (t["amount"] if t["direction"] == "credit" else -t["amount"])
        if t["bucket"] in ("escrow", "program_fee"):
            k = "rent" if t["bucket"] == "escrow" else "cm"
            if pid in waiting:  # owner, Jun 2026: rent / PACT Fee stay pending until the employer pays the invoice
                v[f"{k}_pending"] += a
                v["awaiting"] = True
            else:
                v[k] += a
            v["source"] = v["source"] or "ledger"
            v["refs"].append({"kind": "ledger", "id": t["id"], "label": (t.get("description") or "")[:120], "rent": a if k == "rent" else 0.0, "cm": a if k == "cm" else 0.0,
                              "funding": fund.get(t["id"]) or "received", "date": t["created_at"][:10]})
        elif t["bucket"] == "checking" and (pid or t.get("reference_type") in PAY_REFS):
            v["cash"] += a
        elif t["bucket"] == "savings":
            v["savings"] += a
        if pid and t["bucket"] != "payroll":
            g = v["went"].setdefault(pid, {"paycheck_id": pid, "employer": pcs[pid].get("employer") or "Paycheck", "gross": pcs[pid].get("gross_amount") or 0, "parts": {}, "unplaced": 0.0, "pending": False})
            g["pending"] = g["pending"] or fund.get(t["id"]) == "pending_employer"
            g["parts"][PART[t["bucket"]]] = round(g["parts"].get(PART[t["bucket"]], 0) + a, 2)
    from .pc_place import order_note  # noqa: PLC0415
    for r_, weeks in out.items():
        for w, v in weeks.items():
            for pid in v["went"]:
                v["gross"] = (v.get("gross") or 0) + (pcs[pid].get("gross_amount") or 0)  # for the 35% safety-floor check
                if pcs[pid]["status"] == "verified" and not pcs[pid].get("archived"):  # logged even while the employer hasn't paid; settled stays pending until it does
                    v["logged"] += pcs[pid].get("gross_amount") or 0
            v["went"] = [{**g, "parts": {k: a for k, a in g["parts"].items() if abs(a) > 0.004}, **order_note(pcs[g["paycheck_id"]])} for g in v["went"].values()]
    await _awaiting(db, out, rid)
    return out


async def _awaiting(db, out, rid) -> None:
    """An unpaid employer invoice line paid in this week with no settled money behind it reads Awaiting employer."""
    from .selflog_undo import lines_for, pay_week, pinned, split_line, unpaid  # noqa: PLC0415
    pins = {p["line_id"]: date.fromisoformat(p["week"]) for p in await pinned(db, rid)}
    fw = {}
    pcs = {}
    async for p in db[C["paychecks"]].find({"id": {"$in": [x.get("paycheck_id") for x in await db[C["invoice_lines"]].find(
            {"resident_id": rid} if rid else {"resident_id": {"$ne": None}}, {"_id": 0, "paycheck_id": 1}).to_list(50000) if x.get("paycheck_id")]}}, {"_id": 0, "id": 1, "status": 1, "for_week": 1}):
        pcs[p["id"]] = p["status"]
        if p.get("for_week"):
            fw[p["id"]] = date.fromisoformat(p["for_week"])
    lp = {x["id"]: x.get("paycheck_id") async for x in db[C["invoice_lines"]].find({"resident_id": rid} if rid else {"resident_id": {"$ne": None}}, {"_id": 0, "id": 1, "paycheck_id": 1})}
    due = {i["id"]: i.get("due_date") async for i in db[C["invoices"]].find({"flow": "receivable"}, {"_id": 0, "id": 1, "due_date": 1})}
    for x in await lines_for(db, rid):
        w = pins.get(x["id"]) or pay_week(x["inv"])
        if not w or not ledger_week(w):
            continue
        v = out[x["resident_id"]][w]
        paid = x["inv"]["status"] == "paid"
        v["invoices"].append({"id": x["inv"]["id"], "number": x["inv"]["invoice_number"], "amount": round(x.get("line_pay") or 0, 2), "settled": paid,
                              "can_mark_paid": x["inv"]["status"] == "approved", "invoice_date": x["inv"].get("invoice_date"), "due_date": due.get(x["inv"]["id"]),
                              "balance_due": round((x["inv"].get("total_amount") or 0) - (x["inv"].get("paid_amount") or 0), 2)})
        if unpaid(x["inv"]) and pcs.get(lp.get(x["id"])) != "verified":
            cm, rent = split_line(x.get("line_pay") or 0)
            v["rent_pending"] += max(rent - max(v["rent"], 0), 0)
            v["cm_pending"] += max(cm - max(v["cm"], 0), 0)
            v["source"] = v["source"] or "invoice"
            v["awaiting"] = True


async def decisions(db, rid: str | None = None) -> dict:
    return {(d["resident_id"], d["week"]): d async for d in db[DIFF].find({"resident_id": rid} if rid else {}, {"_id": 0})}


async def ledger_override(db, out: dict, rid: str | None = None) -> None:
    """Replace ledger weeks with ledger money. The old shown amount the ledger lacks is held for the Line of Credit roll
    until a super admin decides it in the difference report (so nothing new rolls or posts on its own)."""
    led, dec = await ledger_map(db, rid), await decisions(db, rid)
    for r_ in set(out) | set(led):
        if rid and r_ != rid:
            continue
        mine = out.setdefault(r_, {})
        for w in {w for w in mine if ledger_week(w)} | set(led.get(r_, {})):
            old = mine.get(w) or {}
            new = dict(led.get(r_, {}).get(w) or {"rent": 0.0, "cm": 0.0, "rent_pending": 0.0, "cm_pending": 0.0, "cash": 0.0, "savings": 0.0, "logged": 0.0, "went": [],
                                                   "invoices": [], "refs": [], "source": None, "ledger": True})
            d = dec.get((r_, w.isoformat()))
            for k in ("rent", "cm"):
                was = round((old.get(k) or 0) + (old.get(f"{k}_pending") or 0), 2)
                now_ = round(new[k] + new[f"{k}_pending"], 2)
                new[f"old_{k}"] = was
                new[f"hold_{k}"] = round(was - now_, 2) if not d else 0.0  # keeps the LOC roll on the old amount until decided
                new[f"gap_{k}"] = round(max(was - max(now_, 0), 0), 2) if not d else 0.0
            new["relinked"] = bool(old.get("relinked"))
            if old.get("ministry_rent"):  # rent covered by ministry stays off what's owed to the landlord
                new["ministry_rent"] = old["ministry_rent"]
            mine[w] = new


async def diff_rows(db) -> list:
    """Every resident-week (from the cutover) where the old board's Rent / CM differs from the ledger."""
    from .dues import _paid, _residents, apply_moves, friday  # noqa: PLC0415
    from .statements import statement_paid  # noqa: PLC0415
    old = await _paid(db)
    await statement_paid(db, old)
    await apply_moves(db, old, ledger=False)
    new, dec = await ledger_map(db), await decisions(db)
    names = {x["id"]: x for x in await _residents(db)}
    today, out = friday(date.today()), []
    for rid in set(old) | set(new):
        x = names.get(rid)
        if not x:
            continue
        for w in sorted({w for w in (old.get(rid) or {}) if ledger_week(w)} | set(new.get(rid) or {})):
            if w > today:
                continue
            o, n = (old.get(rid) or {}).get(w) or {}, (new.get(rid) or {}).get(w) or {}
            vals = {f"{s}_{k}": round((src.get(k) or 0) + (src.get(f"{k}_pending") or 0), 2) for s, src in (("old", o), ("new", n)) for k in ("rent", "cm")}
            d = dec.get((rid, w.isoformat()))
            if not d and abs(vals["old_rent"] - vals["new_rent"]) < 0.005 and abs(vals["old_cm"] - vals["new_cm"]) < 0.005:
                continue
            out.append({"resident_id": rid, "resident": x["name"], "status": x["status"], "week": w.isoformat(), **vals, "old_source": o.get("source"),
                        "rent_gap": round(max(vals["old_rent"] - max(vals["new_rent"], 0), 0), 2), "cm_gap": round(max(vals["old_cm"] - max(vals["new_cm"], 0), 0), 2),
                        "decision": d and {k: d.get(k) for k in ("decision", "by", "at", "note", "txn_ids")}})
    return sorted(out, key=lambda r: (r["resident"], r["week"]))


class FixIn(BaseModel):
    resident_id: str
    week: str
    confirm: bool = False


FIX_NOTE = "Ledger value accepted as correct · old-portal gap cleared"


class DecideIn(BaseModel):
    rows: list[dict]
    decision: str  # "post" | "leave"
    note: str
    confirm: bool = False


def build(db, get_user) -> APIRouter:
    r = APIRouter(prefix="/fin/ledger-diff", tags=["finance-flow"])

    @r.get("")
    async def report(user=Depends(get_user)):
        require_super(user, "see the ledger difference report")
        rows = await diff_rows(db)
        open_ = [x for x in rows if not x["decision"]]
        return {"cutover": CUTOVER.isoformat(), "rows": rows, "open": len(open_), "open_rent_gap": round(sum(x["rent_gap"] for x in open_), 2),
                "open_cm_gap": round(sum(x["cm_gap"] for x in open_), 2)}

    @r.post("/fix")
    async def fix_week(body: FixIn, user=Depends(get_user)):
        """One resident, one week: accept the ledger value for an old-portal gap. Preview shows the exact effect; confirm applies it."""
        require_super(user, "fix ledger gaps")
        from .dues import weeks_for  # noqa: PLC0415
        row = next((x for x in await diff_rows(db) if x["resident_id"] == body.resident_id and x["week"] == body.week), None)
        if not row or row["decision"] or (row["rent_gap"] <= 0.004 and row["cm_gap"] <= 0.004):
            raise HTTPException(status_code=409, detail="No open gap for this resident and week")
        doc = {"id": new_id(), "resident_id": row["resident_id"], "week": row["week"], "decision": "leave", "note": FIX_NOTE, "by": actor(user), "at": now(),
               "old_rent": row["old_rent"], "new_rent": row["new_rent"], "old_cm": row["old_cm"], "new_cm": row["new_cm"], "txn_ids": []}
        pick = lambda d: {k: round(d.get(k) or 0, 2) for k in ("rent_behind", "cm_behind", "line_of_credit")}  # noqa: E731
        gap = {"rent_gap": row["rent_gap"], "cm_gap": row["cm_gap"], "old_rent": row["old_rent"], "old_cm": row["old_cm"], "new_rent": row["new_rent"], "new_cm": row["new_cm"]}
        if not body.confirm:
            before = pick(await weeks_for(db, row["resident_id"]))
            try:
                await db[DIFF].insert_one({**doc})
                after = pick(await weeks_for(db, row["resident_id"]))
            finally:
                await db[DIFF].delete_one({"id": doc["id"]})
            return {"preview": True, **gap, "before": before, "after": after}
        try:
            await db[DIFF].insert_one({**doc})
        except DuplicateKeyError:
            raise HTTPException(status_code=409, detail="Already fixed") from None
        return {"fixed": True, **gap, "after": pick(await weeks_for(db, row["resident_id"], sync=True))}

    @r.post("/decide")
    async def decide(body: DecideIn, user=Depends(get_user)):
        require_super(user, "post old board amounts to the ledger")
        note = body.note.strip()
        if len(re.findall(r"[A-Za-z]", note)) < 5:
            raise HTTPException(status_code=422, detail="Write a reason of at least 5 letters")
        if body.decision not in ("post", "leave"):
            raise HTTPException(status_code=422, detail="Pick Post to ledger or Leave as ledger")
        want = {(x.get("resident_id"), x.get("week")) for x in body.rows}
        rows = [x for x in await diff_rows(db) if (x["resident_id"], x["week"]) in want and not x["decision"]]
        total = {"rows": len(rows), "rent": round(sum(x["rent_gap"] for x in rows), 2), "cm": round(sum(x["cm_gap"] for x in rows), 2)}
        if not body.confirm:
            return {"preview": True, **total}
        who, done = actor(user), []
        for x in rows:
            try:
                await db[DIFF].insert_one({"id": new_id(), "resident_id": x["resident_id"], "week": x["week"], "decision": body.decision, "note": note, "by": who, "at": now(),
                                           "old_rent": x["old_rent"], "new_rent": x["new_rent"], "old_cm": x["old_cm"], "new_cm": x["new_cm"], "txn_ids": []})
            except DuplicateKeyError:
                continue
            ids = []
            if body.decision == "post":
                for bucket, amt, lbl in (("escrow", x["rent_gap"], "Rent"), ("program_fee", x["cm_gap"], "PACT Fee")):
                    if amt > 0.004:
                        row = await post_row(db, user, resident_id=x["resident_id"], type="deposit", bucket=bucket, amount=amt, direction="credit",
                                             description=f"{lbl} from the old board posted to the ledger · week ending {x['week']} · {note}"[:300],
                                             reference_type="ledger_catchup", reference_id=f"{x['resident_id']}:{x['week']}", reason=note, dues_week=x["week"])
                        ids.append(row["id"])
                await db[DIFF].update_one({"resident_id": x["resident_id"], "week": x["week"]}, {"$set": {"txn_ids": ids}})
            await db.fin_audit_log.insert_one({"id": new_id(), "action": f"ledger_diff.{body.decision}", "by": who, "at": now(), "resident_id": x["resident_id"], "week": x["week"],
                                               "reason": note, "old_rent": x["old_rent"], "new_rent": x["new_rent"], "old_cm": x["old_cm"], "new_cm": x["new_cm"], "txn_ids": ids})
            done.append(x["resident_id"])
        from .dues import weeks_for  # noqa: PLC0415
        for rid in set(done):  # a decided week now rolls to the Line of Credit like any other
            await weeks_for(db, rid, sync=True)
        return {"ok": True, **total, "decided": len(done)}

    return r


async def startup(db) -> None:
    await db[DIFF].create_index([("resident_id", 1), ("week", 1)], unique=True)
