"""re_checkins — weekly check-ins: draft → submitted → reviewed (read-only). One per resident per program week."""
from datetime import date
from typing import List, Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from pymongo.errors import DuplicateKeyError

from .access import is_sa, require_cm, require_sa, resident_for, scoped_ids
from .common import C, actor, new_id, now

STATUSES = ("draft", "submitted", "reviewed")
EMPLOYMENT = ("employed_full_time", "employed_part_time", "seeking", "unemployed", "unable_to_work")
SESSIONS = ("case_management", "life_skills", "financial_literacy", "employment_readiness", "group", "faith", "recovery", "other")


class Violation(BaseModel):
    rule: str
    description: str = ""


class CheckinBody(BaseModel):
    checkin_date: Optional[str] = None
    employment_status: Optional[str] = None
    hours_worked: Optional[float] = Field(default=None, ge=0)
    income_this_week: Optional[float] = Field(default=None, ge=0)
    savings_contribution: Optional[float] = Field(default=None, ge=0)
    program_fee_paid: Optional[bool] = None
    attended_sessions: Optional[List[str]] = None
    house_rule_violations: Optional[List[Violation]] = None
    general_notes: Optional[str] = None
    mood_rating: Optional[int] = Field(default=None, ge=1, le=5)


class CheckinIn(CheckinBody):
    resident_id: str
    checkin_date: str


class ReviewIn(BaseModel):
    note: str = ""


def week_number(intake_date: Optional[str], checkin_date: str) -> int:
    try:
        d = date.fromisoformat(checkin_date)
    except ValueError:
        raise HTTPException(status_code=422, detail="checkin_date must be YYYY-MM-DD") from None
    start = date.fromisoformat((intake_date or checkin_date)[:10])
    if d < start:
        raise HTTPException(status_code=422, detail="Check-in date is before the resident's intake date")
    return (d - start).days // 7 + 1


def _clean(body: CheckinBody) -> dict:
    d = body.model_dump(exclude_unset=True)
    if d.get("employment_status") and d["employment_status"] not in EMPLOYMENT:
        raise HTTPException(status_code=422, detail=f"employment_status must be one of {list(EMPLOYMENT)}")
    if any(s not in SESSIONS for s in d.get("attended_sessions") or []):
        raise HTTPException(status_code=422, detail=f"attended_sessions must be from {list(SESSIONS)}")
    if any(not v["rule"].strip() for v in d.get("house_rule_violations") or []):
        raise HTTPException(status_code=422, detail="Each violation needs a rule")
    return d


