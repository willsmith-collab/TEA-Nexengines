"""Financial Admin pay: $15 for every resident whose PACT Fee is collected each Friday, pro-rated by how much of the $125
was paid ($80 of $125 = 64% = $9.60). Pending on an unpaid employer invoice counts (owner, Jun 2026). Paid from Bank or Petty Cash."""
import asyncio
import re
from datetime import date, timedelta
from typing import Literal, Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel

from .common import actor, new_id, now

RATE, PACT = 15.0, 125.0
PERM = "financial_admin"
COLL = "fin_fin_admin_payouts"
KIND = "fin_admin_pay"


def r2(v: float) -> float:
    return round(v + 0.0, 2)


def can_view(user: dict) -> bool:
    from .legacy_mirror import allowed  # noqa: PLC0415
    return allowed(user) or PERM in (user.get("staff_permissions") or [])


def last_friday(t: Optional[date] = None) -> date:
    t = t or date.today()
    return t - timedelta(days=(t.weekday() - 4) % 7)


async def board(db, n: int = 12) -> dict:
    """Last n Fridays: who paid PACT (full / part), who was due and didn't, what she earned and could have earned."""
    from .dues import _residents, in_stay, weeks_for  # noqa: PLC0415
    fris = [last_friday() - timedelta(weeks=i) for i in range(n)]
    res = [r for r in await _residents(db) if not re.match(r"^TEST", r.get("first_name") or "", re.I) and any(in_stay(r, f) for f in fris)]
    sem = asyncio.Semaphore(8)

    async def one(r):
        async with sem:
            b = await weeks_for(db, r["id"])
        return r, {w["week_ending"]: w for w in b["weeks_detail"]}

    rows = await asyncio.gather(*(one(r) for r in res))
    pays = {p["week"]: p async for p in db[COLL].find({"week": {"$in": [f.isoformat() for f in fris]}, "voided": {"$ne": True}}, {"_id": 0})}
    weeks = []
    for f in fris:
        wk, paid, unpaid = f.isoformat(), [], []
        for r, by in rows:
            w = by.get(wk)
            if not in_stay(r, f) or not w or not w.get("due"):
                continue
            got = r2(min((w.get("cm_paid") or 0) + (w.get("cm_pending") or 0), PACT))
            item = {"resident_id": r["id"], "name": r["name"], "pact": got, "pending": r2(min(w.get("cm_pending") or 0, got)), "earns": r2(RATE * got / PACT)}
            (paid if got > 0.004 else unpaid).append(item)
        paid.sort(key=lambda x: x["name"])
        unpaid.sort(key=lambda x: x["name"])
        due = len(paid) + len(unpaid)
        earned = r2(sum(x["earns"] for x in paid))
        weeks.append({"week": wk, "paid": paid, "unpaid": unpaid, "due": due, "full": sum(1 for x in paid if x["pact"] >= PACT - 0.004), "partial": sum(1 for x in paid if x["pact"] < PACT - 0.004),
                      "earned": earned, "potential": r2(RATE * due), "missed": r2(RATE * due - earned), "payout": pays.get(wk)})
    return {"rate": RATE, "pact": PACT, "weeks": weeks}


class PayIn(BaseModel):
    week: str
    account: Literal["bank", "petty"] = "bank"
    note: str = ""


class UnpayIn(BaseModel):
    week: str
    note: str


