"""Super-admin 'Fix this week' on the resident Rent / PACT Fee / Line of Credit week board.
Move a payment from one week to another, waive (clear) a deferral, or re-open it. Every change posts a memo debit/credit
pair on the ledger (net zero, kept out of balances and the Finance Report flow), writes a before/after change log, and
never edits or deletes an existing ledger line."""
import re
import uuid
from datetime import date
from typing import Literal, Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel

from .common import C, actor, derive_balances, now, post_row, require_super
from .dues import CM, DEFER, FIXES, RENT, _residents, friday, weeks_for
from .week_loc import _void, arrived_at, charged_at

BUCKET = {"rent": "escrow", "cm": "program_fee"}
LABEL = {"rent": "rent", "cm": "case management"}
SNAP = ("rent_paid", "cm_paid", "rent_deferred", "cm_deferred", "rent_waived", "cm_waived", "rent_balance", "cm_balance", "loc_owed", "loc_paid", "loc_balance", "cash_in_hand")
BUCKETS = {"checking": "Cash in Hand", "savings": "Savings", "loan": "Line of Credit", "escrow": "Rent", "program_fee": "PACT Fee"}


class FixIn(BaseModel):
    action: Literal["move", "waive", "reopen", "bucket", "adjust"]
    week: Optional[str] = None
    source_week: Optional[str] = None
    target_week: Optional[str] = None
    rent: float = 0
    cm: float = 0
    kinds: list[str] = []
    note: str
    from_bucket: Optional[str] = None
    to_bucket: Optional[str] = None
    amount: float = 0
    preview: bool = False
    field: Optional[str] = None
    target: Optional[float] = None


# week-card number → (bucket, direction that raises it, label). Rent / CM settled also count as paid that week.
ADJUST = {"rent_paid": ("escrow", "credit", "Rent settled"), "cm_paid": ("program_fee", "credit", "Case mgmt settled"),
          "loc_owed": ("loan", "debit", "LOC owed"), "loc_paid": ("loan", "credit", "LOC paid"),
          "cash_in_hand": ("checking", "credit", "Cash in Hand"), "savings_to_date": ("savings", "credit", "Savings")}


def money_s(v: float) -> str:
    return f"${v:,.2f}"


class MoveRow(BaseModel):
    from_bucket: str
    to_bucket: str
    amount: float = 0
    note: str = ""


class MovesIn(BaseModel):
    week: str
    moves: list[MoveRow]


def _fri(s: Optional[str], what: str) -> date:
    try:
        d = date.fromisoformat(s or "")
    except ValueError:
        raise HTTPException(status_code=422, detail=f"Pick the {what}") from None
    if d != friday(d):
        raise HTTPException(status_code=422, detail=f"The {what} must be a week-ending Friday")
    return d


def _snap(board: dict, weeks: set) -> dict:
    rows = {r["week_ending"]: {k: r.get(k) for k in SNAP} for r in board["weeks_detail"] if r["week_ending"] in weeks}
    return {"weeks": rows, "totals": {k: board.get(k) for k in ("rent_behind", "cm_behind", "rent_deferred", "cm_deferred", "line_of_credit")}}


async def _memo(db, user, rid: str, kind: str, amount: float, typ: str, debit_desc: str, credit_desc: str, debit_week: str, credit_week: str, fix_id: str) -> list:
    """Net-zero adjusting pair in the bucket for this kind, tagged to the weeks it touches."""
    ids = []
    for direction, desc, wk in (("debit", debit_desc, debit_week), ("credit", credit_desc, credit_week)):
        row = await post_row(db, user, resident_id=rid, type=typ, bucket=BUCKET[kind], amount=round(amount, 2), direction=direction, description=desc,
                             reference_id=fix_id, reference_type="dues_week_fix", excluded_from_balance=True, exclusion_reason="week_fix_memo", dues_week=wk, dues_kind=kind)
        ids.append(row["id"])
    return ids


