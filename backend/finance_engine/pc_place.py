"""Where each paycheck went, and placing old-site statement Rent / CM lines on the week of the paycheck that paid them.
A line placed by its paycheck reference: automatic when an employer invoice / vendor check backs the paycheck; a self-logged
paycheck waits for staff approval; no paycheck found → 'Paycheck placement unclear' in the Problems Inbox. Ledger untouched."""
from datetime import date, timedelta

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel

from .common import C, actor, now, require_super
from .dues import _d, friday, received, weeks_for

COLL = "fin_pc_placement"
PART = {"program_fee": "CM", "escrow": "Rent", "loan": "LOC", "checking": "Cash in Hand", "savings": "Savings", "penalty": "Penalties"}
SKIP = ("payroll", "overhead", "life_llc", "payout", "penalty")


def pc_week(p: dict) -> date | None:
    d = _d(p["vendor_received_at"]) if p.get("vendor_received_at") and p.get("vendor_status") != "waiting" else received(p)
    if p.get("for_week"):
        return date.fromisoformat(p["for_week"])
    if p.get("invoice_week"):  # an invoice's paycheck counts in the invoice's week
        return date.fromisoformat(p["invoice_week"])
    if not (p.get("vendor_received_at") and p.get("vendor_status") != "waiting") and _d(p.get("pay_period_end")):
        return friday(_d(p["pay_period_end"]))  # outside-employment paycheck covers the week worked, even if logged late
    return friday(d) if d else None


def order_note(p: dict) -> dict:
    """'Logged out of order by [staff] · reason' for the week board (staff-only screens)."""
    wf = p.get("waterfall") or {}
    if not wf.get("order_skipped"):
        return {}
    by = wf.get("skipped_by") or (wf.get("reviewed") or {}).get("by") or {}
    return {"order_note": {"by": by.get("name") or by.get("email") or "staff", "note": wf.get("note") or (wf.get("reviewed") or {}).get("note")}}


async def placed_weeks(db, rid: str | None = None) -> dict:
    """resident → week → {rent, cm} the week's verified paychecks actually posted to Rent (escrow) / CM (program fee)."""
    q = {"resident_id": rid} if rid else {}
    pcs = {p["id"]: p async for p in db[C["paychecks"]].find({**q, "status": "verified", "archived": {"$ne": True}}, {"_id": 0, "legacy": 0, "history": 0})}
    out = {}
    async for t in db[C["transactions"]].find({**q, "reference_id": {"$in": list(pcs)}, "bucket": {"$in": ["escrow", "program_fee"]}, "excluded_from_balance": {"$ne": True}},
                                              {"_id": 0, "reference_id": 1, "bucket": 1, "amount": 1, "direction": 1}):
        p = pcs[t["reference_id"]]
        w = pc_week(p)
        if w:
            a = out.setdefault(p["resident_id"], {}).setdefault(w, {"rent": 0.0, "cm": 0.0})
            a["rent" if t["bucket"] == "escrow" else "cm"] += t["amount"] if t["direction"] == "credit" else -t["amount"]
    return out


async def went_to(db, rid: str) -> dict:
    """week → [{paycheck, gross, parts (from the ledger lines it posted), unplaced}] — not recalculated."""
    pcs = await db[C["paychecks"]].find({"resident_id": rid, "status": "verified", "archived": {"$ne": True}}, {"_id": 0, "legacy": 0, "history": 0}).to_list(2000)
    parts = {p["id"]: {} for p in pcs}
    async for t in db[C["transactions"]].find({"resident_id": rid, "reference_id": {"$in": list(parts)}, "excluded_from_balance": {"$ne": True}},
                                              {"_id": 0, "reference_id": 1, "bucket": 1, "amount": 1, "direction": 1}):
        if t["bucket"] in SKIP:
            continue
        sign = 1 if t["direction"] == "credit" else -1
        k = PART.get(t["bucket"], t["bucket"])
        parts[t["reference_id"]][k] = round(parts[t["reference_id"]].get(k, 0) + sign * t["amount"], 2)
    out = {}
    for p in pcs:
        w = pc_week(p)
        if not w:
            continue
        pp = {k: v for k, v in sorted(parts[p["id"]].items(), key=lambda kv: list(PART.values()).index(kv[0]) if kv[0] in PART.values() else 9) if abs(v) > 0.004}
        tithe = round((p.get("split") or {}).get("tithe", 0) or 0, 2)
        if tithe > 0.004:
            pp["Tithe"] = tithe
        out.setdefault(w.isoformat(), []).append({"paycheck_id": p["id"], "employer": p.get("employer") or "Paycheck", "gross": round(p.get("gross_amount") or 0, 2),
                                                  "parts": pp, "unplaced": round((p.get("gross_amount") or 0) - sum(pp.values()), 2),
                                                  **order_note(p)})
    return out


