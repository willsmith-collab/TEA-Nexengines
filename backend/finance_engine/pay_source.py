"""Pay Source Board (inside Paycheck Review): which residents are paid through invoices TEA creates, which log their own paychecks,
and who is missing this week. Read-only on money — the only writes are the per-resident pin and a logged reminder text."""
from collections import Counter
from datetime import date, datetime, timedelta, timezone
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel

from resident_engine.access import has

from .common import C, RESIDENTS, actor, new_id, now, pay_friday
from .dues import ET

PINS = "fin_pay_source_pins"
CAP = "cap_fin_review"
MODES = ("auto", "invoiced", "self_logs")
OPEN = ("draft", "submitted", "approved")
PAUSED = ("on_leave", "suspended")
GONE = ("archived", "exited", "graduated")
WORKING_READINESS = ("vocational_prep", "launch_verified")
DAYS = ("Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday")
REMIND = "Hi {first}, it's TEA. We haven't received your paycheck for this week yet. Please log it in your PACT Life Pass app today. Thank you!"


class PinIn(BaseModel):
    mode: str


def can_view(user: dict) -> bool:
    if user.get("role") == "super_admin":
        return True
    if user.get("role") == "resident":
        return False
    cards = user.get("visible_cards")
    if user.get("role") == "partner_user":
        return CAP in (cards or [])
    return cards is None or CAP in cards


def can_pin(user: dict) -> bool:
    return user.get("role") != "partner_user" and has(user, "pay_source_pins")


def week_bounds(today: date) -> tuple:
    mon = today - timedelta(days=today.weekday())
    return mon, mon + timedelta(days=6)


def _working(res: dict) -> bool:
    v = res.get("vocation") or {}
    if any(p.get("status") == "working" and not p.get("end_date") for p in v.get("placements") or []):
        return True
    if any(j.get("status") == "active" and not j.get("end_date") for j in v.get("jobs") or []):
        return True
    return (v.get("readiness") or {}).get("status") in WORKING_READINESS


def _pc_day(p: dict) -> Optional[str]:
    if p.get("pay_date"):
        return p["pay_date"][:10]
    if p.get("for_week"):
        return p["for_week"][:10]
    work_end = (p.get("source_info") or {}).get("work_end")
    if work_end:
        return pay_friday(work_end, False)  # invoice-line paycheck: the invoice's own pay date
    ts = p.get("self_reported_at") or p.get("created_at")
    return datetime.fromisoformat(ts).astimezone(ET).date().isoformat() if ts else None


def _name(r: dict) -> str:
    return f"{r.get('preferred_name') or r.get('first_name', '')} {r.get('last_name', '')}".strip()


