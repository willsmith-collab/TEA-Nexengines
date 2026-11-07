"""Super-admin 'Correct this week': the numbers typed for a week are saved exactly as entered and locked — applied last on
the week board, after invoices, paychecks, statements and the ledger, so nothing recalculates them. Each change posts a
correction to the resident's balances (no bank or petty cash movement). A week with a live employer invoice on it can't be
locked until that invoice is voided. Unlock voids those corrections and the week goes back to the automatic numbers."""
import re
import uuid
from datetime import date
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel

from .common import C, actor, now, post_row, require_super

LOCKS = "fin_dues_week_locks"
# field → (balance bucket, direction that raises it) — None: board-only figure, no balance behind it
FIELDS = {"rent_paid": ("escrow", "credit"), "cm_paid": ("program_fee", "credit"), "rent_due": None, "cm_due": None, "paycheck_logged": None,
          "cash_in_hand": ("checking", "credit"), "savings_week": ("savings", "credit"), "loc_owed": ("loan", "debit"), "loc_paid": ("loan", "credit")}
LABEL = {"rent_paid": "Rent settled", "cm_paid": "Case mgmt settled", "rent_due": "Rent owed", "cm_due": "PACT Fee owed", "paycheck_logged": "Paycheck logged",
         "cash_in_hand": "Cash in Hand", "savings_week": "Savings this week", "loc_owed": "LOC owed", "loc_paid": "LOC paid"}


class LockIn(BaseModel):
    week: str
    values: dict[str, float]
    note: str


class UnlockIn(BaseModel):
    note: str


async def locks_for(db, rid: Optional[str] = None) -> list:
    return await db[LOCKS].find({**({"resident_id": rid} if rid else {}), "active": True}, {"_id": 0}).to_list(5000)


async def apply_locks(db, out: dict, rid: Optional[str] = None) -> None:
    """Last step on every week board: a locked week shows exactly what the super admin typed."""
    from .dues import _blank  # noqa: PLC0415
    for lk in await locks_for(db, rid):
        v, x = out.setdefault(lk["resident_id"], {}).setdefault(date.fromisoformat(lk["week"]), _blank()), lk["values"]
        for k, f in (("rent", "rent_paid"), ("cm", "cm_paid")):
            if f in x:
                v.update({k: x[f], f"{k}_pending": 0.0, f"hold_{k}": 0.0, f"gap_{k}": 0.0, f"old_{k}": None})
        if "paycheck_logged" in x:
            v["gross"] = x["paycheck_logged"]
        v.update(source="manual", awaiting=False, lock={k: lk[k] for k in ("id", "values", "note", "by", "at")})


async def tied_invoice(db, rid: str, wk: str) -> Optional[str]:
    """Number of a live (not voided) employer invoice whose paycheck lands in this week, paid or not."""
    from .selflog_undo import lines_for, pay_week, pinned  # noqa: PLC0415
    for p in await pinned(db, rid):
        if p["week"] == wk:
            i = await db[C["invoices"]].find_one({"id": p["invoice_id"], "voided": {"$ne": True}, "status": {"$ne": "voided"}}, {"_id": 0, "invoice_number": 1})
            if i:
                return i["invoice_number"]
    w = date.fromisoformat(wk)
    return next((x["inv"]["invoice_number"] for x in await lines_for(db, rid) if pay_week(x["inv"]) == w), None)


def _note(s: str) -> str:
    s = (s or "").strip()
    if len(re.findall(r"[A-Za-z]", s)) < 5:
        raise HTTPException(status_code=422, detail="Write a note of at least 5 letters")
    return s


async def release(db, lk: dict, who: dict, note: str) -> None:
    """Unlock one hand-locked week: void its corrections so the week goes back to what its paychecks say."""
    from .dues import FIXES  # noqa: PLC0415
    from .week_loc import _void  # noqa: PLC0415
    for tid in lk.get("txn_ids") or []:
        t = await db[C["transactions"]].find_one({"id": tid}, {"_id": 0})
        if t and not t.get("voided"):
            await _void(db, t, f"Week unlocked · {note}")
    ts = now()
    await db[LOCKS].update_one({"id": lk["id"]}, {"$set": {"active": False, "unlocked_by": who, "unlocked_at": ts, "unlock_note": note}})
    await db[FIXES].insert_one({"id": str(uuid.uuid4()), "resident_id": lk["resident_id"], "action": "unlock", "week": lk["week"], "lock_id": lk["id"], "note": note, "by": who, "at": ts})
    await db.fin_audit_log.insert_one({"id": str(uuid.uuid4()), "action": "week_lock_released", "by": who, "at": ts, "resident_id": lk["resident_id"], "week": lk["week"], "lock_id": lk["id"], "note": note})


async def release_all(db) -> None:
    """One time: Paycheck Intake is the only source — every hand-locked week is unlocked."""
    key = "week_locks_release_v1"
    if await db.sys_migrations.find_one({"key": key}):
        return
    await db.sys_migrations.insert_one({"key": key, "started_at": now()})
    sysu, n = {"id": None, "name": "System · Paycheck Intake is the only source", "role": "super_admin"}, 0
    for lk in await locks_for(db):
        await release(db, lk, sysu, "All hand-fixed weeks released — paychecks from Paycheck Intake decide every week")
        n += 1
    await db.sys_migrations.update_one({"key": key}, {"$set": {"released": n, "done_at": now()}})


