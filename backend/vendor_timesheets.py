"""Vendor timesheets: a contract vendor submits a resident's week (hours per day, hourly wage, tips). Staff review it and
create a billable invoice from it. Nothing posts to the resident's paycheck from here. Tips are tracked apart and never split."""
from datetime import date, timedelta
from typing import List

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from finance_engine.cash_ledger import floor_split
from resident_engine.common import new_id
from vendor_portal import SAFE_RES, V, _now, docs_waiting, rname, vendor_dep

TS = "cv_timesheets"
OPEN = ("submitted", "under_review", "approved")


class DayIn(BaseModel):
    date: str
    hours: float = Field(ge=0, le=24)


class TimesheetIn(BaseModel):
    resident_id: str
    week_start: str
    days: List[DayIn]
    hourly_wage: float = Field(gt=0, le=500)
    tips: float = Field(default=0, ge=0, le=100000)
    notes: str = Field(default="", max_length=1000)


class ActIn(BaseModel):
    action: str
    note: str = ""


class InvoicedIn(BaseModel):
    invoice_id: str


def r2(x: float) -> float:
    return round(x + 1e-9, 2)


def view(t: dict) -> dict:
    s = floor_split(t["wages"])
    return {**t, "split": {**s, "tips": t["tips"], "cash_in_hand": r2(s["net"] + t["tips"])}}