async def board(db, user: Optional[dict] = None, today: Optional[date] = None) -> dict:
    today = today or datetime.now(ET).date()
    mon, sun = week_bounds(today)
    ws, we, td = mon.isoformat(), sun.isoformat(), today.isoformat()
    rq = {"status": {"$nin": list(GONE)}}
    allowed = (user or {}).get("allowed_resident_ids") if (user or {}).get("role") == "partner_user" else None
    if allowed is not None:
        rq["id"] = {"$in": allowed}
    residents = await db[RESIDENTS].find(rq, {"_id": 0, "id": 1, "first_name": 1, "last_name": 1, "preferred_name": 1, "status": 1, "vocation": 1}).to_list(5000)
    rids = [r["id"] for r in residents]

    invs = await db[C["invoices"]].find({"resident_ids": {"$in": rids}, "status": {"$ne": "voided"}, "archived": {"$ne": True},
                                         "$or": [{"status": {"$in": list(OPEN)}}, {"pay_date": {"$gte": ws}}]},
                                        {"_id": 0, "id": 1, "resident_ids": 1, "vendor_id": 1, "invoice_number": 1, "pay_date": 1, "status": 1,
                                         "total_amount": 1, "period_start": 1, "period_end": 1, "legacy_import": 1}).to_list(5000)
    vendors = {v["id"]: v["name"] async for v in db[C["vendors"]].find({"id": {"$in": list({i["vendor_id"] for i in invs})}}, {"_id": 0, "id": 1, "name": 1})}
    share, has_pc = {}, set()
    async for ln in db[C["invoice_lines"]].find({"invoice_id": {"$in": [i["id"] for i in invs]}, "resident_id": {"$ne": None}},
                                                {"_id": 0, "invoice_id": 1, "resident_id": 1, "line_pay": 1, "line_total": 1, "paycheck_id": 1, "paycheck_dismissed": 1}):
        k = (ln["invoice_id"], ln["resident_id"])
        share[k] = round(share.get(k, 0) + (ln.get("line_pay") or ln.get("line_total") or 0), 2)
        if ln.get("paycheck_id") or ln.get("paycheck_dismissed"):
            has_pc.add(k)
    by_res = {}
    for i in invs:
        for rid in i["resident_ids"]:
            if (i.get("pay_date") or "") < ws and (i.get("legacy_import") or (i["id"], rid) in has_pc):
                continue  # an older open invoice only counts while its pay for this resident is still outstanding
            amt = share.get((i["id"], rid))
            if amt is None:
                amt = round((i.get("total_amount") or 0) / max(len(i["resident_ids"]), 1), 2)
            by_res.setdefault(rid, []).append({"id": i["id"], "invoice_number": i["invoice_number"], "vendor_name": vendors.get(i["vendor_id"], "—"),
                                               "amount": amt, "pay_date": i.get("pay_date"), "status": i["status"]})

    pcs = {}
    async for p in db[C["paychecks"]].find({"resident_id": {"$in": rids}, "status": {"$ne": "voided"}, "archived": {"$ne": True}},
                                           {"_id": 0, "id": 1, "resident_id": 1, "gross_amount": 1, "status": 1, "pay_date": 1, "for_week": 1,
                                            "self_reported_at": 1, "created_at": 1, "source_info": 1, "pay_period_end": 1}):
        p["day"] = _pc_day(p)
        pcs.setdefault(p["resident_id"], []).append(p)
    pins = {x["resident_id"]: x async for x in db[PINS].find({"resident_id": {"$in": rids}}, {"_id": 0})}

    rows, counts = [], Counter()
    for r in residents:
        rid, inv, mine = r["id"], by_res.get(r["id"], []), sorted(pcs.get(r["id"], []), key=lambda x: x["day"] or "", reverse=True)
        pin = pins.get(rid)
        group = pin["mode"] if pin else ("invoiced" if inv else "self_logs" if mine else "unassigned")
        week_pcs = [p for p in mine if p["day"] and ws <= p["day"] <= we]
        best = next((p for p in week_pcs if p["status"] == "verified"), None) or (week_pcs[0] if week_pcs else None)
        paused, working = r.get("status") in PAUSED, _working(r)
        flags, note, pay_day, pay_day_default = [], "", None, False
        if pin and pin["mode"] == "self_logs" and any(i["status"] in OPEN for i in inv):
            flags.append("has_open_invoice")
        if pin and pin["mode"] == "invoiced" and not inv:
            flags.append("no_invoice")

        if group == "invoiced" and inv:
            due = [i for i in inv if i.get("pay_date") and ws <= i["pay_date"] <= we]
            linked = [p for p in mine if (p.get("source_info") or {}).get("invoice_id") in {i["id"] for i in due}]
            if any(i["status"] == "paid" for i in due) or any(p["status"] == "verified" for p in linked) or (best and best["status"] == "verified"):
                status = "paid"
            elif linked or best:
                status, best = "to_verify", best or linked[0]
            elif any(i["pay_date"] <= td for i in due):
                status, note = "missing", "Invoice pay date passed with no payment or paycheck yet"
            else:
                nxt = min((i["pay_date"] for i in inv if i.get("pay_date") and i["pay_date"] >= td), default=None)
                late = [i for i in inv if (i.get("pay_date") or "9") < ws]
                status, note = "expected", f"Pay date {nxt}" if nxt else (f"{len(late)} older invoice{'s' if len(late) > 1 else ''} still waiting for a paycheck — see Owed from invoices" if late else "Waiting on the invoice pay date")
        elif group == "unassigned":
            status, note = "none", "No invoice and no paychecks yet — pin a pay source"
        else:
            if best:
                status = "paid" if best["status"] == "verified" else "to_verify"
            else:
                wd = [date.fromisoformat(p["day"]).weekday() for p in mine[:6] if p.get("day")]
                pd = Counter(wd).most_common(1)[0][0] if wd else 4
                pay_day, pay_day_default = DAYS[pd], not wd
                expected_on = mon + timedelta(days=pd)
                if today > expected_on:
                    status, note = "missing", f"No paycheck this week — usually paid {DAYS[pd]}"
                else:
                    status, note = "expected", f"Expected by {DAYS[pd]} {expected_on.isoformat()}"
                if pay_day_default:
                    note += " (Friday by default — no paycheck history yet)"
        if status in ("missing", "expected") and (paused or not working):
            status, note = "not_expected", "On a recorded pause" if paused else "Not currently working (Vocation)"
        counts[group] += 1
        counts["missing"] += status == "missing"
        last = mine[0] if mine else None
        rows.append({"resident_id": rid, "name": _name(r), "group": group, "pinned": bool(pin), "pin": pin, "flags": flags,
                     "invoices": inv, "invoice_total": round(sum(i["amount"] for i in inv), 2), "invoice_count": len(inv),
                     "last_paycheck": {k: last.get(k) for k in ("id", "day", "gross_amount", "status")} if last else None,
                     "week_paycheck": {k: best.get(k) for k in ("id", "day", "gross_amount", "status")} if best else None,
                     "status": status, "status_note": note, "pay_day": pay_day, "pay_day_default": pay_day_default,
                     "working": working, "paused": paused})
    rows.sort(key=lambda x: x["name"].lower())
    return {"week": {"start": ws, "end": we, "today": td}, "counts": {k: counts[k] for k in ("invoiced", "self_logs", "unassigned", "missing")}, "rows": rows}


async def metric(db) -> str:
    c = (await board(db))["counts"]
    return f"{c['invoiced']} INVOICED · {c['self_logs']} SELF-LOGS · {c['missing']} MISSING"


