"""Archived Funds: when a resident is archived, every money bucket they still hold is swept out of their balances into
an Archived Fund (one row per bucket) so it leaves resident totals. Unarchiving returns anything still held. A super
admin redirects held funds to program fees or administrative (overhead) cost; debts can be written off."""
from typing import List

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel

from .common import RESIDENTS, TRACKING_BUCKETS, actor, derive_balances, new_id, now, post_row

FUNDS = "fin_archived_funds"
TARGETS = {"program_fee": "Program fees", "overhead": "Administrative cost", "write_off": "Write off"}


async def sweep(db, user: dict, rid: str) -> dict:
    bal = await derive_balances(rid, db)
    out = {}
    for b, v in bal.items():
        if b in TRACKING_BUCKETS or not round(v, 2):
            continue
        fid = new_id()
        row = await post_row(db, user, resident_id=rid, type="archive_sweep", bucket=b, amount=abs(v), direction="debit" if v > 0 else "credit",
                             description="Moved to Archived Funds (resident archived)", reference_id=fid, reference_type="archived_fund")
        await db[FUNDS].insert_one({"id": fid, "resident_id": rid, "bucket": b, "amount": round(v, 2), "status": "held",
                                    "sweep_txn_id": row["id"], "created_at": now(), "created_by": actor(user)})
        out[b] = round(v, 2)
    return out


async def resweep(db, user: dict, rid: str) -> dict:
    """After an archived resident's record is removed, sweep what's left over and fold it into their held Archived Funds."""
    out = await sweep(db, user, rid)
    for b in out:
        rows = await db[FUNDS].find({"resident_id": rid, "bucket": b, "status": "held"}, {"_id": 0}).sort("created_at", 1).to_list(50)
        if len(rows) > 1:
            keep, rest = rows[0], rows[1:]
            total = round(sum(x["amount"] for x in rows), 2)
            await db[FUNDS].update_one({"id": keep["id"]}, {"$set": {"amount": total, "adjusted_at": now(), "adjusted_by": actor(user)},
                                                            "$push": {"adjustments": {"$each": [{"at": now(), "by": actor(user), "amount": x["amount"], "sweep_txn_id": x["sweep_txn_id"]} for x in rest]}}})
            await db[FUNDS].delete_many({"id": {"$in": [x["id"] for x in rest]}})
            await db.fin_transactions.update_many({"id": {"$in": [x["sweep_txn_id"] for x in rest]}}, {"$set": {"reference_id": keep["id"]}})
            if not total:
                await db[FUNDS].update_one({"id": keep["id"]}, {"$set": {"status": "returned", "returned_at": now(), "returned_by": actor(user)}})
    return out


async def restore(db, user: dict, rid: str) -> dict:
    out = {}
    async for f in db[FUNDS].find({"resident_id": rid, "status": "held"}, {"_id": 0}):
        await post_row(db, user, resident_id=rid, type="archive_return", bucket=f["bucket"], amount=abs(f["amount"]),
                       direction="credit" if f["amount"] > 0 else "debit", description="Returned from Archived Funds (resident unarchived)",
                       reference_id=f["id"], reference_type="archived_fund")
        await db[FUNDS].update_one({"id": f["id"]}, {"$set": {"status": "returned", "returned_at": now(), "returned_by": actor(user)}})
        out[f["bucket"]] = f["amount"]
    return out


async def migrate_archived(db) -> None:
    """One-time per resident: residents archived before Archived Funds existed get their balances swept too."""
    system = {"id": "system", "name": "System · archive migration", "email": None}
    async for x in db[RESIDENTS].find({"status": "archived", "funds_swept_at": None}, {"_id": 0, "id": 1}):
        await sweep(db, system, x["id"])
        await db[RESIDENTS].update_one({"id": x["id"]}, {"$set": {"funds_swept_at": now()}})


class RedirectIn(BaseModel):
    ids: List[str]
    to: str


def build(db, get_user) -> APIRouter:
    r = APIRouter(prefix="/fin/archived-funds", tags=["archived-funds"])

    @r.get("")
    async def list_funds(status: str = "held", user=Depends(get_user)):
        if user.get("role") != "super_admin":
            raise HTTPException(status_code=403, detail="Super admin only")
        flt = {} if status == "all" else {"status": status}
        rows = await db[FUNDS].find(flt, {"_id": 0}).sort("created_at", -1).to_list(5000)
        names = {x["id"]: f"{x['first_name']} {x['last_name']}" async for x in db[RESIDENTS].find(
            {"id": {"$in": list({x["resident_id"] for x in rows})}}, {"_id": 0, "id": 1, "first_name": 1, "last_name": 1})}
        held = await db[FUNDS].find({"status": "held"}, {"_id": 0, "amount": 1}).to_list(20000)
        return {"funds": [{**x, "resident_name": names.get(x["resident_id"])} for x in rows], "targets": TARGETS,
                "held_total": round(sum(x["amount"] for x in held if x["amount"] > 0), 2),
                "owed_total": round(-sum(x["amount"] for x in held if x["amount"] < 0), 2)}

    @r.post("/redirect")
    async def redirect(body: RedirectIn, user=Depends(get_user)):
        if user.get("role") != "super_admin":
            raise HTTPException(status_code=403, detail="Super admin only")
        if body.to not in TARGETS:
            raise HTTPException(status_code=422, detail="Choose program fees, administrative cost or write off")
        done, skipped = 0, 0
        for f in await db[FUNDS].find({"id": {"$in": body.ids}, "status": "held"}, {"_id": 0}).to_list(500):
            if body.to != "write_off":
                if f["amount"] <= 0:
                    skipped += 1
                    continue
                await post_row(db, user, resident_id=f["resident_id"], type="archive_redirect", bucket=body.to, amount=f["amount"], direction="credit",
                               description=f"Archived Funds → {TARGETS[body.to]} (from {f['bucket']})", reference_id=f["id"], reference_type="archived_fund")
            await db[FUNDS].update_one({"id": f["id"]}, {"$set": {"status": "redirected" if body.to != "write_off" else "written_off",
                                                                   "redirected_to": body.to, "redirected_at": now(), "redirected_by": actor(user)}})
            done += 1
        return {"done": done, "skipped": skipped}

    return r
