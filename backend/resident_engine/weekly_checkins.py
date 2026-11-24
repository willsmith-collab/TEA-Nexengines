"""re_checkins — weekly check-ins: draft → submitted → reviewed (read-only). One per resident per program week."""
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo
from typing import List, Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from pymongo.errors import DuplicateKeyError

from .access import has, is_sa, require_cm, require_sa, resident_for, scoped_ids
from .common import C, actor, new_id, now

STATUSES = ("draft", "submitted", "reviewed")
EMPLOYMENT = ("employed_full_time", "employed_part_time", "seeking", "unemployed", "unable_to_work")
GAP_DAYS, PROGRAM_COST, PAYOUT, IN_KIND = 7, 30.0, 15.0, 15.0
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
    rent_paid: Optional[float] = Field(default=None, ge=0)
    case_management_paid: Optional[float] = Field(default=None, ge=0)
    answers: Optional[List[dict]] = None


class CheckinIn(CheckinBody):
    resident_id: str
    checkin_date: str


class ReviewIn(BaseModel):
    note: str = ""


class AreaNotesIn(BaseModel):
    notes: dict


AREAS = [  # (area, label, dashboard pill keys)
    ("questions", "Check-in questions", ()),
    ("pillars", "Pillars", ("pillar_verification", "pillar_assignment", "case_mgmt", "life_skills", "spiritual", "checkin_pillar")),
    ("review", "Weekly Review", ()), ("schedule", "Next-week schedule", ("schedule",)), ("paychecks", "Paychecks logged", ("money",)),
    ("rent", "Rent paid", ("rent",)), ("incidents", "Incidents", ("incidents",)), ("memos", "Memos", ("memos",)),
    ("room", "Room assigned", ("room",)), ("intake", "Intake", ("intake",))]
MIN_NOTE = 5
PILL_LABEL = {"pillar_verification": "Verification", "pillar_assignment": "Assignment", "case_mgmt": "Case Mgmt", "life_skills": "Life Skills",
              "spiritual": "Spiritual", "checkin_pillar": "Check-In"}


def week_number(intake_date: Optional[str], checkin_date: str) -> int:
    try:
        d = date.fromisoformat(checkin_date)
    except ValueError:
        raise HTTPException(status_code=422, detail="checkin_date must be YYYY-MM-DD") from None
    start = date.fromisoformat((intake_date or checkin_date)[:10])
    if d < start:
        raise HTTPException(status_code=422, detail="Check-in date is before the resident's intake date")
    return (d - start).days // 7 + 1