def build(db, get_user) -> APIRouter:
    r = APIRouter(prefix="/fin/flow/dues", tags=["finance-flow"])

    @r.get("/{rid}/fixes")
    async def fixes(rid: str, user=Depends(get_user)):
        require_super(user, "see week fixes")
        return {"fixes": await db[FIXES].find({"resident_id": rid}, {"_id": 0}).sort("at", -1).to_list(500)}

    async def _avail(rid: str, wk: str) -> dict:
        """Bucket balances; Rent / CM can also give back what was paid toward this week (the weekly charge already used it)."""
        bal = dict(await derive_balances(rid, db))
        row = next((x for x in (await weeks_for(db, rid))["weeks_detail"] if x["week_ending"] == wk), None)
        if row:
            bal["escrow"] = max(bal["escrow"], round(row["rent_paid"] + row["rent_pending"], 2))
            bal["program_fee"] = max(bal["program_fee"], round(row["cm_paid"] + row["cm_pending"], 2))
        return bal

    @r.post("/{rid}/fix/moves")
    async def fix_moves(rid: str, body: MovesIn, user=Depends(get_user)):
        """Several 'Move money' rows for one week, all or nothing: every row is checked first (running balances), then each
        posts through the same bucket move as a single fix; if any post fails, the ones already posted are reversed."""
        require_super(user, "fix a week")
        if not body.moves:
            raise HTTPException(status_code=422, detail="Add at least one move")
        bal, errs = await _avail(rid, body.week), []
        for i, m in enumerate(body.moves, 1):
            amt, src, dst = round(m.amount or 0, 2), m.from_bucket, m.to_bucket
            e = ("Write a note of at least 5 letters" if len(re.findall(r"[A-Za-z]", m.note or "")) < 5 else
                 "Pick two different buckets" if src not in BUCKETS or dst not in BUCKETS or src == dst else
                 "Enter an amount above $0" if amt <= 0 else
                 f"{BUCKETS[src]} only has ${(max(bal[src], 0) or 0.0):,.2f}" if src != "loan" and amt > round(bal[src], 2) + 0.005 else
                 f"That's more than the Line of Credit owed (${max(-bal['loan'], 0):,.2f})" if dst == "loan" and amt > round(-bal["loan"], 2) + 0.005 else None)
            if e:
                errs.append({"row": i, "error": e})
                continue
            bal[src] -= amt
            bal[dst] += amt
        if errs:
            raise HTTPException(status_code=422, detail={"message": "Nothing was moved — fix the rows marked below", "rows": errs})
        done = []
        try:
            for m in body.moves:
                out = await fix(rid, FixIn(action="bucket", week=body.week, from_bucket=m.from_bucket, to_bucket=m.to_bucket, amount=m.amount, note=m.note), user)
                done.append(out["fix"])
        except Exception as e:
            for f in done:
                for tid in f.get("txn_ids") or []:
                    t = await db[C["transactions"]].find_one({"id": tid}, {"_id": 0})
                    if t and not t.get("voided"):
                        await _void(db, t, "Batch move failed — rolled back")
                await db[FIXES].update_one({"id": f["id"]}, {"$set": {"undone": True, "undone_reason": "Batch move failed — rolled back"}})
            detail = e.detail if isinstance(e, HTTPException) else "Couldn't post the moves"
            raise HTTPException(status_code=getattr(e, "status_code", 500), detail=f"Nothing was moved · {detail}") from None
        return {"ok": True, "fixes": done, "board": await weeks_for(db, rid, sync=True)}

    @r.post("/{rid}/fix")
    async def fix(rid: str, body: FixIn, user=Depends(get_user)):
        require_super(user, "fix a week")
        note = body.note.strip()
        if len(re.findall(r"[A-Za-z]", note)) < 5:
            raise HTTPException(status_code=422, detail="Write a note of at least 5 letters")
        x = next((y for y in await _residents(db) if y["id"] == rid), None)
        if not x:
            raise HTTPException(status_code=404, detail="Resident not found")
        stay = {w.isoformat() for w in x["weeks"]}
        fid, who, ts = str(uuid.uuid4()), actor(user), now()
        doc = {"id": fid, "resident_id": rid, "action": body.action, "note": note, "by": who, "at": ts}
        from .ledger_weeks import ledger_week  # noqa: PLC0415
        from .week_locks import LOCKS  # noqa: PLC0415
        if await db[LOCKS].find_one({"resident_id": rid, "active": True, "week": {"$in": [v for v in (body.week, body.source_week, body.target_week) if v]}}, {"_id": 1}):
            raise HTTPException(status_code=409, detail="This week was manually corrected and is locked — use Correct this week to change it, or unlock it first")
        if body.action in ("adjust", "move") and any(v and ledger_week(_fri(v, "week")) for v in (body.week, body.source_week, body.target_week)):
            raise HTTPException(status_code=422, detail="From Oct 1, 2026 the week board reads only the ledger, so a typed amount can't change it. "
                                                        "Use Move money (from Cash in Hand, Savings or Line of Credit) so balanced ledger rows post")

        if body.action == "adjust":
            w = _fri(body.week, "week")
            wk = w.isoformat()
            spec = ADJUST.get(body.field or "")
            if not spec:
                raise HTTPException(status_code=422, detail="Pick a number on the week card to change")
            if body.target is None or body.target < 0 and body.field != "cash_in_hand":
                raise HTTPException(status_code=422, detail="Type the correct amount")
            b0 = await weeks_for(db, rid)
            row = next((y for y in b0["weeks_detail"] if y["week_ending"] == wk), None)
            if not row:
                raise HTTPException(status_code=422, detail="That week isn't on this resident's board")
            delta = round(body.target - (row.get(body.field) or 0), 2)
            if abs(delta) < 0.005:
                raise HTTPException(status_code=422, detail="That's already the amount")
            if delta > 0 and body.field in ("rent_paid", "cm_paid"):
                from .selflog_undo import week_unpaid_invoice  # noqa: PLC0415
                num = await week_unpaid_invoice(db, rid, wk)
                if num:
                    raise HTTPException(status_code=422, detail=f"This week is on invoice #{num} and not paid yet — it stays Awaiting employer. Mark the invoice paid, move real money in, or defer the week instead")
            bucket, up, label = spec
            weeks = {y["week_ending"] for y in b0["weeks_detail"] if y["week_ending"] >= wk}
            before = _snap(b0, weeks)
            d = up if delta > 0 else ("debit" if up == "credit" else "credit")
            at = charged_at(w) if body.field == "loc_owed" else arrived_at(w)
            t = await post_row(db, user, resident_id=rid, type="correction", bucket=bucket, amount=abs(delta), direction=d,
                               description=f"Week card correction · {label} {money_s(row.get(body.field) or 0)} → {money_s(body.target)} · week ending {wk} · {note}",
                               reason=note, reference_id=fid, reference_type="dues_week_adjust", dues_week=wk, adj_field=body.field, created_at=at)
            doc.update(week=wk, field=body.field, target=round(body.target, 2), was=round(row.get(body.field) or 0, 2), delta=delta, txn_ids=[t["id"]])
        elif body.action == "bucket":
            w = _fri(body.week, "week")
            if w.isoformat() not in stay:
                raise HTTPException(status_code=422, detail="That week isn't in this resident's stay")
            src, dst, amt = body.from_bucket, body.to_bucket, round(body.amount or 0, 2)
            if src not in BUCKETS or dst not in BUCKETS or src == dst:
                raise HTTPException(status_code=422, detail="Pick two different buckets")
            if amt <= 0:
                raise HTTPException(status_code=422, detail="Enter an amount above $0")
            bal = await _avail(rid, w.isoformat())
            if src != "loan" and amt > round(bal[src], 2) + 0.005:
                raise HTTPException(status_code=422, detail=f"{BUCKETS[src]} only has ${(max(bal[src], 0) or 0.0):,.2f}")
            if dst == "loan" and amt > round(-bal["loan"], 2) + 0.005:
                raise HTTPException(status_code=422, detail=f"That's more than the Line of Credit owed (${max(-bal['loan'], 0):,.2f})")
            if src == "checking" and dst in ("escrow", "program_fee"):
                from .dues import _paid  # noqa: PLC0415
                wkv = (await _paid(db, rid)).get(rid, {}).get(w) or {}
                if any(not i.get("settled") for i in wkv.get("invoices") or []):
                    raise HTTPException(status_code=422, detail="Cash in Hand can't pay a week whose employer invoice isn't paid yet — pick another week (it also lowers the Line of Credit there)")
            at, wk = arrived_at(w), w.isoformat()
            move = {"id": fid, "resident_id": rid, "action": "bucket", "week": wk, "from_bucket": src, "to_bucket": dst, "amount": amt}
            loan = [{"resident_id": rid, "amount": amt, "direction": "debit" if b == src else "credit", "created_at": at} for b in (src, dst) if b == "loan"]
            b0 = await weeks_for(db, rid)
            b1 = await weeks_for(db, rid, sim={"fixes": [move], "loan_rows": loan})
            all0, all1 = _snap(b0, {r["week_ending"] for r in b0["weeks_detail"]})["weeks"], _snap(b1, {r["week_ending"] for r in b1["weeks_detail"]})["weeks"]
            changed = sorted(x for x in set(all0) | set(all1) if all0.get(x) != all1.get(x))
            if any(x < wk for x in changed):
                raise HTTPException(status_code=409, detail="This move would change an earlier week — not saved")
            money = {b: {"before": round(bal[b], 2), "after": round(bal[b] + (amt if b == dst else -amt), 2)} for b in (src, dst)}
            if body.preview:
                return {"preview": True, "changed_weeks": changed, "before": {x: all0.get(x) for x in changed}, "after": {x: all1.get(x) for x in changed},
                        "balances": money, "line_of_credit": {"before": b0["line_of_credit"], "after": b1["line_of_credit"]}}
            weeks, before = set(changed) | {wk}, _snap(b0, set(changed) | {wk})
            what = f"Fix this week · ${amt:,.2f} {BUCKETS[src]} → {BUCKETS[dst]} · week ending {wk} · {note}"
            txns = []
            for b, d in ((src, "debit"), (dst, "credit")):
                typ = ("loan_taken" if d == "debit" else "loan_repaid") if b == "loan" else "transfer"
                row = await post_row(db, user, resident_id=rid, type=typ, bucket=b, amount=amt, direction=d, description=what, reason=note,
                                     reference_id=fid, reference_type="dues_week_bucket", dues_week=wk, created_at=at)
                txns.append(row["id"])
            doc.update({k: v for k, v in move.items() if k not in ("id", "resident_id", "action")}, txn_ids=txns)
        elif body.action == "move":
            s, t = _fri(body.source_week, "week to move from"), _fri(body.target_week, "week to move to")
            if s == t:
                raise HTTPException(status_code=422, detail="Pick two different weeks")
            if t.isoformat() not in stay:
                raise HTTPException(status_code=422, detail="The target week isn't in this resident's stay")
            amt = {"rent": round(body.rent or 0, 2), "cm": round(body.cm or 0, 2)}
            if any(v < 0 for v in amt.values()) or not any(amt.values()):
                raise HTTPException(status_code=422, detail="Enter a rent and/or case management amount above $0")
            b0 = await weeks_for(db, rid)
            have = next((r for r in b0["weeks_detail"] if r["week_ending"] == s.isoformat()), None)
            for k, v in amt.items():
                got = (have or {}).get(f"{k}_paid", 0)
                if v > got + 0.004:
                    raise HTTPException(status_code=422, detail=f"Week ending {s.isoformat()} only has ${got:,.2f} {LABEL[k]} paid to move")
            weeks = {s.isoformat(), t.isoformat()}
            before = _snap(b0, weeks)
            txns, undeferred = [], []
            for k, v in amt.items():
                if v:
                    txns += await _memo(db, user, rid, k, v, "dues_week_move", f"Moved ${v:,.2f} {LABEL[k]} out of week ending {s.isoformat()} · {note}",
                                        f"Moved ${v:,.2f} {LABEL[k]} into week ending {t.isoformat()} · {note}", s.isoformat(), t.isoformat(), fid)
                    key = {"resident_id": rid, "week": t.isoformat(), "kind": k}
                    if await db[DEFER].find_one(key):  # the moved payment settles the deferred week: it is owed and now paid
                        await db[DEFER].delete_one(key)
                        undeferred.append(k)
            doc.update(source_week=s.isoformat(), target_week=t.isoformat(), rent=amt["rent"], cm=amt["cm"], undeferred=undeferred, txn_ids=txns)
        else:
            w = _fri(body.week, "week")
            if w.isoformat() not in stay:
                raise HTTPException(status_code=422, detail="That week isn't in this resident's stay")
            kinds = [k for k in body.kinds if k in ("rent", "cm")]
            if not kinds:
                raise HTTPException(status_code=422, detail="Pick rent and/or case management")
            weeks = {w.isoformat()}
            b0 = await weeks_for(db, rid)
            before = _snap(b0, weeks)
            txns = []
            for k in kinds:
                key = {"resident_id": rid, "week": w.isoformat(), "kind": k}
                cur = await db[DEFER].find_one(key, {"_id": 0})
                rate = RENT if k == "rent" else CM
                if body.action == "waive":
                    if not cur:
                        raise HTTPException(status_code=409, detail=f"{LABEL[k].capitalize()} for that week isn't deferred — defer it first")
                    if cur.get("status") == "waived":
                        raise HTTPException(status_code=409, detail=f"{LABEL[k].capitalize()} for that week is already cleared")
                    await db[DEFER].update_one(key, {"$set": {**key, "status": "waived", "waived_by": who, "waived_at": ts, "waived_note": note},
                                                     "$setOnInsert": {"by": who, "at": ts}}, upsert=True)
                    txns += await _memo(db, user, rid, k, rate, "dues_week_waive", f"Deferred {LABEL[k]} cleared as settled (waived) · {note}",
                                        f"Deferred {LABEL[k]} settled · week ending {w.isoformat()}", w.isoformat(), w.isoformat(), fid)
                else:
                    if not cur:
                        raise HTTPException(status_code=409, detail=f"{LABEL[k].capitalize()} for that week isn't deferred or cleared")
                    await db[DEFER].delete_one(key)
                    txns += await _memo(db, user, rid, k, rate, "dues_week_reopen", f"Re-opened {LABEL[k]} as owed · week ending {w.isoformat()} · {note}",
                                        f"Re-opened {LABEL[k]} · was {cur.get('status') or 'deferred'}", w.isoformat(), w.isoformat(), fid)
            doc.update(week=w.isoformat(), kinds=kinds, txn_ids=txns)
        await db[FIXES].insert_one({**doc, "before": before})
        board = await weeks_for(db, rid)
        after = _snap(board, weeks)
        all0, all1 = _snap(b0, {r["week_ending"] for r in b0["weeks_detail"]})["weeks"], _snap(board, {r["week_ending"] for r in board["weeks_detail"]})["weeks"]
        changed = sorted(w for w in set(all0) | set(all1) if all0.get(w) != all1.get(w))
        await db[FIXES].update_one({"id": fid}, {"$set": {"after": after, "changed_weeks": changed}})
        return {"ok": True, "fix": {**doc, "before": before, "after": after, "changed_weeks": changed}, "board": board, "changed_weeks": changed}

    return r