def build(db, get_user, send_sms=None) -> APIRouter:
    r = APIRouter(prefix="/fin/pay-source", tags=["finance-engine"])

    def _view(user: dict) -> dict:
        if not can_view(user):
            raise HTTPException(status_code=403, detail="You don't have access to Paycheck Review")
        return user

    async def _row(rid: str, user: dict) -> dict:
        row = next((x for x in (await board(db, user))["rows"] if x["resident_id"] == rid), None)
        if not row:
            raise HTTPException(status_code=404, detail="Resident not found")
        return row

    @r.get("")
    async def get_board(user=Depends(get_user)):
        _view(user)
        return {**await board(db, user), "can_pin": can_pin(user), "can_remind": user.get("role") != "partner_user"}

    @r.post("/pins/{rid}")
    async def set_pin(rid: str, body: PinIn, user=Depends(get_user)):
        _view(user)
        if not can_pin(user):
            raise HTTPException(status_code=403, detail="Only super admins and roles with pin permission can change pins")
        if body.mode not in MODES:
            raise HTTPException(status_code=422, detail=f"mode must be one of {list(MODES)}")
        res = await db[RESIDENTS].find_one({"id": rid}, {"_id": 0, "id": 1, "first_name": 1, "last_name": 1, "preferred_name": 1})
        if not res:
            raise HTTPException(status_code=404, detail="Resident not found")
        before = await db[PINS].find_one({"resident_id": rid}, {"_id": 0})
        who, ts = actor(user), now()
        if body.mode == "auto":
            await db[PINS].delete_one({"resident_id": rid})
        else:
            await db[PINS].update_one({"resident_id": rid}, {"$set": {"resident_id": rid, "mode": body.mode, "set_by": who, "set_at": ts}}, upsert=True)
        frm, to = (before or {}).get("mode", "auto"), body.mode
        await db.fin_audit_log.insert_one({"id": new_id(), "action": "pay_source_pin", "by": who, "at": ts, "resident_id": rid, "from": frm, "to": to})
        await db.sys_console_audit.insert_one({"id": new_id(), "at": ts, "actor": who, "target_kind": "pay_source_pin", "target_id": rid,
                                               "target_label": _name(res), "action": "pin" if to != "auto" else "unpin", "changes": {"pay_source": {"from": frm, "to": to}}})
        from .funding import evaluate  # noqa: PLC0415
        await evaluate(db, user, rid, f"pay source pin changed {frm} → {to}")
        return await _row(rid, user)

    @r.get("/pins/{rid}/history")
    async def pin_history(rid: str, user=Depends(get_user)):
        _view(user)
        rows = await db.fin_audit_log.find({"action": "pay_source_pin", "resident_id": rid}, {"_id": 0}).sort("at", -1).to_list(50)
        return {"history": rows}

    @r.post("/{rid}/remind")
    async def remind(rid: str, user=Depends(get_user)):
        _view(user)
        if user.get("role") == "partner_user":
            raise HTTPException(status_code=403, detail="Staff only")
        row = await _row(rid, user)
        if row["status"] != "missing":
            raise HTTPException(status_code=409, detail="Only residents missing a paycheck this week can be reminded")
        mon = week_bounds(datetime.now(ET).date())[0]
        since = datetime(mon.year, mon.month, mon.day, tzinfo=ET).astimezone(timezone.utc).isoformat()
        prev = await db.fin_audit_log.find_one({"action": "pay_source_remind", "resident_id": rid, "at": {"$gte": since}}, {"_id": 0, "at": 1, "by": 1})
        if prev:
            raise HTTPException(status_code=409, detail=f"Already reminded this week by {(prev.get('by') or {}).get('name') or 'staff'}")
        res = await db[RESIDENTS].find_one({"id": rid}, {"_id": 0, "first_name": 1, "preferred_name": 1, "mobile_phone_enc": 1})
        from resident_engine.common import decrypt  # noqa: PLC0415
        try:
            phone = decrypt(res["mobile_phone_enc"]) if res.get("mobile_phone_enc") else None
        except Exception:  # noqa: BLE001
            phone = None
        if not phone:
            raise HTTPException(status_code=422, detail="No mobile number on file for this resident")
        if not send_sms:
            raise HTTPException(status_code=503, detail="Texting is not set up")
        out = await send_sms(phone, row["name"], rid, REMIND.format(first=res.get("preferred_name") or res.get("first_name") or "there"), user.get("email"))
        status = (out or {}).get("status", "sent")
        who = actor(user)
        await db.nex_activity.insert_one({"id": new_id(), "form_id": "pay_source", "form_name": "Paycheck Review",
                                          "summary": f"Paycheck reminder texted to {row['name']} ({status})", "actor": who, "at": now()})
        await db.fin_audit_log.insert_one({"id": new_id(), "action": "pay_source_remind", "by": who, "at": now(), "resident_id": rid, "sms_status": status})
        return {"ok": True, "sms_status": status}

    return r


async def startup(db) -> None:
    await db[PINS].create_index("resident_id", unique=True)
