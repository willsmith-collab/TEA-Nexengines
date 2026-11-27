"""fin_transactions — append-only resident ledger. Rows are never deleted; amounts are never edited."""
import asyncio
from datetime import datetime
from zoneinfo import ZoneInfo
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field

from .common import BUCKETS, C, DIRECTIONS, REASON_REQUIRED, RESIDENTS, TRACKING_BUCKETS, TYPES, actor, derive_balances, now, post_row, resident_or_404


class EmployedIn(BaseModel):
    employed: bool


class TimingIn(BaseModel):
    timing: Optional[str] = Field(None, pattern="^(this_week|next_week)$")


class ScheduleIn(BaseModel):
    schedule: str = Field(pattern="^(weekly|biweekly)$")
    on_week: Optional[str] = Field(None, pattern=r"^\d{4}-\d{2}-\d{2}$")  # a Saturday they DO see us (biweekly)


class SkipIn(BaseModel):
    week_start: str = Field(pattern=r"^\d{4}-\d{2}-\d{2}$")
    note: str = Field(min_length=3, max_length=200)


SKIPS = "fin_paycheck_skips"
_ET = ZoneInfo("America/New_York")


class EmployerIn(BaseModel):
    employer_id: Optional[str] = None


class TransactionIn(BaseModel):
    resident_id: str
    type: str
    bucket: str
    amount: float = Field(gt=0)
    direction: str
    description: str = ""
    reference_id: Optional[str] = None
    reference_type: Optional[str] = None
    reason: Optional[str] = None
    original_txn_id: Optional[str] = None
    void_of: Optional[str] = None


def _filters(resident_id=None, bucket=None, type_=None, date_from=None, date_to=None) -> dict:
    flt = {"archived": {"$ne": True}, **{k: v for k, v in {"resident_id": resident_id, "bucket": bucket, "type": type_}.items() if v}}
    if date_from or date_to:
        flt["created_at"] = {**({"$gte": date_from} if date_from else {}),
                             **({"$lte": f"{date_to}T23:59:59.999999+00:00"} if date_to else {})}
    return flt


async def _page(db, flt: dict, page: int, page_size: int) -> dict:
    coll = db[C["transactions"]]
    items = await coll.find(flt, {"_id": 0}).sort("created_at", -1).skip((page - 1) * page_size).to_list(page_size)
    return {"items": items, "total": await coll.count_documents(flt), "page": page, "page_size": page_size}