async def _find_pc(db, rid: str, ref: str) -> dict | None:
    if not ref:
        return None
    lo = ref.lower()
    return await db[C["paychecks"]].find_one({"resident_id": rid, "status": {"$ne": "voided"}, "$or": [{"statement_ref": ref}, {"id": {"$regex": f"^{lo}"}},
                                              {"legacy.source_id": {"$regex": f"^{lo}"}}, {"legacy.id": {"$regex": f"^{lo}"}}]}, {"_id": 0, "legacy": 0, "history": 0})


async def scan(db, rid: str) -> list:
    """Every statement Rent / CM line for this resident: posted week vs its paycheck's week, and how sure we are."""
    from .statements import locked, statement_rows  # noqa: PLC0415
    stmts = await locked(db)
    inside = lambda w: any(s["header"]["period_start"] <= w.isoformat() <= s["header"]["period_end"] for s in stmts)  # noqa: E731
    dfr = {(d["week"], d["kind"]) async for d in db.fin_dues_deferrals.find({"resident_id": rid}, {"_id": 0, "week": 1, "kind": 1})}
    out = []
    for x in await statement_rows(db, stmts, "0000-01-01", "9999-12-31"):
        if x["type"] not in ("rent", "cm") or x["resident_id"] != rid:
            continue
        st = next(s for s in stmts if s["id"] == x["statement_id"])
        w0 = friday(date.fromisoformat(x["effective_date"]))
        if w0 > date.fromisoformat(st["header"]["period_end"]):
            w0 -= timedelta(days=7)
        p = await _find_pc(db, rid, x.get("reference") or "")
        w1 = pc_week(p) if p else None
        backed = bool(p and (p.get("invoice_id") or p.get("vendor_received_at") or p.get("legacy_import")))
        status = ("unclear" if not w1 or not inside(w1) or w1 > w0 + timedelta(days=28) else "same" if w1 == w0
                  else "deferred" if (w1.isoformat(), x["type"]) in dfr else "auto" if backed else "approval")
        out.append({"row_id": x["id"], "kind": x["type"], "amount": x["amount"], "reference": x.get("reference") or "", "from_week": w0.isoformat(),
                    "to_week": (w1 or w0).isoformat(), "paycheck_id": p and p["id"], "status": status, "description": x["description"]})
    return out


SNAP = ("rent_paid", "cm_paid", "loc_paid", "week_rent_owed", "week_cm_owed", "loc_balance")


async def dry_run(db, rid: str, pick: set | None = None) -> dict:
    rows = await scan(db, rid)
    mine = {x["row_id"]: x async for x in db[COLL].find({"resident_id": rid}, {"_id": 0})}
    go = {x["row_id"]: date.fromisoformat(x["to_week"]) for x in rows if (x["status"] == "auto" if pick is None else x["row_id"] in pick) and x["status"] in ("auto", "approval")}
    go.update({k: date.fromisoformat(v["to_week"]) for k, v in mine.items() if v["status"] == "placed" and k not in go})
    b0, b1 = await weeks_for(db, rid), await weeks_for(db, rid, sim={"placed": go})
    s0 = {w["week_ending"]: {k: w.get(k) for k in SNAP} for w in b0["weeks_detail"]}
    s1 = {w["week_ending"]: {k: w.get(k) for k in SNAP} for w in b1["weeks_detail"]}
    weeks = [{"week": w, "before": s0.get(w), "after": s1.get(w)} for w in sorted(set(s0) | set(s1)) if s0.get(w) != s1.get(w)]
    keep = ("line_of_credit", "rent_behind", "cm_behind", "rent_deferred", "cm_deferred")
    return {"rows": [{**x, "placed": mine.get(x["row_id"], {}).get("status") == "placed"} for x in rows], "weeks": weeks,
            "totals": {"before": {k: b0.get(k) for k in keep}, "after": {k: b1.get(k) for k in keep}}}


class ApproveIn(BaseModel):
    row_ids: list[str]


class ResolveIn(BaseModel):
    row_id: str
    to_week: str
    note: str


