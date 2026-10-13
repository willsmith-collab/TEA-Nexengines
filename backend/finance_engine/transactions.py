"""fin_transactions — append-only resident ledger. Rows are never updated or deleted."""
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field

from .common import BUCKETS, C, DIRECTIONS, ENGINE, TYPES, actor, empty_balances, fold_balances, new_id, now, signed

RESIDENTS = "re_residents"


class TransactionIn(BaseModel):
    resident_id: str
    type: str
    bucket: str
    amount: float = Field(gt=0)
    direction: str
    description: str = ""
    reference_id: Optional[str] = None
    reference_type: Optional[str] = None


def _filters(resident_id=None, bucket=None, type_=None, date_from=None, date_to=None) -> dict:
    flt = {k: v for k, v in {"resident_id": resident_id, "bucket": bucket, "type": type_}.items() if v}
    if date_from or date_to:
        flt["created_at"] = {**({"$gte": date_from} if date_from else {}),
                             **({"$lte": f"{date_to}T23:59:59.999999+00:00"} if date_to else {})}
    return flt


async def _page(db, flt: dict, page: int, page_size: int) -> dict:
    coll = db[C["transactions"]]
    items = await coll.find(flt, {"_id": 0}).sort("created_at", -1).skip((page - 1) * page_size).to_list(page_size)
    return {"items": items, "total": await coll.count_documents(flt), "page": page, "page_size": page_size}


async def _resident_or_404(db, rid: str) -> dict:
    res = await db[RESIDENTS].find_one({"id": rid}, {"_id": 0, "id": 1, "first_name": 1, "last_name": 1, "status": 1})
    if not res:
        raise HTTPException(status_code=404, detail="Resident not found")
    return res


def build(db, get_user) -> APIRouter:
    r = APIRouter(prefix="/fin", tags=["finance-engine"])

    @r.get("/residents")
    async def residents_with_balances(status: str = Query("active", pattern="^(active|archived|all)$"),
                                      user=Depends(get_user)):  # noqa: ARG001
        flt = {} if status == "all" else {"status": status}
        rows = await db[RESIDENTS].find(flt, {"_id": 0, "id": 1, "first_name": 1, "last_name": 1, "status": 1}) \
            .sort([("first_name", 1), ("last_name", 1)]).to_list(5000)
        bal = await fold_balances(db, [x["id"] for x in rows])
        counts = {s: await db[RESIDENTS].count_documents({} if s == "all" else {"status": s})
                  for s in ("active", "archived", "all")}
        return {"residents": [{**x, "balances": bal.get(x["id"], empty_balances())} for x in rows],
                "buckets": list(BUCKETS), "counts": counts}

    @r.get("/residents/{rid}/ledger")
    async def resident_ledger(rid: str, bucket: Optional[str] = None, type: Optional[str] = None,  # noqa: A002
                              date_from: Optional[str] = None, date_to: Optional[str] = None,
                              page: int = Query(1, ge=1), page_size: int = Query(25, ge=1, le=200),
                              user=Depends(get_user)):  # noqa: ARG001
        await _resident_or_404(db, rid)
        return await _page(db, _filters(rid, bucket, type, date_from, date_to), page, page_size)

    @r.get("/residents/{rid}/balances")
    async def resident_balances(rid: str, user=Depends(get_user)):  # noqa: ARG001
        res = await _resident_or_404(db, rid)
        bal = (await fold_balances(db, [rid])).get(rid, empty_balances())
        return {"resident": res, "balances": bal, "total": round(sum(bal.values()), 2)}

    @r.get("/transactions")
    async def list_transactions(resident_id: Optional[str] = None, bucket: Optional[str] = None,
                                type: Optional[str] = None, date_from: Optional[str] = None,  # noqa: A002
                                date_to: Optional[str] = None, page: int = Query(1, ge=1),
                                page_size: int = Query(50, ge=1, le=500), user=Depends(get_user)):  # noqa: ARG001
        return await _page(db, _filters(resident_id, bucket, type, date_from, date_to), page, page_size)

    @r.post("/transactions", status_code=201)
    async def post_transaction(body: TransactionIn, user=Depends(get_user)):
        if body.bucket not in BUCKETS:
            raise HTTPException(status_code=422, detail=f"bucket must be one of {list(BUCKETS)}")
        if body.type not in TYPES:
            raise HTTPException(status_code=422, detail=f"type must be one of {sorted(TYPES)}")
        if body.direction not in DIRECTIONS:
            raise HTTPException(status_code=422, detail="direction must be 'debit' or 'credit'")
        if body.type == "correction" and user.get("role") != "super_admin":
            raise HTTPException(status_code=403, detail="Only a super admin can post corrections")
        await _resident_or_404(db, body.resident_id)
        prior = (await fold_balances(db, [body.resident_id])).get(body.resident_id, empty_balances())[body.bucket]
        doc = {"id": new_id(), **body.model_dump(), "amount": round(body.amount, 2), "created_by": actor(user),
               "created_at": now(), "engine_recommendation": ENGINE}
        doc["balance_after"] = round(prior + signed(doc), 2)
        await db[C["transactions"]].insert_one(dict(doc))
        return doc

    return r