def build(db, get_user) -> APIRouter:
    r = APIRouter(prefix="/fin", tags=["finance-engine"])
    # Ledger tab quick filters (any combination): which entries each one shows
    GROUPS = {"rent_cm": {"bucket": {"$in": ["escrow", "program_fee"]}},
              "savings": {"$or": [{"bucket": "savings"}, {"type": {"$in": ["savings_deposit", "savings_withdrawal"]}}]},
              "ncn": {"$or": [{"bucket": "penalty"}, {"type": "penalty"}, {"description": {"$regex": r"\bncn\b|no[\s-]?call", "$options": "i"}}]},
              "corrections": {"type": {"$in": ["correction", "adjustment", "paycheck_correction"]}}}

    @r.get("/residents")
    async def residents_with_balances(status: str = Query("active", pattern="^(active|archived|inactive|all)$"),
                                      week_start: Optional[str] = None, user=Depends(get_user)):  # noqa: ARG001
        from datetime import date, timedelta  # noqa: PLC0415

        from resident_engine.archive import view_filter  # noqa: PLC0415

        from .pay_source import ET, _pc_day  # noqa: PLC0415
        from .pay_timing import expected_week, turned_in  # noqa: PLC0415
        from .pc_place import pc_week  # noqa: PLC0415
        from .selflog_undo import pay_week  # noqa: PLC0415
        flt = view_filter(status)
        rows = await db[RESIDENTS].find(flt, {"_id": 0, "id": 1, "first_name": 1, "last_name": 1, "status": 1, "fin_employed": 1, "fin_employer_id": 1, "fin_employer_name": 1, "fin_pay_schedule": 1, "fin_pay_on_week": 1, "fin_pay_timing": 1}) \
            .sort([("first_name", 1), ("last_name", 1)]).to_list(5000)
        from .box_truth import display_balances  # noqa: PLC0415
        bals = await asyncio.gather(*(display_balances(x["id"], db) for x in rows))
        counts = {s: await db[RESIDENTS].count_documents(view_filter(s)) for s in ("active", "archived", "all")}
        counts["inactive"] = counts["archived"]
        today = datetime.now(ET).date()
        current = today - timedelta(days=(today.weekday() - 5) % 7)  # Sat → Fri pay week
        sat = current
        if week_start:
            try:
                sat = date.fromisoformat(week_start)
            except ValueError:
                raise HTTPException(status_code=422, detail="week_start must be a date") from None
            if sat.weekday() != 5:
                raise HTTPException(status_code=422, detail="week_start must be a Saturday")
            if sat > current:
                raise HTTPException(status_code=422, detail="Can't go past the current week")
        ws, we = sat.isoformat(), (sat + timedelta(days=6)).isoformat()
        rids = [x["id"] for x in rows]
        this_week, met_week, rec_by = set(), set(), {}
        async for p in db[C["paychecks"]].find({"resident_id": {"$in": rids}, "status": {"$ne": "voided"}, "archived": {"$ne": True}, "source": {"$ne": "outside_income"}},
                                               {"_id": 0, "resident_id": 1, "pay_date": 1, "for_week": 1, "source_info": 1, "self_reported_at": 1, "created_at": 1,
                                                "cash_handed_at": 1, "cash_cleared": 1, "received_at": 1, "id": 1, "employer": 1, "pay_period_end": 1, "gross_amount": 1,
                                                "invoice_week": 1, "vendor_received_at": 1, "vendor_status": 1}):
            hit = ws <= (_pc_day(p) or "") <= we
            if hit:
                this_week.add(p["resident_id"])
            # reconciled = met with staff this week: cash handed out / reconciled this week, even for an earlier work week
            for ts in (p.get("cash_handed_at"), (p.get("cash_cleared") or {}).get("at"), p.get("received_at")):
                if ts and ws <= datetime.fromisoformat(ts).astimezone(_ET).date().isoformat() <= we:
                    met_week.add(p["resident_id"])
                    hit = True
            pw = pc_week(p)
            if hit and pw and pw.isoformat() == we:  # only the paycheck that pays THIS week shows its invoice (earlier weeks handled now stay on the ledger)
                si = p.get("source_info") or {}
                rec_by.setdefault(p["resident_id"], []).append({"paycheck_id": p["id"], "invoice": si.get("invoice_short_id") if si.get("kind") == "invoice" else None,
                                                                "employer": p.get("employer"), "period_end": p.get("pay_period_end"), "pay": si.get("line_pay") or p.get("gross_amount")})
        lo_end, nx = (sat - timedelta(days=8)).isoformat(), (sat + timedelta(days=13)).isoformat()  # nx: next week's Friday (residents paid the following week)
        invs = {i["id"]: {**i, "pay_date": pay_week(i).isoformat()} async for i in db[C["invoices"]].find(
            {"status": {"$ne": "voided"}, "archived": {"$ne": True}, "$or": [{"pay_week_override": {"$gte": ws, "$lte": nx}}, {"period_end": {"$gte": lo_end, "$lte": nx}}]},
            {"_id": 0, "id": 1, "invoice_number": 1, "vendor_id": 1, "status": 1, "period_end": 1, "invoice_date": 1, "pay_week_override": 1})
            if pay_week(i) and ws <= pay_week(i).isoformat() <= nx}  # the week the ledger pays this invoice in (not when the employer paid us)
        vendors = {v["id"]: v["name"] async for v in db[C["vendors"]].find({"id": {"$in": list({i["vendor_id"] for i in invs.values()})}}, {"_id": 0, "id": 1, "name": 1})}
        from .paychecks_owed import owed_rows  # noqa: PLC0415
        owed = {o["line_id"]: o for o in await owed_rows(db, rids, include_archived=True)}
        week_inv, next_inv = {}, {}
        nxt = {x["id"] for x in rows if x.get("fin_pay_timing") == "next_week"}
        async for ln in db[C["invoice_lines"]].find({"invoice_id": {"$in": list(invs)}, "resident_id": {"$in": rids}},
                                                    {"_id": 0, "id": 1, "invoice_id": 1, "resident_id": 1, "line_pay": 1, "line_total": 1}):
            i = invs[ln["invoice_id"]]
            o = owed.get(ln["id"])
            if i["pay_date"] > we and ln["resident_id"] not in nxt:
                continue
            (week_inv if i["pay_date"] <= we else next_inv).setdefault(ln["resident_id"], []).append({
                "line_id": ln["id"], "invoice_id": i["id"], "invoice_number": i["invoice_number"], "vendor_name": vendors.get(i["vendor_id"], ""),
                "pay_date": i["pay_date"], "status": i["status"], "logged": o is None, "split": o["split"] if o else None,
                "period_start": o["period_start"] if o else None, "period_end": o["period_end"] if o else None,
                "amount": round(ln["line_pay"] if ln.get("line_pay") is not None else (ln.get("line_total") or 0), 2)})
        for v in week_inv.values():
            v.sort(key=lambda x: x["pay_date"])
        from zoneinfo import ZoneInfo  # noqa: PLC0415
        lo = datetime.combine(sat, datetime.min.time(), ET).astimezone(ZoneInfo("UTC")).isoformat()
        hi = datetime.combine(sat + timedelta(days=7), datetime.min.time(), ET).astimezone(ZoneInfo("UTC")).isoformat()
        work = {}  # hours of work shifts the resident put on the schedule this Sat → Fri week
        async for e in db["sch_events"].find({"category": "work", "status": "active", "start_time": {"$gte": lo, "$lt": hi}},
                                             {"_id": 0, "assigned_resident_ids": 1, "start_time": 1, "end_time": 1}):
            h = (datetime.fromisoformat(e["end_time"]) - datetime.fromisoformat(e["start_time"])).total_seconds() / 3600
            for rid in e.get("assigned_resident_ids") or []:
                work[rid] = round(work.get(rid, 0) + h, 2)
        skips = {k["resident_id"]: {"note": k["note"], "by": k["by"], "at": k["at"]}
                 async for k in db[SKIPS].find({"week_start": ws, "resident_id": {"$in": rids}, "archived": {"$ne": True}}, {"_id": 0})}

        timing = {x["id"]: x.get("fin_pay_timing") for x in rows}
        lo_ts = datetime.combine(sat, datetime.min.time(), ET).astimezone(ZoneInfo("UTC")).isoformat()
        wrong = {}  # invoices turned in this week that pay the wrong week for the resident's pay timing
        made = {i["id"]: i async for i in db[C["invoices"]].find({"status": {"$ne": "voided"}, "archived": {"$ne": True}, "created_at": {"$gte": lo_ts, "$lt": hi}},
                                                               {"_id": 0, "id": 1, "invoice_number": 1, "created_at": 1, "period_end": 1, "invoice_date": 1, "pay_week_override": 1})}
        async for ln in db[C["invoice_lines"]].find({"invoice_id": {"$in": list(made)}, "resident_id": {"$in": [k for k, v in timing.items() if v]}}, {"_id": 0, "invoice_id": 1, "resident_id": 1}):
            i = made[ln["invoice_id"]]
            want, got = expected_week(timing[ln["resident_id"]], turned_in(i["created_at"])), pay_week(i)
            if want and got and want != got and not any(w["invoice_id"] == i["id"] for w in wrong.get(ln["resident_id"], [])):
                wrong.setdefault(ln["resident_id"], []).append({"invoice_id": i["id"], "invoice_number": i["invoice_number"], "pays": got.isoformat(), "should": want.isoformat()})

        def _due(x):  # biweekly residents only see us every other week, counted from a week they were seen
            if x.get("fin_pay_schedule") != "biweekly" or not x.get("fin_pay_on_week"):
                return True
            return ((sat - date.fromisoformat(x["fin_pay_on_week"])).days // 7) % 2 == 0
        return {"residents": [{**{k: v for k, v in x.items() if not k.startswith("fin_")}, "employed": bool(x.get("fin_employed")),
                               "pay_schedule": x.get("fin_pay_schedule") or "weekly", "pay_due_week": _due(x),
                               "pay_timing": x.get("fin_pay_timing"), "wrong_week": wrong.get(x["id"], []), "week_skip": skips.get(x["id"]),
                               "employer": {"id": x["fin_employer_id"], "name": x.get("fin_employer_name") or ""} if x.get("fin_employer_id") else None, "paycheck_this_week": x["id"] in this_week, "reconciled_week": x["id"] in this_week or x["id"] in met_week, "reconciled_by": rec_by.get(x["id"], []),
                               "week_invoices": week_inv.get(x["id"], []), "next_invoices": next_inv.get(x["id"], []), "work_hours": work.get(x["id"]), "balances": b} for x, b in zip(rows, bals)],
                "buckets": list(BUCKETS), "counts": counts, "week": {"start": ws, "end": we, "current": sat == current, "current_start": current.isoformat()}}

    @r.patch("/residents/{rid}/pay-schedule")
    async def set_pay_schedule(rid: str, body: ScheduleIn, user=Depends(get_user)):
        """Weekly (default) or every two weeks; biweekly counts from a week the resident does see us."""
        await resident_or_404(db, rid)
        on = body.on_week if body.schedule == "biweekly" else None
        if body.schedule == "biweekly":
            from datetime import date  # noqa: PLC0415
            try:
                if not on or date.fromisoformat(on).weekday() != 5:
                    raise ValueError
            except ValueError:
                raise HTTPException(status_code=422, detail="Pick a Saturday week they see you") from None
        await db[RESIDENTS].update_one({"id": rid}, {"$set": {"fin_pay_schedule": body.schedule, "fin_pay_on_week": on, "fin_pay_schedule_by": actor(user), "fin_pay_schedule_at": now()}})
        return {"id": rid, "pay_schedule": body.schedule, "on_week": on}

    @r.patch("/residents/{rid}/pay-timing")
    async def set_pay_timing(rid: str, body: TimingIn, user=Depends(get_user)):
        """Same week (the check pays this week) or next week (it pays next week's rent and cash). Blank = not tracked."""
        await resident_or_404(db, rid)
        await db[RESIDENTS].update_one({"id": rid}, {"$set": {"fin_pay_timing": body.timing, "fin_pay_timing_by": actor(user), "fin_pay_timing_at": now()}})
        return {"id": rid, "pay_timing": body.timing}

    @r.post("/residents/{rid}/skip-week")
    async def skip_week(rid: str, body: SkipIn, user=Depends(get_user)):
        """Staff note that a resident won't see us this pay week (with why)."""
        await resident_or_404(db, rid)
        from datetime import date  # noqa: PLC0415
        try:
            if date.fromisoformat(body.week_start).weekday() != 5:
                raise ValueError
        except ValueError:
            raise HTTPException(status_code=422, detail="week_start must be a Saturday") from None
        doc = {"resident_id": rid, "week_start": body.week_start, "note": body.note.strip(), "by": actor(user), "at": now(), "archived": False}
        await db[SKIPS].update_one({"resident_id": rid, "week_start": body.week_start}, {"$set": doc}, upsert=True)
        return {k: v for k, v in doc.items() if k != "_id"}

    @r.delete("/residents/{rid}/skip-week/{week_start}")
    async def unskip_week(rid: str, week_start: str, user=Depends(get_user)):
        await db[SKIPS].update_one({"resident_id": rid, "week_start": week_start}, {"$set": {"archived": True, "unskipped_by": actor(user), "unskipped_at": now()}})
        return {"ok": True}

    @r.patch("/residents/{rid}/employed")
    async def set_employed(rid: str, body: EmployedIn, user=Depends(get_user)):
        if user.get("role") in ("partner_user", "resident"):
            raise HTTPException(status_code=403, detail="Staff only")
        await resident_or_404(db, rid)
        res = await db[RESIDENTS].find_one({"id": rid}, {"_id": 0, "fin_employer_id": 1})
        if body.employed and not res.get("fin_employer_id"):
            raise HTTPException(status_code=422, detail="Pick who they work for first — every working resident needs an employer")
        await db[RESIDENTS].update_one({"id": rid}, {"$set": {"fin_employed": body.employed, "fin_employed_by": actor(user), "fin_employed_at": now()}})
        return {"id": rid, "employed": body.employed}

    @r.patch("/residents/{rid}/employer")
    async def set_employer(rid: str, body: EmployerIn, user=Depends(get_user)):
        """Who pays the resident: a vendor from the Landlord Portal list. Picking one marks them Employed."""
        if user.get("role") in ("partner_user", "resident"):
            raise HTTPException(status_code=403, detail="Staff only")
        await resident_or_404(db, rid)
        res = await db[RESIDENTS].find_one({"id": rid}, {"_id": 0, "fin_employed": 1})
        ts, who = now(), actor(user)
        if not body.employer_id:
            if res.get("fin_employed"):
                raise HTTPException(status_code=422, detail="Untick Employed first — a working resident needs an employer")
            await db[RESIDENTS].update_one({"id": rid}, {"$unset": {"fin_employer_id": "", "fin_employer_name": ""}, "$set": {"fin_employer_by": who, "fin_employer_at": ts}})
            return {"id": rid, "employer": None, "employed": False}
        v = await db[C["vendors"]].find_one({"id": body.employer_id, "archived": {"$ne": True}}, {"_id": 0, "id": 1, "name": 1})
        if not v:
            raise HTTPException(status_code=404, detail="That vendor isn't on the list")
        await db[RESIDENTS].update_one({"id": rid}, {"$set": {"fin_employer_id": v["id"], "fin_employer_name": v["name"], "fin_employer_by": who, "fin_employer_at": ts,
                                                              "fin_employed": True, "fin_employed_by": who, "fin_employed_at": ts}})
        return {"id": rid, "employer": v, "employed": True}

    @r.get("/residents/{rid}/ledger")
    async def resident_ledger(rid: str, bucket: Optional[str] = None, type: Optional[str] = None,  # noqa: A002
                              date_from: Optional[str] = None, date_to: Optional[str] = None,
                              page: int = Query(1, ge=1), page_size: int = Query(25, ge=1, le=200), view: str = "active",
                              scope: str = "all", source: str = Query("all", pattern="^(all|old|new)$"), groups: Optional[str] = None,
                              user=Depends(get_user)):  # noqa: ARG001
        """scope: all · ledger (no program-fee breakdown rows) · session (only money that moves: paychecks, savings, loan, penalties) · fees (only the breakdown)."""
        await resident_or_404(db, rid)
        flt = _filters(rid, bucket, type, date_from, date_to)
        if view != "active":
            flt.pop("archived")
            if view == "archived":
                flt["archived"] = True
        fee = {"bucket": "program_fee", "type": "fee"}
        if scope == "fees":
            flt.update(fee)
        elif scope in ("ledger", "session"):
            flt["$nor"] = [fee]
        if scope == "session":
            flt["excluded_from_balance"] = {"$ne": True}
            money = ["checking", "savings", "loan", "escrow", "program_fee", "penalty"]
            flt["bucket"] = bucket if bucket in money else {"$in": money}
        picked = [GROUPS[g] for g in (groups or "").split(",") if g in GROUPS]
        if picked:
            flt = {"$and": [flt, {"$or": picked}]}
        old = {"$or": [{"legacy_import": True}, {"reference_type": {"$regex": "^legacy:"}}]}
        counts = {"old": await db[C["transactions"]].count_documents({"$and": [flt, old]})}
        counts["new"] = await db[C["transactions"]].count_documents(flt) - counts["old"]
        if source == "old":
            flt = {"$and": [flt, old]}
        elif source == "new":
            flt = {"$and": [flt, {"$nor": old["$or"]}]}
        out = await _page(db, flt, page, page_size)
        for t in out["items"]:
            t["origin"] = "old" if t.get("legacy_import") or str(t.get("reference_type") or "").startswith("legacy:") else "new"
        return {**out, "source_counts": counts}

    @r.get("/residents/{rid}/legacy")
    async def resident_legacy(rid: str, user=Depends(get_user)):
        from platform_settings import OLD_PORTAL, get_flag  # noqa: PLC0415
        await resident_or_404(db, rid)
        hide = user.get("role") == "partner_user" or not await get_flag(db, OLD_PORTAL)
        return {"summary": await db.fin_legacy_summaries.find_one({"resident_id": rid}, {"_id": 0, **({"old_portal": 0, "portal_fetched_at": 0} if hide else {})}),
                "session_payouts": await db.fin_legacy_session_payouts.find({"resident_id": rid}, {"_id": 0})
                .sort("session_date", -1).to_list(1000)}

    @r.get("/residents/{rid}/balances")
    async def resident_balances(rid: str, user=Depends(get_user)):  # noqa: ARG001
        res = await resident_or_404(db, rid)
        from .box_truth import paycheck_boxes  # noqa: PLC0415
        boxes = await paycheck_boxes(db, rid)
        bal = {**await derive_balances(rid, db), **{k: boxes[k] for k in ("checking", "savings", "escrow", "program_fee", "loan")}}
        return {"resident": res, "balances": bal, "line_of_credit_total": boxes["line_of_credit"], "boxes_from": "paychecks", "box_detail": boxes["detail"],
                "total": round(sum(v for b, v in bal.items() if b not in TRACKING_BUCKETS), 2)}

    @r.get("/transactions")
    async def list_transactions(resident_id: Optional[str] = None, bucket: Optional[str] = None,
                                type: Optional[str] = None, date_from: Optional[str] = None,  # noqa: A002
                                date_to: Optional[str] = None, reference_type: Optional[str] = None,
                                reference_id: Optional[str] = None, page: int = Query(1, ge=1),
                                page_size: int = Query(50, ge=1, le=500), user=Depends(get_user)):  # noqa: ARG001
        flt = _filters(resident_id, bucket, type, date_from, date_to)
        flt.update({k: v for k, v in {"reference_type": reference_type, "reference_id": reference_id}.items() if v})
        return await _page(db, flt, page, page_size)

    async def _linked(rid: str, txn_id: Optional[str], label: str) -> Optional[dict]:
        if not txn_id:
            return None
        row = await db[C["transactions"]].find_one({"id": txn_id, "resident_id": rid}, {"_id": 0})
        if not row:
            raise HTTPException(status_code=422, detail=f"{label} not found for this resident")
        return row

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
        if body.type in REASON_REQUIRED and not (body.reason or "").strip():
            raise HTTPException(status_code=422, detail=f"A reason is required for {body.type} rows")
        if body.type == "correction" and not body.original_txn_id:
            raise HTTPException(status_code=422, detail="original_txn_id is required for corrections")
        if body.void_of and body.type not in REASON_REQUIRED:
            raise HTTPException(status_code=422, detail="Only correction or adjustment rows can void another row")
        await resident_or_404(db, body.resident_id)
        await _linked(body.resident_id, body.original_txn_id, "Original transaction")
        voided = await _linked(body.resident_id, body.void_of, "Voided transaction")
        if voided and voided.get("voided"):
            raise HTTPException(status_code=409, detail="That transaction is already voided")
        doc = await post_row(db, user, **body.model_dump())
        if voided:
            # The only mutation ever made to a ledger row: the voided label (amounts are never touched).
            await db[C["transactions"]].update_one({"id": voided["id"]}, {"$set": {"voided": True, "voided_by_txn": doc["id"]}})
        return doc

    return r