def build(db, get_user) -> APIRouter:
    r = APIRouter(prefix="/fin/flow/placement", tags=["finance-flow"])

    @r.get("/{rid}")
    async def preview(rid: str, pick: str | None = None, user=Depends(get_user)):
        require_super(user, "check paycheck placement")
        return await dry_run(db, rid, set(pick.split(",")) if pick is not None else None)

    @r.post("/{rid}/approve")
    async def approve(rid: str, body: ApproveIn, user=Depends(get_user)):
        """Write the ticked placements; every other line that doesn't sit on its paycheck week goes to the Problems Inbox."""
        require_super(user, "approve paycheck placement")
        d = await dry_run(db, rid, set(body.row_ids))
        if d["totals"]["before"] != d["totals"]["after"]:
            raise HTTPException(status_code=409, detail=f"Totals would change — not saved: {d['totals']}")
        who, ts = actor(user), now()
        for x in d["rows"]:
            if x["status"] in ("same", "deferred") or x["placed"]:
                continue
            ok = x["row_id"] in body.row_ids and x["status"] in ("auto", "approval")
            await db[COLL].update_one({"row_id": x["row_id"]}, {"$set": {**{k: x[k] for k in ("row_id", "kind", "amount", "reference", "from_week", "to_week", "paycheck_id", "description")},
                                                                         "resident_id": rid, "status": "placed" if ok else "unclear", "why": x["status"], "by": who, "at": ts}}, upsert=True)
        return await dry_run(db, rid)

    @r.post("/{rid}/resolve")
    async def resolve(rid: str, body: ResolveIn, user=Depends(get_user)):
        """'Fix it with me': staff pick the paycheck week for an unclear line."""
        require_super(user, "place a statement line")
        if len(body.note.strip()) < 5:
            raise HTTPException(status_code=422, detail="Write a note of at least 5 letters")
        wk = date.fromisoformat(body.to_week)
        if wk != friday(wk):
            raise HTTPException(status_code=422, detail="Pick a week-ending Friday")
        x = next((y for y in await scan(db, rid) if y["row_id"] == body.row_id), None)
        if not x:
            raise HTTPException(status_code=404, detail="Line not found")
        await db[COLL].update_one({"row_id": body.row_id}, {"$set": {**{k: x[k] for k in ("row_id", "kind", "amount", "reference", "from_week", "paycheck_id", "description")},
                                                                     "resident_id": rid, "to_week": wk.isoformat(), "status": "placed", "why": "staff",
                                                                     "note": body.note.strip(), "by": actor(user), "at": now()}}, upsert=True)
        return await dry_run(db, rid)

    @r.get("/{rid}/cash/{week}")
    async def cash_explain(rid: str, week: str, user=Depends(get_user)):
        """Every ledger line behind one week's Cash in Hand figure (same rows and week mapping as the board), plus other Cash in
        Hand lines dated that week that the figure doesn't count. Archived lines are listed but left out of the total."""
        if user.get("role") in ("partner_user", "resident"):
            raise HTTPException(status_code=403, detail="Staff only")
        from .dues import _et, _week_cash_map  # noqa: PLC0415
        try:
            wk = date.fromisoformat(week)
        except ValueError:
            raise HTTPException(status_code=422, detail="week must be a date (YYYY-MM-DD)") from None
        _, cash, recv = await _week_cash_map(db, rid)
        mine = [pid for pid, w in recv.items() if w == wk]
        rows = await db[C["transactions"]].find({"resident_id": rid, "bucket": "checking", "$or": [{"reference_id": {"$in": mine}}, {"created_at": {
            "$gte": f"{(wk - timedelta(days=7)).isoformat()}", "$lt": f"{(wk + timedelta(days=2)).isoformat()}"}}]}, {"_id": 0}).sort("created_at", 1).to_list(500)
        names = {p["id"]: p async for p in db[C["paychecks"]].find({"id": {"$in": mine}}, {"_id": 0, "id": 1, "employer": 1, "gross_amount": 1})}
        signed = lambda t: round(t["amount"] if t["direction"] == "credit" else -t["amount"], 2)  # noqa: E731
        figure, other = [], []
        for t in rows:
            row = {**t, "label": label(t), "signed": signed(t), "archived": bool(t.get("archived") or t.get("excluded_from_balance"))}
            if t.get("reference_id") in mine or (t.get("reference_type") == "dues_week_adjust" and t.get("dues_week") == week):
                figure.append(row)
            elif t.get("reference_id") not in recv and t.get("created_at") and friday(_et(t["created_at"])) == wk:
                other.append(row)
        total = round(sum(x["signed"] for x in figure if not x["archived"]), 2)
        fig = round(cash.get(wk, 0.0), 2)
        unplaced = [{"paycheck_id": p["paycheck_id"], "employer": p["employer"], "gross": p["gross"], "unplaced": p["unplaced"]}
                    for p in (await went_to(db, rid)).get(week, []) if abs(p["unplaced"]) > 0.004]
        return {"week": week, "figure": fig, "total": total, "unexplained": round(fig - total, 2), "lines": figure, "other": other,
                "unplaced": unplaced, "paychecks": list(names.values())}

    return r


def label(t: dict) -> str:
    rt, ty, d = t.get("reference_type") or "", t.get("type") or "", (t.get("description") or "").lower()
    return ("Typed on the week card" if rt == "dues_week_adjust" else "Moved by staff" if rt in ("dues_week_bucket", "resident_move") or ty == "transfer" else "Paycheck correction" if rt == "paycheck_correction"
            else "Paycheck placement" if ty == "paycheck_split" or rt in ("fin_paychecks", "legacy:paycheck_backfill") else "Advance" if "advance" in ty or "advance" in d
            else "NCN penalty" if "ncn" in d or "restitution" in d else "Weekly charge" if ty == "assessment" else "Correction" if ty == "correction"
            else ty.replace("_", " ").capitalize() or "Ledger line")