def build(db, staff_dep) -> APIRouter:
    r = APIRouter(prefix="/cv", tags=["vendor-timesheets"])
    me_dep = vendor_dep(db)

    async def my_resident(v: dict, rid: str) -> dict:
        if not v.get("onboarded_at") or await docs_waiting(db, v["id"]):
            raise HTTPException(status_code=403, detail="Finish your business details and agreements first")
        ids = (await db[V].find_one({"id": v["id"]}, {"_id": 0, "resident_ids": 1}) or {}).get("resident_ids") or []
        res = await db.re_residents.find_one({"id": rid}, SAFE_RES) if rid in ids else None
        if not res:
            raise HTTPException(status_code=404, detail="Resident not found")
        return res

    @r.get("/portal/timesheets")
    async def mine(v=Depends(me_dep)):
        rows = await db[TS].find({"vendor_id": v["id"]}, {"_id": 0}).sort("created_at", -1).to_list(500)
        return {"timesheets": [{k: x.get(k) for k in ("id", "resident_id", "resident_name", "week_start", "week_end", "days", "total_hours", "hourly_wage",
                                                      "wages", "tips", "notes", "status", "review_note", "created_at")} for x in rows]}

    @r.post("/portal/timesheets", status_code=201)
    async def submit(body: TimesheetIn, v=Depends(me_dep)):
        res = await my_resident(v, body.resident_id)
        try:
            mon = date.fromisoformat(body.week_start[:10])
        except ValueError:
            raise HTTPException(status_code=422, detail="Pick the week worked") from None
        mon -= timedelta(days=mon.weekday())
        if mon > date.today():
            raise HTTPException(status_code=422, detail="That week hasn't started yet")
        week = {(mon + timedelta(days=k)).isoformat() for k in range(7)}
        days = {}
        for d in body.days:
            if d.date[:10] not in week:
                raise HTTPException(status_code=422, detail="Every day must fall inside the chosen week")
            if d.hours > 0:
                days[d.date[:10]] = r2(days.get(d.date[:10], 0) + d.hours)
        if not days:
            raise HTTPException(status_code=422, detail="Enter the hours for at least one day")
        if any(h > 24 for h in days.values()):
            raise HTTPException(status_code=422, detail="A day can't have more than 24 hours")
        if await db[TS].find_one({"vendor_id": v["id"], "resident_id": res["id"], "week_start": mon.isoformat(), "status": {"$ne": "returned"}}, {"_id": 1}):
            raise HTTPException(status_code=409, detail="You already submitted this week for this worker")
        hours = r2(sum(days.values()))
        doc = {"id": new_id(), "vendor_id": v["id"], "vendor_name": v.get("name"), "company": v.get("company"), "fin_vendor_id": v.get("fin_vendor_id"),
               "resident_id": res["id"], "resident_name": rname(res), "week_start": mon.isoformat(), "week_end": (mon + timedelta(days=6)).isoformat(),
               "days": [{"date": k, "hours": days[k]} for k in sorted(days)], "total_hours": hours, "hourly_wage": r2(body.hourly_wage),
               "wages": r2(hours * body.hourly_wage), "tips": r2(body.tips), "notes": body.notes.strip(), "status": "submitted", "created_at": _now()}
        await db[TS].insert_one(dict(doc))
        return doc

    @r.get("/admin/timesheets")
    async def queue(status: str = "open", user=Depends(staff_dep)):  # noqa: ARG001
        if status not in ("open", "all", "invoiced", "returned", *OPEN):
            raise HTTPException(status_code=422, detail="Unknown status")
        flt = {} if status == "all" else {"status": {"$in": list(OPEN)}} if status == "open" else {"status": status}
        return {"timesheets": [view(x) for x in await db[TS].find(flt, {"_id": 0}).sort("created_at", -1).to_list(500)]}

    async def move(tid: str, frm: tuple, to: str, extra: dict, user: dict) -> dict:
        res = await db[TS].update_one({"id": tid, "status": {"$in": list(frm)}}, {"$set": {"status": to, **extra, f"{to}_at": _now(),
                                                                                          f"{to}_by": {"id": user.get("id"), "name": user.get("name")}}})
        if not res.modified_count:
            if not await db[TS].find_one({"id": tid}, {"_id": 1}):
                raise HTTPException(status_code=404, detail="Timesheet not found")
            raise HTTPException(status_code=409, detail="This timesheet changed — reload and try again")
        return view(await db[TS].find_one({"id": tid}, {"_id": 0}))

    @r.post("/admin/timesheets/{tid}/review")
    async def act(tid: str, body: ActIn, user=Depends(staff_dep)):
        if body.action == "start":
            return await move(tid, ("submitted",), "under_review", {}, user)
        if body.action == "approve":
            return await move(tid, ("submitted", "under_review"), "approved", {}, user)
        if body.action == "return":
            if not body.note.strip():
                raise HTTPException(status_code=422, detail="Say why you're sending it back")
            return await move(tid, ("submitted", "under_review", "approved"), "returned", {"review_note": body.note.strip()}, user)
        raise HTTPException(status_code=422, detail="Start review, approve or send back")

    @r.post("/admin/timesheets/{tid}/invoiced")
    async def invoiced(tid: str, body: InvoicedIn, user=Depends(staff_dep)):
        inv = await db.fin_invoices.find_one({"id": body.invoice_id}, {"_id": 0, "id": 1, "invoice_number": 1, "vendor_id": 1, "resident_ids": 1, "status": 1, "voided": 1})
        t = await db[TS].find_one({"id": tid}, {"_id": 0})
        if not inv or not t:
            raise HTTPException(status_code=404, detail="Invoice not found" if t else "Timesheet not found")
        if inv.get("voided") or inv.get("status") == "voided":
            raise HTTPException(status_code=409, detail="That invoice is voided")
        if t["resident_id"] not in (inv.get("resident_ids") or []) or (t.get("fin_vendor_id") and inv["vendor_id"] != t["fin_vendor_id"]):
            raise HTTPException(status_code=422, detail="The invoice must be for this vendor and resident")
        if await db[TS].find_one({"invoice_id": inv["id"], "id": {"$ne": tid}}, {"_id": 1}):
            raise HTTPException(status_code=409, detail="That invoice is already linked to another timesheet")
        return await move(tid, ("approved",), "invoiced", {"invoice_id": inv["id"], "invoice_number": inv.get("invoice_number")}, user)

    return r


async def startup(db) -> None:
    await db[TS].create_index("id", unique=True)
    await db[TS].create_index([("vendor_id", 1), ("created_at", -1)])
    await db[TS].create_index([("resident_id", 1), ("week_start", 1)])
