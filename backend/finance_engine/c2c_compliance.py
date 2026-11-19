"""C2C compliance pills for the NCN board: one yes/no per program area for every resident, plus a direct text to a resident."""
import asyncio
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

from fastapi import HTTPException

from .common import C, RESIDENTS

ET = ZoneInfo("America/New_York")
NCN_AMOUNT = 10.0


async def compliance(db, rids: list) -> dict:
    """{rid: {area: bool}} for: work schedule, paycheck, rent & PACT current, weekly check-in, case manager session, documents, baseline."""
    from .dues import weeks_for  # noqa: PLC0415
    today = datetime.now(ET).date()
    since = (today - timedelta(days=6)).isoformat()
    checkin = set(await db["re_checkin_answers"].distinct("resident_id", {"resident_id": {"$in": rids}, "submitted_at": {"$gte": since}}))
    session = set(await db["re_checkins"].distinct("resident_id", {"resident_id": {"$in": rids}, "checkin_date": {"$gte": since}, "status": {"$in": ["submitted", "reviewed"]}}))
    waiting: dict = {}
    async for q in db["doc_requests"].find({"person_type": "resident", "person_id": {"$in": rids}, "status": "pending"}, {"_id": 0, "person_id": 1, "title": 1}):
        waiting.setdefault(q["person_id"], []).append(q["title"])
    unsigned = set(waiting)
    baseline = set(await db["c2c_baseline_records"].distinct("resident_id", {"resident_id": {"$in": rids}}))
    seen = {d["key"][9:]: d.get("last_seen") async for d in db["sys_presence"].find({"key": {"$in": [f"resident:{x}" for x in rids]}}, {"_id": 0, "key": 1, "last_seen": 1})}
    from .c2c_trend import paid_prev_friday, prev_friday  # noqa: PLC0415
    paid = await paid_prev_friday(db, rids, today)
    fri = prev_friday(today).isoformat()
    working = set(await db[RESIDENTS].distinct("id", {"id": {"$in": rids}, "fin_employed": True, "fin_employer_id": {"$nin": [None, ""]}}))
    dues = await asyncio.gather(*(weeks_for(db, rid) for rid in rids), return_exceptions=True)
    out = {}
    for rid, d in zip(rids, dues):
        w = next((x for x in d.get("weeks_detail") or [] if x.get("week_ending") == fri), None) if isinstance(d, dict) else None
        ok = rid not in working or (isinstance(d, dict) and week_paid(d, fri))
        # the ledger's own week, or a paycheck/invoice for that week's work (e.g. invoice for work ending last Friday, paid the next week)
        pc = rid not in working or rid in paid or bool(w and (w.get("paycheck") or w.get("invoices") or (w.get("paycheck_logged") or 0) > 0))
        owes = isinstance(d, dict) and (d.get("ledger_line_of_credit") or 0) > 0.005
        loc = rid not in working or not owes or (w or {}).get("loc_paid", 0) > 0.005  # paid something toward the LOC in last Friday's week
        out[rid] = {"paycheck": pc, "rent_pact": ok, "loc": loc, "checkin": rid in checkin, "session": rid in session, "documents": rid not in unsigned, "docs_waiting": waiting.get(rid, []), "baseline": rid in baseline,
                   "portal_seen": datetime.fromtimestamp(seen[rid], ET).isoformat() if seen.get(rid) else None}
    return out


def week_paid(d: dict, fri: str) -> bool:
    """Last Friday's rent and PACT fee were covered (paid, pending, deferred or waived). Never looks at the line of credit."""
    w = next((x for x in d.get("weeks_detail") or [] if x.get("week_ending") == fri), None)
    if not w or not w.get("due"):
        return True
    return all(w.get(f"{k}_deferred") or w.get(f"{k}_waived") or (w.get(f"{k}_paid") or 0) + (w.get(f"{k}_pending") or 0) >= (w.get(f"{k}_due") or 0) - 0.005 for k in ("rent", "cm"))