def _clean(body: CheckinBody, qs: list | None = None) -> dict:
    d = body.model_dump(exclude_unset=True)
    if d.get("employment_status") and d["employment_status"] not in EMPLOYMENT:
        raise HTTPException(status_code=422, detail=f"employment_status must be one of {list(EMPLOYMENT)}")
    if any(s not in SESSIONS for s in d.get("attended_sessions") or []):
        raise HTTPException(status_code=422, detail=f"attended_sessions must be from {list(SESSIONS)}")
    if any(not v["rule"].strip() for v in d.get("house_rule_violations") or []):
        raise HTTPException(status_code=422, detail="Each violation needs a rule")
    if d.get("answers"):
        from .checkin_board import normalize, score  # noqa: PLC0415
        d["answers"] = normalize(d["answers"], qs)
        d["answers_score"] = score(d["answers"])
    else:
        d.pop("answers", None)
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

    async def _review_ok(rid: str, day: str) -> Optional[dict]:
        d, et = date.fromisoformat(day), ZoneInfo("America/New_York")
        utc = lambda x: datetime.combine(x, datetime.min.time(), et).astimezone(ZoneInfo("UTC")).isoformat()  # noqa: E731  ET days, stored UTC
        since, until = utc(d - timedelta(days=GAP_DAYS - 1)), utc(d + timedelta(days=1))
        return await db["re_resident_reviews"].find_one({"resident_id": rid, "reviewed_at": {"$gte": since, "$lt": until}}, {"_id": 0, "reviewed_at": 1, "reviewed_by": 1},
                                                        sort=[("reviewed_at", -1)])

    async def _last_counted(rid: str, exclude: str = "", near: str = "") -> Optional[dict]:
        q = {"resident_id": rid, "counted": True, "id": {"$ne": exclude}}
        if near:
            d = date.fromisoformat(near)
            q["checkin_date"] = {"$gt": (d - timedelta(days=GAP_DAYS)).isoformat(), "$lt": (d + timedelta(days=GAP_DAYS)).isoformat()}
        return await col.find_one(q, {"_id": 0, "checkin_date": 1}, sort=[("checkin_date", -1)])

    @r.get("/prefill")
    async def prefill(resident_id: str, checkin_date: Optional[str] = None, user=Depends(get_user)):
        await resident_for(db, user, resident_id)
        day = checkin_date or date.today().isoformat()
        pc = await db.fin_paychecks.find_one({"resident_id": resident_id, "status": {"$ne": "voided"}, "archived": {"$ne": True}},
                                             {"_id": 0, "gross_amount": 1, "split": 1, "employer": 1, "pay_period_end": 1}, sort=[("pay_period_end", -1), ("created_at", -1)])
        last = await _last_counted(resident_id)
        counts_from = last and (date.fromisoformat(last["checkin_date"]) + timedelta(days=GAP_DAYS)).isoformat()
        sp = (pc or {}).get("split") or {}
        mine = await db["re_checkin_answers"].find_one({"resident_id": resident_id, "submitted_at": {"$gte": (date.fromisoformat(day) - timedelta(days=GAP_DAYS - 1)).isoformat()}},
                                                       {"_id": 0, "answers": 1, "source": 1, "submitted_at": 1}, sort=[("submitted_at", -1)])
        return {"income_this_week": pc and pc.get("gross_amount"), "savings_contribution": pc and sp.get("savings"),
                "rent_paid": pc and sp.get("rent"), "case_management_paid": pc and sp.get("case_management"), "answers": mine,
                "paycheck": pc, "review": await _review_ok(resident_id, day), "last_counted": last and last["checkin_date"], "counts_from": counts_from}

    async def _areas(rec: dict) -> List[dict]:
        from .resident_dashboard import compute_pills  # noqa: PLC0415
        res = await db[C["residents"]].find_one({"id": rec["resident_id"]}, {"_id": 0, "id": 1, "first_name": 1, "last_name": 1})
        pills = (await compute_pills(db, [res]))[0][res["id"]]
        rv = await _review_ok(rec["resident_id"], rec["checkin_date"])
        notes = rec.get("area_notes") or {}
        from .mistakes import active_overrides  # noqa: PLC0415
        cleared = (await active_overrides(db, [rec["resident_id"]])).get(rec["resident_id"], {})
        out = []
        for key, label, pk in AREAS:
            if key in ("questions", "review") and key in cleared:
                out.append({"key": key, "label": label, "ok": True, "text": f"Cleared as mistake · {cleared[key]}", "note": notes.get(key, "")})
                continue
            if key == "questions":
                n = len(rec.get("answers") or [])
                ok, text = n >= 10, f"{n}/10 answered"
            elif key == "review":
                ok, text = bool(rv), f"Saved {rv['reviewed_at'][:10]}" if rv else f"No review saved in the {GAP_DAYS} days before {rec['checkin_date']}"
            else:
                bad = [f"{PILL_LABEL[k]}: {pills[k][1]}" if key == "pillars" else pills[k][1] for k in pk if pills.get(k, (None,))[0]]
                ok, text = not bad, (" | " if key == "pillars" else " · ").join(bad) if bad else next((pills[k][1] for k in pk if pills.get(k, (None,))[0] is False), "Up to date")
            out.append({"key": key, "label": label, "ok": ok, "text": text, "note": notes.get(key, "")})
        return out

    @r.get("/areas-preview")
    async def areas_preview(resident_id: str, user=Depends(get_user)):
        await resident_for(db, user, resident_id)
        latest = await col.find_one({"resident_id": resident_id}, {"_id": 0, "id": 1, "checkin_date": 1, "status": 1, "counted": 1, "not_counted_reason": 1}, sort=[("checkin_date", -1)])
        draft = await col.find_one({"resident_id": resident_id, "status": "draft"}, {"_id": 0, "id": 1}, sort=[("checkin_date", -1)])
        rows = await _areas({"resident_id": resident_id, "checkin_date": datetime.now(ZoneInfo("America/New_York")).date().isoformat(), "answers": []})
        return {"areas": rows, "latest": latest, "draft_id": draft and draft["id"]}

    async def _area(cid: str, key: str, user) -> tuple:
        rec = await _load(cid, user)
        area = next((x for x in await _areas(rec) if x["key"] == key), None)
        if not area:
            raise HTTPException(status_code=404, detail="Unknown check-in area")
        return rec, area

    @r.post("/{cid}/areas/{key}/help")
    async def area_help(cid: str, key: str, user=Depends(get_user)):
        from .session_help import help_steps  # noqa: PLC0415
        rec, area = await _area(cid, key, user)
        return await help_steps(db, rec, area)

    @r.post("/{cid}/areas/{key}/diagnose")
    async def area_diagnose(cid: str, key: str, user=Depends(get_user)):
        from .session_help import diagnose  # noqa: PLC0415
        rec, area = await _area(cid, key, user)
        return await diagnose(db, rec, area, user)

    @r.get("/{cid}/areas")
    async def areas(cid: str, user=Depends(get_user)):
        rec = await _load(cid, user)
        if rec["status"] != "draft":
            return {"areas": rec.get("area_review") or [], "locked": True}
        rows = await _areas(rec)
        return {"areas": rows, "locked": False, "ready": all(a["ok"] or len(a["note"].strip()) >= MIN_NOTE for a in rows)}

    @r.patch("/{cid}/area-notes")
    async def area_notes(cid: str, body: AreaNotesIn, user=Depends(get_user)):
        rec = await _load(cid, user)
        if rec["status"] != "draft":
            raise HTTPException(status_code=409, detail="Area notes are locked once the check-in is submitted")
        keys = {k for k, *_ in AREAS}
        notes = {**(rec.get("area_notes") or {}), **{k: str(v).strip()[:1000] for k, v in body.notes.items() if k in keys and isinstance(v, str)}}
        await col.update_one({"id": cid}, {"$set": {"area_notes": notes}})
        return await areas(cid, user)

    @r.get("/{cid}")
    async def get_checkin(cid: str, user=Depends(get_user)):
        return (await _names([await _load(cid, user)]))[0]

    @r.post("", status_code=201)
    async def create(body: CheckinIn, user=Depends(get_user)):
        if not has(user, "start_checkin_session"):
            raise HTTPException(status_code=403, detail="You need the Start check-in sessions permission")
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
        if doc.get("answers"):
            from .checkin_board import save_staff_answers  # noqa: PLC0415
            await save_staff_answers(db, doc["resident_id"], doc["id"], doc["answers"], actor(user))
        return (await _names([doc]))[0]

    @r.patch("/{cid}")
    async def edit(cid: str, body: CheckinBody, user=Depends(get_user)):
        rec = await _load(cid, user)
        if rec["status"] == "reviewed" or (rec["status"] == "submitted" and not is_sa(user)):
            raise HTTPException(status_code=409, detail=f"Check-in is {rec['status']} and read-only")
        if body.answers and not rec.get("question_set") and (rec.get("question_job") or {}).get("status") == "running":
            raise HTTPException(status_code=409, detail="This week's questions are still being written · wait a few seconds")
        d = _clean(body, rec.get("question_set"))
        if "checkin_date" in d and rec["status"] != "draft" and d["checkin_date"] != rec["checkin_date"]:
            raise HTTPException(status_code=409, detail="The check-in date is locked once submitted (it decides whether the check-in is counted and paid)")
        if "checkin_date" in d:
            res = await db[C["residents"]].find_one({"id": rec["resident_id"]}, {"_id": 0, "intake_date": 1})
            d["week_number"] = week_number(res.get("intake_date"), d["checkin_date"])
        if not d:
            raise HTTPException(status_code=422, detail="Nothing to update")
        try:
            await col.update_one({"id": cid}, {"$set": d, "$push": {"history": _hist(user, rec["status"], rec["status"], "edited")}})
        except DuplicateKeyError:
            raise HTTPException(status_code=409, detail="That week already has a check-in for this resident") from None
        if d.get("answers"):
            from .checkin_board import save_staff_answers  # noqa: PLC0415
            await save_staff_answers(db, rec["resident_id"], cid, d["answers"], actor(user))
        return await get_checkin(cid, user)

    @r.get("/{cid}/questions")
    async def checkin_questions(cid: str, user=Depends(get_user)):
        """This check-in's 10 questions: AI-written from last week's review (or the intake baseline); poll while status is 'generating'."""
        from .checkin_ai import for_checkin  # noqa: PLC0415
        rec = await _load(cid, user)
        res = await db[C["residents"]].find_one({"id": rec["resident_id"]}, {"_id": 0, "first_name": 1, "last_name": 1, "preferred_name": 1}) or {}
        return await for_checkin(db, rec, res)

    @r.post("/{cid}/questions/ai")
    async def checkin_questions_ai(cid: str, user=Depends(get_user)):
        """Swap a draft's standard questions for AI-written ones (answers already tapped are cleared)."""
        from .checkin_ai import for_checkin  # noqa: PLC0415
        rec = await _load(cid, user)
        if rec["status"] != "draft":
            raise HTTPException(status_code=409, detail=f"Check-in is {rec['status']}")
        if rec.get("question_set"):
            raise HTTPException(status_code=409, detail="This check-in already has its own questions")
        if (rec.get("question_job") or {}).get("status") == "running":
            raise HTTPException(status_code=409, detail="AI questions are already being written · give it a few seconds")
        await col.update_one({"id": cid}, {"$set": {"answers": []}, "$unset": {"answers_score": "", "question_job": ""},
                                           "$push": {"history": _hist(user, "draft", "draft", "switched to AI-written questions")}})
        await db["re_checkin_answers"].delete_one({"checkin_id": cid})
        res = await db[C["residents"]].find_one({"id": rec["resident_id"]}, {"_id": 0, "first_name": 1, "last_name": 1, "preferred_name": 1}) or {}
        return await for_checkin(db, {**rec, "answers": [], "question_job": None}, res)

    @r.patch("/{cid}/submit")
    async def submit(cid: str, user=Depends(get_user)):
        rec = await _load(cid, user)
        if rec["status"] != "draft":
            raise HTTPException(status_code=409, detail=f"Check-in is {rec['status']}")
        if not rec.get("employment_status") or rec.get("mood_rating") is None:
            raise HTTPException(status_code=422, detail="Employment status and mood rating are required to submit")
        rows = await _areas(rec)
        missing = [a["label"] for a in rows if not a["ok"] and len(a["note"].strip()) < MIN_NOTE]
        if missing:
            raise HTTPException(status_code=422, detail=f"Review every area before submitting. Fix these or write why they're not complete: {', '.join(missing)}")
        last = await _last_counted(rec["resident_id"], cid, rec["checkin_date"])
        gap = last and abs((date.fromisoformat(rec["checkin_date"]) - date.fromisoformat(last["checkin_date"])).days)
        counted = not last
        extra = {"counted": counted, "program_cost": PROGRAM_COST if counted else 0, "payout_amount": PAYOUT if counted else 0, "in_kind_amount": IN_KIND if counted else 0,
                 "not_counted_reason": None if counted else f"Only {gap} day{'s' if gap != 1 else ''} from the counted check-in on {last['checkin_date']} — {GAP_DAYS} must pass"}
        moved = await col.update_one({"id": cid, "status": "draft"}, {"$set": {"status": "submitted", "submitted_at": now(), "area_review": rows, **extra},
                                                                      "$push": {"history": _hist(user, "draft", "submitted", "counted" if counted else extra["not_counted_reason"])}})
        if counted and moved.modified_count:
            from finance_engine.session_payouts import checkin_payout  # noqa: PLC0415
            extra["payout_id"] = await checkin_payout(db, rec, user, PAYOUT, PROGRAM_COST, IN_KIND)
            await col.update_one({"id": cid}, {"$set": {"payout_id": extra["payout_id"]}})
        return await get_checkin(cid, user)

    @r.patch("/{cid}/review")
    async def review(cid: str, body: ReviewIn, user=Depends(get_user)):
        if not has(user, "review_checkins"):
            raise HTTPException(status_code=403, detail="You need the Review check-ins permission")
        rec = await _load(cid, user)
        if rec["status"] != "submitted":
            raise HTTPException(status_code=409, detail=f"Check-in is {rec['status']}")
        await col.update_one({"id": cid, "status": "submitted"}, {"$set": {
            "status": "reviewed", "reviewed_by": actor(user), "reviewed_at": now(), "review_notes": body.note.strip() or None},
            "$push": {"history": _hist(user, "submitted", "reviewed", body.note.strip())}})
        return await get_checkin(cid, user)

    return r