def build(db, get_user) -> APIRouter:
    r = APIRouter(prefix="/fin/flow/dues", tags=["finance-flow"])
    from .dues import FIXES, weeks_for  # noqa: PLC0415
    from .week_loc import _void, arrived_at, charged_at  # noqa: PLC0415

    async def _row(rid: str, wk: str) -> tuple:
        b = await weeks_for(db, rid)
        return b, next((y for y in b["weeks_detail"] if y["week_ending"] == wk), None)

    def _snap(b: dict, wk: str) -> dict:
        row = next((y for y in b["weeks_detail"] if y["week_ending"] == wk), {}) or {}
        return {"weeks": {wk: {k: row.get(k) for k in [*FIELDS, "rent_balance", "cm_balance", "loc_balance"]}}}

    @r.get("/{rid}/lock/{wk}/check")
    async def check(rid: str, wk: str, user=Depends(get_user)):
        require_super(user, "correct a week")
        return {"invoice": await tied_invoice(db, rid, wk)}

    @r.post("/{rid}/lock")
    async def lock(rid: str, body: LockIn, user=Depends(get_user)):
        raise HTTPException(status_code=410, detail="Fix this week was removed — log or fix the paycheck for that week in Paycheck Intake")
        require_super(user, "correct a week")
        note, wk = _note(body.note), body.week
        bad = [k for k in body.values if k not in FIELDS]
        if bad or not body.values:
            raise HTTPException(status_code=422, detail="Type at least one number on the week")
        if any(v < 0 for k, v in body.values.items() if k != "cash_in_hand"):
            raise HTTPException(status_code=422, detail="Amounts can't be below $0")
        num = await tied_invoice(db, rid, wk)
        if num:
            raise HTTPException(status_code=409, detail=f"This week has invoiced paycheck #{num} tied to it — void invoice #{num} first, then correct the week")
        b0, row = await _row(rid, wk)
        if not row:
            raise HTTPException(status_code=422, detail="That week isn't on this resident's board")
        fid, who, ts, w = str(uuid.uuid4()), actor(user), now(), date.fromisoformat(wk)
        vals = {k: round(v, 2) for k, v in body.values.items()}
        old = await db[LOCKS].find_one({"resident_id": rid, "week": wk, "active": True}, {"_id": 0})
        merged = {**((old or {}).get("values") or {}), **vals}
        txns = []

        async def post(k: str, v: float, cur: float) -> None:
            delta = round(v - (cur or 0), 2)
            if FIELDS[k] and abs(delta) >= 0.005:
                bucket, up = FIELDS[k]
                t = await post_row(db, user, resident_id=rid, type="correction", bucket=bucket, amount=abs(delta), direction=up if delta > 0 else ("debit" if up == "credit" else "credit"),
                                   description=f"Week correction (locked) · {LABEL[k]} ${cur or 0:,.2f} → ${v:,.2f} · week ending {wk} · {note}"[:300],
                                   reason=f"{note} · historical correction, no cash movement", reference_id=fid, reference_type="dues_week_adjust", dues_week=wk, adj_field=k,
                                   created_at=charged_at(w) if k == "loc_owed" else arrived_at(w), week_lock=True)
                txns.append(t["id"])

        for k, v in vals.items():
            if not k.startswith("loc_"):
                await post(k, v, row.get(k))
        base = {k: v for k, v in merged.items() if not k.startswith("loc_")}
        if old:
            await db[LOCKS].update_one({"id": old["id"]}, {"$set": {"values": base, "note": note, "by": who, "at": ts}})
            lid = old["id"]
        else:
            lid = fid
            await db[LOCKS].insert_one({"id": lid, "resident_id": rid, "week": wk, "values": base, "note": note, "by": who, "at": ts, "active": True, "txn_ids": [], "history": []})
        _, mid = await _row(rid, wk)  # Line of Credit after the new Rent / CM figures roll, so its correction matches what the roll will post
        for k, v in merged.items():
            if k.startswith("loc_"):
                await post(k, v, mid.get(k))
        await db[LOCKS].update_one({"id": lid}, {"$set": {"values": merged}, "$push": {"txn_ids": {"$each": txns}, "history": {"values": vals, "note": note, "by": who, "at": ts}}})
        b1 = await weeks_for(db, rid)
        await db[FIXES].insert_one({"id": fid, "resident_id": rid, "action": "lock", "week": wk, "values": vals, "was": {k: row.get(k) for k in vals}, "lock_id": lid, "txn_ids": txns,
                                    "note": note, "by": who, "at": ts, "before": _snap(b0, wk), "after": _snap(b1, wk)})
        return {"ok": True, "board": b1}

    @r.post("/{rid}/lock/{wk}/unlock")
    async def unlock(rid: str, wk: str, body: UnlockIn, user=Depends(get_user)):
        require_super(user, "unlock a week")
        note = _note(body.note)
        lk = await db[LOCKS].find_one({"resident_id": rid, "week": wk, "active": True}, {"_id": 0})
        if not lk:
            raise HTTPException(status_code=404, detail="This week isn't locked")
        b0, _ = await _row(rid, wk)
        await release(db, lk, actor(user), note)
        b1 = await weeks_for(db, rid)
        return {"ok": True, "board": b1}

    return r