def build(db, get_user) -> APIRouter:
    r = APIRouter(prefix="/re/checkins", tags=["resident-checkins"])
    col = db[C["checkins"]]

    async def _load(cid: str, user: dict) -> dict:
        require_cm(user)
        rec = await col.find_one({"id": cid}, {"_id": 0})
        if not rec:
            raise HTTPException(status_code=404, detail="Check-in not found")
        await resident_for(db, user, rec["resident_id"])
        return rec

    async def _names(rows: list) -> list:
        ids = list({x["resident_id"] for x in rows})
        names = {x["id"]: f"{x['first_name']} {x['last_name']}" async for x in db[C["residents"]].find(
            {"id": {"$in": ids}}, {"_id": 0, "id": 1, "first_name": 1, "last_name": 1})}
        return [{**x, "resident_name": names.get(x["resident_id"], "—")} for x in rows]

    def _hist(user, frm, to, note=""):
        return {"at": now(), "actor": actor(user), "from_status": frm, "to_status": to, "note": note}

    @r.get("")
    async def list_checkins(resident_id: Optional[str] = None, status: Optional[str] = None, user=Depends(get_user)):
        require_cm(user)
        flt = {k: v for k, v in {"resident_id": resident_id, "status": status}.items() if v}
        ids = await scoped_ids(db, user)
        if ids is not None:
            flt["resident_id"] = {"$in": [i for i in ids if not resident_id or i == resident_id]}
        rows = await col.find(flt, {"_id": 0}).sort([("checkin_date", -1)]).to_list(2000)
        return {"records": await _names(rows)}

    @r.get("/summary")
    async def summary(user=Depends(get_user)):
        require_cm(user)
        ids = await scoped_ids(db, user)
        return {"count": await col.count_documents({"status": "submitted",
                                                    **({} if ids is None else {"resident_id": {"$in": ids}})})}

    @r.get("/{cid}")
    async def get_checkin(cid: str, user=Depends(get_user)):
        return (await _names([await _load(cid, user)]))[0]

    @r.post("", status_code=201)
    async def create(body: CheckinIn, user=Depends(get_user)):
        res = await resident_for(db, user, body.resident_id)
        d = _clean(body)
        wk = week_number(res.get("intake_date"), body.checkin_date)
        doc = {"id": new_id(), "resident_id": body.resident_id, "checkin_date": body.checkin_date, "week_number": wk,
               "completed_by": actor(user), "employment_status": None, "hours_worked": None, "income_this_week": None,
               "savings_contribution": None, "program_fee_paid": False, "attended_sessions": [],
               "house_rule_violations": [], "general_notes": "", "mood_rating": None,
               **{k: v for k, v in d.items() if k not in ("resident_id", "checkin_date")},
               "status": "draft", "reviewed_by": None, "reviewed_at": None, "review_notes": None,
               "history": [_hist(user, None, "draft")], "created_at": now()}
        try:
            await col.insert_one(dict(doc))
        except DuplicateKeyError:
            raise HTTPException(status_code=409, detail=f"Week {wk} already has a check-in for this resident") from None
        return (await _names([doc]))[0]

    @r.patch("/{cid}")
    async def edit(cid: str, body: CheckinBody, user=Depends(get_user)):
        rec = await _load(cid, user)
        if rec["status"] == "reviewed" or (rec["status"] == "submitted" and not is_sa(user)):
            raise HTTPException(status_code=409, detail=f"Check-in is {rec['status']} and read-only")
        d = _clean(body)
        if "checkin_date" in d:
            res = await db[C["residents"]].find_one({"id": rec["resident_id"]}, {"_id": 0, "intake_date": 1})
            d["week_number"] = week_number(res.get("intake_date"), d["checkin_date"])
        if not d:
            raise HTTPException(status_code=422, detail="Nothing to update")
        try:
            await col.update_one({"id": cid}, {"$set": d, "$push": {"history": _hist(user, rec["status"], rec["status"], "edited")}})
        except DuplicateKeyError:
            raise HTTPException(status_code=409, detail="That week already has a check-in for this resident") from None
        return await get_checkin(cid, user)

    @r.patch("/{cid}/submit")
    async def submit(cid: str, user=Depends(get_user)):
        rec = await _load(cid, user)
        if rec["status"] != "draft":
            raise HTTPException(status_code=409, detail=f"Check-in is {rec['status']}")
        if not rec.get("employment_status") or rec.get("mood_rating") is None:
            raise HTTPException(status_code=422, detail="Employment status and mood rating are required to submit")
        await col.update_one({"id": cid, "status": "draft"}, {"$set": {"status": "submitted", "submitted_at": now()},
                                                              "$push": {"history": _hist(user, "draft", "submitted")}})
        return await get_checkin(cid, user)

    @r.patch("/{cid}/review")
    async def review(cid: str, body: ReviewIn, user=Depends(get_user)):
        require_sa(user, "review check-ins")
        rec = await _load(cid, user)
        if rec["status"] != "submitted":
            raise HTTPException(status_code=409, detail=f"Check-in is {rec['status']}")
        await col.update_one({"id": cid, "status": "submitted"}, {"$set": {
            "status": "reviewed", "reviewed_by": actor(user), "reviewed_at": now(), "review_notes": body.note.strip() or None},
            "$push": {"history": _hist(user, "submitted", "reviewed", body.note.strip())}})
        return await get_checkin(cid, user)

    return r
