"""Ministry Card — the PMC leadership credit card. A liability: charges raise what's owed, payments from TEA-First
Reliance …1403 lower it. Every charge is tied to a person on the platform; ticking 'Charge the resident' adds it to that
resident's Line of Credit (repaid through the weekly waterfall). Logged by PMC leadership (super admins + 'pmc' staff)."""
import re
import uuid
from datetime import datetime, timezone
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from . import cash_ledger as cl
from .common import C, actor, post_row

SET, TX = "fin_ministry_card", "fin_ministry_card_tx"
CATS = ["Gas", "Food", "Transportation", "Supplies", "Medical", "Housing", "Other"]
SEED = {"id": "ministry-card", "name": "Ministry Card", "last4": "4933", "limit": 2700.0, "opening_balance": 1801.38, "as_of": "2026-11-07",
        "statement": {"due": 0.0, "due_date": "2026-11-22", "available": 470.42}}


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _leader(user: dict) -> None:
    if user.get("role") != "super_admin" and "pmc" not in (user.get("staff_permissions") or []):
        raise HTTPException(status_code=403, detail="Only PMC leadership can use the Ministry Card")


def _note(s: str) -> str:
    s = (s or "").strip()
    if len(re.findall(r"[A-Za-z]", s)) < 5:
        raise HTTPException(status_code=422, detail="Write a note of at least 5 letters")
    return s


class ChargeIn(BaseModel):
    date: str = Field(pattern=r"^\d{4}-\d{2}-\d{2}$")
    amount: float = Field(gt=0, le=100000)
    merchant: str = Field(min_length=2, max_length=120)
    category: str
    person_type: str = Field(pattern="^(resident|staff|partner)$")
    person_id: str
    charge_resident: bool = False
    note: str = ""


class PaymentIn(BaseModel):
    date: str = Field(pattern=r"^\d{4}-\d{2}-\d{2}$")
    amount: float = Field(gt=0, le=100000)
    note: str = ""


class VoidIn(BaseModel):
    reason: str


class CardIn(BaseModel):
    last4: Optional[str] = Field(default=None, pattern=r"^\d{4}$")
    limit: Optional[float] = Field(default=None, ge=0, le=1000000)
    opening_balance: Optional[float] = Field(default=None, ge=-1000000, le=1000000)
    as_of: Optional[str] = Field(default=None, pattern=r"^\d{4}-\d{2}-\d{2}$")


def _not_future(d: str) -> None:
    from zoneinfo import ZoneInfo  # noqa: PLC0415
    if d > datetime.now(ZoneInfo("America/New_York")).date().isoformat():
        raise HTTPException(status_code=422, detail="That date is in the future")


async def people(db) -> list:
    out = [{"type": "resident", "id": r["id"], "name": f"{r.get('first_name', '')} {r.get('last_name', '')}".strip(), "group": "Residents" if r.get("status") != "archived" else "Archived residents"}
           async for r in db.re_residents.find({"is_test": {"$ne": True}}, {"_id": 0, "id": 1, "first_name": 1, "last_name": 1, "status": 1})]
    out += [{"type": "staff", "id": u["id"], "name": u.get("name") or u.get("email"), "group": "PMC leadership" if u.get("role") == "super_admin" or "pmc" in (u.get("staff_permissions") or []) else "Staff"}
            async for u in db.users.find({"role": {"$in": ["staff", "super_admin"]}, "email": {"$not": re.compile(r"^(qa|test)[._]", re.I)}}, {"_id": 0, "id": 1, "name": 1, "email": 1, "role": 1, "staff_permissions": 1})]
    out += [{"type": "partner", "id": p["id"], "name": p.get("name") or p.get("company"), "group": "Partners"}
            async for p in db.par_partners.find({"status": {"$ne": "archived"}}, {"_id": 0, "id": 1, "name": 1, "company": 1})]
    order = {"PMC leadership": 0, "Residents": 1, "Staff": 2, "Partners": 3, "Archived residents": 4}
    seen, uniq = set(), []
    for x in sorted([x for x in out if x["name"]], key=lambda x: (order[x["group"]], x["name"].lower())):
        if (x["group"], x["name"].lower()) not in seen:
            seen.add((x["group"], x["name"].lower()))
            uniq.append(x)
    return uniq


async def summary(db) -> dict:
    s = await db[SET].find_one({"id": "ministry-card"}, {"_id": 0}) or SEED
    rows = await db[TX].find({}, {"_id": 0}).sort([("date", -1), ("at", -1)]).to_list(2000)
    live = [x for x in rows if not x.get("voided")]
    owed = round(s["opening_balance"] + sum(x["amount"] for x in live if x["kind"] == "charge") - sum(x["amount"] for x in live if x["kind"] == "payment"), 2)
    return {**s, "owed": owed, "available": round(s["limit"] - owed, 2), "rows": rows, "categories": CATS,
            "to_residents": round(sum(x["amount"] for x in live if x["kind"] == "charge" and x.get("charge_resident")), 2)}


