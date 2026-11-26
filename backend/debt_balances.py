"""Debt balances on the Bills board (owner, Nov 2026): one balance per creditor, carried across its monthly bills. Each paid
bill lowers the balance by principal only — interest since the last update (per diem $/day, or APR × balance / 365) comes off first."""
import re
from datetime import date
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from finance_engine.common import new_id, now

COL = "fin_debt_balances"


def key(name: str) -> str:
    return re.sub(r"\s+", " ", (name or "").strip().lower())


class BalanceIn(BaseModel):
    vendor_name: str
    balance: float = Field(ge=0)
    as_of: str  # statement date YYYY-MM-DD
    apr: Optional[float] = Field(None, ge=0, le=100)  # annual rate %
    per_diem: Optional[float] = Field(None, ge=0)  # $ interest per day — used instead of the rate when given


def _days(a: str, b: str) -> int:
    return max((date.fromisoformat(b[:10]) - date.fromisoformat(a[:10])).days, 0)


def interest(d: dict, upto: str) -> float:
    n = _days(d["as_of"], upto)
    daily = d["per_diem"] if d.get("per_diem") else (d["balance"] * (d.get("apr") or 0) / 100 / 365)
    return round(daily * n, 2)


async def on_bill_paid(db, bill: dict, paid_at: str, by: str):
    """Called once per paid bill: interest first, the rest is principal off the balance."""
    d = await db[COL].find_one({"key": key(bill.get("vendor_name")), "archived": {"$ne": True}}, {"_id": 0})
    if not d or any(h.get("bill_id") == bill["id"] for h in d.get("history") or []):
        return
    amt = float(bill["amount"])
    i = min(interest(d, paid_at), amt)
    principal = round(amt - i, 2)
    new = round(max(d["balance"] - principal, 0), 2)
    h = {"at": now(), "by": by, "kind": "payment", "bill_id": bill["id"], "date": paid_at, "amount": amt, "interest": i, "principal": principal, "before": d["balance"], "after": new}
    await db[COL].update_one({"key": d["key"]}, {"$set": {"balance": new, "as_of": max(paid_at[:10], d["as_of"]), "updated_at": now()}, "$push": {"history": h}})


async def rename_balance(db, old: str, new: str, by: str):
    """Bill renamed → its saved balance follows the new name, so one creditor is never counted twice."""
    ok, nk = key(old), key(new)
    if not ok or not nk or ok == nk:
        return
    d = await db[COL].find_one({"key": ok, "archived": {"$ne": True}}, {"_id": 0, "id": 1})
    if not d:
        return
    tgt = await db[COL].find_one({"key": nk}, {"_id": 0, "id": 1, "archived": 1})
    if tgt and not tgt.get("archived"):  # new name already has its own balance → keep that one, retire the old
        await db[COL].update_one({"id": d["id"]}, {"$set": {"archived": True, "archived_at": now(), "archive_reason": f"Bill renamed to {new.strip()}"}})
        return
    if tgt:
        await db[COL].update_one({"id": tgt["id"]}, {"$set": {"key": f"{nk}#old-{tgt['id']}"}})
    h = {"at": now(), "by": by, "kind": "rename", "from": old.strip(), "to": new.strip()}
    await db[COL].update_one({"id": d["id"]}, {"$set": {"key": nk, "vendor_name": new.strip(), "updated_at": now()}, "$push": {"history": h}})


def build(db, get_user) -> APIRouter:
    r = APIRouter(prefix="/fin/recurring/debt", tags=["finance-recurring"])

    @r.get("")
    async def balances(user=Depends(get_user)):  # noqa: ARG001
        rows = await db[COL].find({"archived": {"$ne": True}}, {"_id": 0}).sort("vendor_name", 1).to_list(500)
        today = date.today().isoformat()
        for d in rows:
            d["interest_to_date"] = interest(d, today)
            d["history"] = (d.get("history") or [])[-6:]
        return {"rows": rows, "total": round(sum(d["balance"] for d in rows), 2)}

    @r.put("")
    async def set_balance(body: BalanceIn, user=Depends(get_user)):
        k = key(body.vendor_name)
        if not k:
            raise HTTPException(status_code=422, detail="Pick the creditor")
        try:
            date.fromisoformat(body.as_of)
        except ValueError:
            raise HTTPException(status_code=422, detail="Enter the statement date")
        old = await db[COL].find_one({"key": k}, {"_id": 0, "balance": 1})
        h = {"at": now(), "by": user.get("email"), "kind": "set", "date": body.as_of, "before": (old or {}).get("balance"), "after": round(body.balance, 2),
             "apr": body.apr, "per_diem": body.per_diem}
        await db[COL].update_one({"key": k}, {"$set": {"vendor_name": body.vendor_name.strip(), "balance": round(body.balance, 2), "as_of": body.as_of, "apr": body.apr,
                                                        "per_diem": body.per_diem, "archived": False, "updated_at": now(), "updated_by": user.get("email")},
                                               "$setOnInsert": {"id": new_id(), "key": k, "created_at": now()}, "$push": {"history": h}}, upsert=True)
        return await db[COL].find_one({"key": k}, {"_id": 0})

    @r.delete("/{did}")
    async def remove(did: str, user=Depends(get_user)):  # noqa: ARG001
        res = await db[COL].update_one({"id": did}, {"$set": {"archived": True, "archived_at": now()}})  # soft-remove; setting it again brings it back
        if not res.matched_count:
            raise HTTPException(status_code=404, detail="Balance not found")
        return {"ok": True}

    return r