async def text_resident(db, rid: str, message: str, user: dict, cc: list | None = None, ncn: bool = False) -> dict:
    from resident_engine.common import decrypt  # noqa: PLC0415
    from sms_engine import SmsNotificationEngine  # noqa: PLC0415
    from sms_panel import PREFS, normalize_e164  # noqa: PLC0415
    res = await db[RESIDENTS].find_one({"id": rid}, {"_id": 0, "id": 1, "first_name": 1, "last_name": 1, "mobile_phone_enc": 1})
    if not res:
        raise HTTPException(status_code=404, detail="Resident not found")
    phone = decrypt(res["mobile_phone_enc"]) if res.get("mobile_phone_enc") else None
    if not phone:
        raise HTTPException(status_code=422, detail="No mobile number on file for this resident")
    pref = await db[PREFS].find_one({"phone": normalize_e164(phone) or phone}, {"_id": 0, "opted_out": 1, "sms_on": 1}) or {}
    if pref.get("opted_out") or pref.get("sms_on") is False:
        raise HTTPException(status_code=409, detail="This resident has texting turned off (replied STOP or switched off)")
    eng = SmsNotificationEngine(db)
    if not eng.enabled or not eng.has_credentials():
        raise HTTPException(status_code=503, detail="Texting isn't set up yet")
    note = message.strip()
    if ncn:
        message = f"NCN (Non Compliance Notice): {message.strip()} · ${NCN_AMOUNT:,.2f} restitution has been added to your line of credit."
    out = await eng.send(recipient_phone=phone, recipient_name=f"{res.get('first_name', '')} {res.get('last_name', '')}".strip(), message_body=message.strip(),
                         recipient_user_id=rid, recipient_kind="resident", category="staff_direct", actor_email=user.get("email"),
                         related_entity={"type": "ncn_board", "id": rid}, trigger="ncn_board_text")
    if ncn and (out or {}).get("status") not in ("sent", "queued"):
        raise HTTPException(status_code=422, detail=f"The text didn't go through ({str((out or {}).get('status') or 'unknown').replace('_', ' ')}) · no NCN was given and nothing was charged")
    rname = f"{res.get('first_name', '')} {res.get('last_name', '')}".strip()
    copied = []
    async for u in db.users.find({"id": {"$in": cc or []}, "role": {"$in": ["staff", "super_admin"]}, "status": {"$ne": "disabled"}},
                                 {"_id": 0, "id": 1, "name": 1, "email": 1, "mobile_phone_number": 1}):
        if not u.get("mobile_phone_number"):
            continue
        await eng.send(recipient_phone=u["mobile_phone_number"], recipient_name=u.get("name"), recipient_user_id=u["id"], recipient_kind="staff",
                       message_body=f"Copy · {user.get('name') or 'Staff'} texted {rname}: {message.strip()}", category="staff_direct",
                       actor_email=user.get("email"), related_entity={"type": "ncn_board", "id": rid}, trigger="ncn_board_text_cc")
        copied.append(u.get("name") or u["email"])
    pen = await _give_ncn(db, user, rid, note) if ncn else None
    return {"status": (out or {}).get("status", "sent"), "sent_at": date.today().isoformat(), "copied": copied, "ncn_penalty_id": pen}


async def _give_ncn(db, user: dict, rid: str, message: str, ref: str = "ncn_board_text") -> str:
    """$10 NCN restitution straight onto the resident's line of credit (same as an incident NCN)."""
    from .loans import straight_to_loc  # noqa: PLC0415
    from .penalties import PenaltyIn, issue  # noqa: PLC0415
    label = f"NCN · {'texted from NCN board' if ref == 'ncn_board_text' else 'compliance deadline'} · {message.strip()[:200]}"
    pen = await issue(db, user, PenaltyIn(resident_id=rid, penalty_type="restitution", amount=NCN_AMOUNT, reason=label, reference_type=ref))
    t = await db[C["transactions"]].find_one({"id": pen["ledger_txn_id"]}, {"_id": 0})
    if t:
        await straight_to_loc(db, user, {**t, "description": label}, "NCN restitution")
    return pen["id"]