def build(db, get_user) -> APIRouter:
    r = APIRouter(prefix="/fin/ministry-card", tags=["ministry-card"])

    @r.get("")
    async def get_card(user=Depends(get_user)):
        _leader(user)
        if not await db[SET].find_one({"id": "ministry-card"}):
            await db[SET].update_one({"id": "ministry-card"}, {"$setOnInsert": SEED}, upsert=True)
        return {**await summary(db), "people": await people(db)}

    async def _fields(body: ChargeIn) -> dict:
        _not_future(body.date)
        if body.category not in CATS:
            raise HTTPException(status_code=422, detail="Pick a category")
        who = next((p for p in await people(db) if p["type"] == body.person_type and p["id"] == body.person_id), None)
        if not who:
            raise HTTPException(status_code=422, detail="Pick who this charge is for")
        if body.charge_resident and body.person_type != "resident":
            raise HTTPException(status_code=422, detail="Only a resident can be charged")
        return {"date": body.date, "amount": round(body.amount, 2), "merchant": body.merchant.strip(), "category": body.category,
                "person": who, "charge_resident": body.charge_resident, "note": body.note.strip()}

    async def _loc(user: dict, tid: str, f: dict) -> Optional[str]:
        if not f["charge_resident"]:
            return None
        t = await post_row(db, user, resident_id=f["person"]["id"], type="loan_taken", bucket="loan", amount=f["amount"], direction="debit",
                           description=f"Ministry Card · {f['category']} · {f['merchant']} · {f['date']}", reference_id=tid, reference_type="ministry_card",
                           reason=f["note"] or None)
        return t["id"]

    async def _unloc(x: dict, why: str) -> None:
        if x.get("loc_txn_id"):
            from .week_loc import _void  # noqa: PLC0415
            t = await db[C["transactions"]].find_one({"id": x["loc_txn_id"]}, {"_id": 0})
            if t and not t.get("voided"):
                await _void(db, t, why)

    @r.post("/charge")
    async def charge(body: ChargeIn, user=Depends(get_user)):
        _leader(user)
        f = await _fields(body)
        tid = str(uuid.uuid4())
        doc = {"id": tid, "kind": "charge", **f, "by": actor(user), "at": _now()}
        if lid := await _loc(user, tid, f):
            doc["loc_txn_id"] = lid
        await db[TX].insert_one(dict(doc))
        return await summary(db)

    @r.put("/{tid}")
    async def edit_charge(tid: str, body: ChargeIn, user=Depends(get_user)):
        _leader(user)
        x = await db[TX].find_one({"id": tid, "kind": "charge", "voided": {"$ne": True}}, {"_id": 0})
        if not x:
            raise HTTPException(status_code=404, detail="Charge not found")
        f = await _fields(body)
        await _unloc(x, "Ministry Card charge edited")
        await db[TX].update_one({"id": tid}, {"$set": {**f, "loc_txn_id": await _loc(user, tid, f), "edited_by": actor(user), "edited_at": _now()}})
        return await summary(db)

    @r.post("/payment")
    async def payment(body: PaymentIn, user=Depends(get_user)):
        _leader(user)
        _not_future(body.date)
        tid = str(uuid.uuid4())
        await cl.post(db, cl.OPERATING, -round(body.amount, 2), "ministry_card_payment", tid, f"Ministry Card …4933 payment · {body.note.strip()}".strip(" ·"),
                      actor(user).get("name") or "", on=f"{body.date}T17:00:00+00:00", auto=False)
        await db[TX].insert_one({"id": tid, "kind": "payment", "date": body.date, "amount": round(body.amount, 2), "note": body.note.strip(), "by": actor(user), "at": _now()})
        return await summary(db)

    @r.post("/{tid}/void")
    async def void(tid: str, body: VoidIn, user=Depends(get_user)):
        _leader(user)
        why = _note(body.reason)
        x = await db[TX].find_one({"id": tid, "voided": {"$ne": True}}, {"_id": 0})
        if not x:
            raise HTTPException(status_code=404, detail="Entry not found")
        await _unloc(x, f"Ministry Card charge voided · {why}")
        if x["kind"] == "payment":
            await cl.reverse(db, "ministry_card_payment", tid, actor(user).get("name") or "", why)
        await db[TX].update_one({"id": tid}, {"$set": {"voided": True, "void_reason": why, "voided_by": actor(user), "voided_at": _now()}})
        return await summary(db)

    @r.patch("")
    async def settings(body: CardIn, user=Depends(get_user)):
        _leader(user)
        upd = body.model_dump(exclude_none=True)
        await db[SET].update_one({"id": "ministry-card"}, {"$set": upd})
        return await summary(db)

    return r