def build(db, get_user) -> APIRouter:
    r = APIRouter(prefix="/fin/fin-admin", tags=["finance-fin-admin"])

    @r.get("")
    async def get_board(n: int = Query(12, ge=1, le=26), user=Depends(get_user)):
        if not can_view(user):
            raise HTTPException(status_code=403, detail="Only the Financial Admin, a super admin or PMC can see this")
        from .legacy_mirror import allowed  # noqa: PLC0415
        return {**(await board(db, n)), "can_pay": allowed(user)}

    @r.post("/pay")
    async def pay(body: PayIn, user=Depends(get_user)):
        """Record that this Friday's Financial Admin pay went out of the Bank or Petty Cash."""
        from .legacy_mirror import allowed  # noqa: PLC0415
        from . import cash_ledger as cl  # noqa: PLC0415
        if not allowed(user):
            raise HTTPException(status_code=403, detail="Only a super admin or PMC can pay the Financial Admin")
        if await db[COLL].find_one({"week": body.week, "voided": {"$ne": True}}, {"_id": 1}):
            raise HTTPException(status_code=409, detail="This week is already paid")
        w = next((x for x in (await board(db))["weeks"] if x["week"] == body.week), None)
        if not w:
            raise HTTPException(status_code=422, detail="Pick one of the last 12 Fridays")
        if w["earned"] <= 0:
            raise HTTPException(status_code=422, detail="Nothing earned that week")
        pid, who = new_id(), actor(user)
        acct = cl.PETTY if body.account == "petty" else cl.OPERATING
        try:  # one live payout per Friday, even if two people press Pay at once
            await db[COLL].insert_one({"id": pid, "week": body.week, "claim": True, "voided": False, "at": now()})
        except Exception:  # noqa: BLE001
            raise HTTPException(status_code=409, detail="This week is already paid") from None
        row = await cl.post(db, acct, -w["earned"], KIND, pid, f"Financial Admin pay · week ending {body.week} · {len(w['paid'])} PACT Fees collected", user.get("email") or who.get("name"),
                            auto=False, extra={"week": body.week})
        if not row:
            await db[COLL].delete_one({"id": pid, "claim": True})
            raise HTTPException(status_code=500, detail="Couldn't post to that account — check the Bank / Petty Cash account exists")
        doc = {"id": pid, "week": body.week, "amount": w["earned"], "account": body.account, "residents": len(w["paid"]), "due": w["due"], "note": body.note.strip(),
               "paid_by": who, "paid_at": now(), "cash_entry_id": (row or {}).get("id")}
        await db[COLL].update_one({"id": pid}, {"$set": doc, "$unset": {"claim": ""}})
        return doc

    @r.post("/unpay")
    async def unpay(body: UnpayIn, user=Depends(get_user)):
        from .legacy_mirror import allowed  # noqa: PLC0415
        from . import cash_ledger as cl  # noqa: PLC0415
        if not allowed(user):
            raise HTTPException(status_code=403, detail="Only a super admin or PMC can undo a payment")
        if len(re.findall(r"[A-Za-z]", body.note)) < 5:
            raise HTTPException(status_code=422, detail="Write a note of at least 5 letters")
        p = await db[COLL].find_one({"week": body.week, "voided": {"$ne": True}}, {"_id": 0})
        if not p:
            raise HTTPException(status_code=404, detail="That week isn't paid")
        await cl.reverse(db, KIND, p["id"], user.get("email") or actor(user).get("name"), body.note)
        await db[COLL].update_one({"id": p["id"]}, {"$set": {"voided": True, "voided_by": actor(user), "voided_at": now(), "void_note": body.note}})
        return {"ok": True}

    return r


async def startup(db) -> None:
    await db[COLL].create_index("week", unique=True, partialFilterExpression={"voided": False})
    await seed_role(db)


async def seed_role(db) -> None:
    """The owner's new staff role; they set who holds it on the Roles board."""
    if await db.sys_migrations.find_one({"key": "seed_fin_admin_role_v1"}):
        return
    await db.sys_migrations.insert_one({"key": "seed_fin_admin_role_v1", "at": now()})
    if not await db.sys_roles.find_one({"title": {"$regex": "^financial admin$", "$options": "i"}, "audience": "staff"}):
        await db.sys_roles.insert_one({"id": new_id(), "title": "Financial Admin", "audience": "staff", "description": "Collects PACT Fees each Friday · paid $15 per resident who pays",
                                       "permissions": [PERM], "cards": ["cap_fin_20"], "special_cards": [], "created_by": {"id": None, "name": "System"},
                                       "created_at": now(), "updated_at": now()})
