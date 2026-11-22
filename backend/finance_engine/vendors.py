"""fin_vendors — landlords, labor providers and vendors that invoice the organisation."""
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field, field_validator

from .common import C, ENGINE, RESIDENTS, get_or_404, new_id, now

VENDOR_TYPES = ("landlord", "labor", "vendor")
PAYMENT_METHODS = ("check", "ach", "wire")


class VendorIn(BaseModel):
    name: str
    type: str
    contact_name: str = ""
    email: str = ""
    phone: str = ""
    address: str = ""
    payment_method: str = "check"
    bank_last4: str = ""
    notes: str = ""
    active: bool = True
    tax_id: str = ""
    bill_rate: Optional[float] = Field(default=None, gt=0, le=500)
    pay_rate: Optional[float] = Field(default=None, gt=0, le=500)

    @field_validator("bill_rate", "pay_rate", mode="before")
    @classmethod
    def _blank_rate(cls, v):
        return None if v in ("", None) else v


class VendorPatch(BaseModel):
    name: Optional[str] = None
    type: Optional[str] = None
    contact_name: Optional[str] = None
    email: Optional[str] = None
    phone: Optional[str] = None
    address: Optional[str] = None
    payment_method: Optional[str] = None
    bank_last4: Optional[str] = None
    notes: Optional[str] = None
    active: Optional[bool] = None
    tax_id: Optional[str] = None
    bill_rate: Optional[float] = Field(default=None, gt=0, le=500)
    pay_rate: Optional[float] = Field(default=None, gt=0, le=500)

    @field_validator("bill_rate", "pay_rate", mode="before")
    @classmethod
    def _blank_rate(cls, v):
        return None if v in ("", None) else v


def _validate(d: dict) -> None:
    if "name" in d and not (d["name"] or "").strip():
        raise HTTPException(status_code=422, detail="Vendor name is required")
    if "type" in d and d["type"] not in VENDOR_TYPES:
        raise HTTPException(status_code=422, detail=f"type must be one of {list(VENDOR_TYPES)}")
    if "payment_method" in d and d["payment_method"] not in PAYMENT_METHODS:
        raise HTTPException(status_code=422, detail=f"payment_method must be one of {list(PAYMENT_METHODS)}")
    last4 = d.get("bank_last4")
    if last4 and not (last4.isdigit() and len(last4) == 4):
        raise HTTPException(status_code=422, detail="bank_last4 must be exactly 4 digits")


def build(db, get_user) -> APIRouter:
    r = APIRouter(prefix="/fin/vendors", tags=["finance-engine"])
    from .vendor_merge import register as _merge_routes  # noqa: PLC0415
    _merge_routes(r, db, get_user)  # before /{vid} so /duplicates isn't read as a vendor id

    @r.post("", status_code=201)
    async def create_vendor(body: VendorIn, user=Depends(get_user)):  # noqa: ARG001
        d = body.model_dump()
        _validate(d)
        ts = now()
        doc = {"id": new_id(), **d, "name": d["name"].strip(), "engine_recommendation": ENGINE,
               "created_at": ts, "updated_at": ts}
        await db[C["vendors"]].insert_one(dict(doc))
        return doc

    @r.get("")
    async def list_vendors(type: Optional[str] = None, active: Optional[bool] = None,  # noqa: A002
                           limit: int = Query(1000, ge=1, le=5000), user=Depends(get_user)):  # noqa: ARG001
        if type and type not in VENDOR_TYPES:
            raise HTTPException(status_code=422, detail=f"type must be one of {list(VENDOR_TYPES)}")
        flt = {"archived": {"$ne": True}, **{k: v for k, v in {"type": type, "active": active}.items() if v is not None}}
        return {"vendors": await db[C["vendors"]].find(flt, {"_id": 0}).sort("name", 1).to_list(limit)}

    @r.get("/{vid}")
    async def get_vendor(vid: str, user=Depends(get_user)):  # noqa: ARG001
        return await get_or_404(db, "vendors", vid, "Vendor")

    @r.get("/{vid}/landlord-history")
    async def landlord_history(vid: str, user=Depends(get_user)):  # noqa: ARG001
        await get_or_404(db, "vendors", vid, "Vendor")
        escrow = await db["fin_landlord_escrow"].find({"vendor_id": vid}, {"_id": 0}).sort("occurred_at", 1).to_list(5000)
        missing = list({e["resident_id"] for e in escrow if e.get("resident_id") and not e.get("resident_name")})
        names = {x["id"]: f"{x.get('first_name', '')} {x.get('last_name', '')}".strip() async for x in db[RESIDENTS].find(
            {"id": {"$in": missing}}, {"_id": 0, "id": 1, "first_name": 1, "last_name": 1})}
        bal = 0.0
        for e in escrow:
            e["resident_name"] = e.get("resident_name") or names.get(e.get("resident_id"))
            bal = round(bal + (e["amount"] if e["kind"] == "credit" else -e["amount"]), 2)
            e["balance_after"] = bal
        reimb = await db["fin_landlord_reimbursables"].find({"vendor_id": vid}, {"_id": 0}).sort("occurred_at", 1).to_list(1000)
        return {"escrow": escrow[::-1], "escrow_balance": bal,
                "escrow_in": round(sum(e["amount"] for e in escrow if e["kind"] == "credit"), 2),
                "escrow_out": round(sum(e["amount"] for e in escrow if e["kind"] != "credit"), 2),
                "reimbursables": reimb[::-1], "reimbursable_total": round(sum(x["amount"] for x in reimb), 2)}

    @r.patch("/{vid}")
    async def update_vendor(vid: str, body: VendorPatch, user=Depends(get_user)):  # noqa: ARG001
        await get_or_404(db, "vendors", vid, "Vendor")
        d = {k: v for k, v in body.model_dump().items() if v is not None}
        _validate(d)
        if "name" in d:
            d["name"] = d["name"].strip()
        await db[C["vendors"]].update_one({"id": vid}, {"$set": {**d, "updated_at": now()}})
        return await get_or_404(db, "vendors", vid, "Vendor")

    return r
