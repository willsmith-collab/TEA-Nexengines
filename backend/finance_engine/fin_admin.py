"""Financial Admin pay: $15 for every resident whose PACT Fee is collected each Friday, pro-rated by how much of the $125
was paid ($80 of $125 = 64% = $9.60). Only money actually received counts — PACT waiting on an unpaid employer invoice earns once it's paid (owner, Jun 2026)."""
import asyncio
import re
from datetime import date, timedelta
from typing import Literal, Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel

from .common import actor, new_id, now

RATE, PACT = 15.0, 125.0
PERM = "financial_admin"
COLL = "fin_fin_admin_payouts"
KIND = "fin_admin_pay"
PACT_MSG = "Hi {first_name}, your PACT Fee for the week ending {week} still has ${amount} unpaid. Please pay before Friday."


def r2(v: float) -> float:
    return round(v + 0.0, 2)


def can_view(user: dict) -> bool:
    from .legacy_mirror import allowed  # noqa: PLC0415
    return allowed(user) or PERM in (user.get("staff_permissions") or []) or bool(user.get("card_grant"))


def can_hand_out(user: dict) -> bool:
    return user.get("role") == "super_admin" or (user.get("card_access") or {}).get("cap_fin_20") == "edit"


def last_friday(t: Optional[date] = None) -> date:
    t = t or date.today()
    return t - timedelta(days=(t.weekday() - 4) % 7)


async def board(db, n: int = 12, start: Optional[date] = None) -> dict:
    """Last n Fridays: who paid PACT (full / part), who was due and didn't, what she earned and could have earned."""
    from .dues import _residents, in_stay, weeks_for  # noqa: PLC0415
    from .fin_admin_collect import FIRST, collected  # noqa: PLC0415
    fris = [f for f in ((start or coming_friday()) - timedelta(weeks=i) for i in range(n)) if f >= FIRST] or [FIRST]
    alls = [r for r in await _residents(db) if r.get("status") == "active" and not re.match(r"^TEST", r.get("first_name") or "", re.I)]
    money_in = await collected(db)
    paid_in = {k[0] for k, v in money_in["got"].items() if k[1] in fris and v > 0.004}
    res = [r for r in alls if r["id"] in paid_in or any(in_stay(r, f) for f in fris)]
    sem = asyncio.Semaphore(8)

    async def one(r):
        async with sem:
            b = await weeks_for(db, r["id"])
        return r, {w["week_ending"]: w for w in b["weeks_detail"]}

    rows = await asyncio.gather(*(one(r) for r in res))
    pays = {p["week"]: p async for p in db[COLL].find({"week": {"$in": [f.isoformat() for f in fris]}, "voided": {"$ne": True}}, {"_id": 0})}
    weeks = []
    for f in fris:
        wk, paid, unpaid, waiting = f.isoformat(), [], [], []
        for r, by in rows:
            w = by.get(wk) or {}
            got = r2(money_in["got"].get((r["id"], f)) or 0)  # PACT received Sat → Fri midnight; a 2-week check brings both weeks
            if got <= 0.004 and (not in_stay(r, f) or not w.get("due")):
                continue
            pend = r2(max(min(w.get("cm_pending") or 0, PACT - got), 0))
            if got <= 0.004 and pend <= 0.004 and ((w.get("cm_paid") or 0) > 0.004 or (r["id"], f) in money_in["covered"]):
                continue  # this week's PACT is settled — the money counted in the week it came in
            item = {"resident_id": r["id"], "name": r["name"], "pact": got, "pending": pend, "earns": r2(RATE * got / PACT), "would_earn": r2(RATE * pend / PACT)}
            (paid if got > 0.004 else waiting if pend > 0.004 else unpaid).append(item)
        for lst in (paid, unpaid, waiting):
            lst.sort(key=lambda x: x["name"])
        due = len(paid) + len(unpaid) + len(waiting)
        earned = r2(sum(x["earns"] for x in paid))
        weeks.append({"week": wk, "paid": paid, "unpaid": unpaid, "waiting": waiting, "waiting_amount": r2(sum(x["would_earn"] for x in paid + waiting)), "due": due, "full": sum(1 for x in paid if x["pact"] >= PACT - 0.004), "partial": sum(1 for x in paid if x["pact"] < PACT - 0.004),
                      "earned": earned, "potential": r2(RATE * due), "missed": r2(RATE * due - earned - sum(x["would_earn"] for x in paid + waiting)), "payout": pays.get(wk)})
    names = {r["id"]: r["name"] for r in alls}
    owed = {k: r2(v) for k, v in money_in["waiting"].items() if v > 0.004 and k in names}
    total = {"amount": r2(RATE * sum(owed.values()) / PACT), "pact": r2(sum(owed.values())), "residents": len(owed),
             "people": sorted(({"resident_id": k, "name": names.get(k, "Resident"), "pending": v, "would_earn": r2(RATE * v / PACT)} for k, v in owed.items()), key=lambda x: x["name"])}
    return {"rate": RATE, "pact": PACT, "weeks": weeks, "total_waiting": total}


def statement_pdf(month: str, weeks: list, holders: list) -> bytes:
    """Printable monthly statement: each Friday's PACT collected, her pay, and what was paid out."""
    import io  # noqa: PLC0415
    from reportlab.lib import colors  # noqa: PLC0415
    from reportlab.lib.pagesizes import letter  # noqa: PLC0415
    from reportlab.lib.styles import getSampleStyleSheet  # noqa: PLC0415
    from reportlab.lib.units import inch  # noqa: PLC0415
    from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle  # noqa: PLC0415
    st = getSampleStyleSheet()
    buf = io.BytesIO()
    doc = SimpleDocTemplate(buf, pagesize=letter, leftMargin=0.7 * inch, rightMargin=0.7 * inch, topMargin=0.7 * inch, bottomMargin=0.7 * inch,
                            title=f"Financial Admin pay statement {month}")
    m = date.fromisoformat(f"{month}-01").strftime("%B %Y")
    earned = r2(sum(w["earned"] for w in weeks))
    paid = r2(sum(w["payout"]["amount"] for w in weeks if w.get("payout")))
    rows = [["Friday", "Due", "Paid full", "Part", "Earned", "If all paid", "Paid out"]]
    for w in weeks:
        p = w.get("payout")
        rows.append([date.fromisoformat(w["week"]).strftime("%a %b %-d"), w["due"], w["full"], w["partial"], f"${w['earned']:,.2f}", f"${w['potential']:,.2f}",
                     f"${p['amount']:,.2f} · {'Petty Cash' if p['account'] == 'petty' else 'Bank'} · {p['paid_at'][:10]}" if p else "not yet"])
    rows.append(["Month total", sum(w["due"] for w in weeks), sum(w["full"] for w in weeks), sum(w["partial"] for w in weeks), f"${earned:,.2f}",
                 f"${r2(sum(w['potential'] for w in weeks)):,.2f}", f"${paid:,.2f}"])
    t = Table(rows, colWidths=[1.0 * inch, 0.5 * inch, 0.7 * inch, 0.5 * inch, 0.9 * inch, 0.95 * inch, 2.35 * inch], repeatRows=1)
    t.setStyle(TableStyle([("FONT", (0, 0), (-1, 0), "Helvetica-Bold", 9), ("FONT", (0, 1), (-1, -1), "Helvetica", 9), ("FONT", (0, -1), (-1, -1), "Helvetica-Bold", 9),
                           ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#0b1220")), ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
                           ("LINEABOVE", (0, -1), (-1, -1), 0.8, colors.black), ("ROWBACKGROUNDS", (0, 1), (-1, -2), [colors.white, colors.HexColor("#f3f4f6")]),
                           ("ALIGN", (1, 0), (-2, -1), "RIGHT"), ("VALIGN", (0, 0), (-1, -1), "MIDDLE")]))
    story = [Paragraph("The Exchange Alliance", st["Title"]), Paragraph(f"Financial Admin · PACT Collection Pay Statement · {m}", st["Heading2"]),
             Paragraph(f"Prepared for: {', '.join(holders) or 'Financial Admin'}", st["Normal"]),
             Paragraph(f"Pay rate: ${RATE:,.2f} per resident whose ${PACT:,.0f} PACT Fee is collected each Friday; part payments earn their share.", st["Normal"]),
             Spacer(1, 12), t, Spacer(1, 14),
             Paragraph(f"<b>Earned this month:</b> ${earned:,.2f} &nbsp;&nbsp; <b>Paid out:</b> ${paid:,.2f} &nbsp;&nbsp; <b>Still owed:</b> ${r2(earned - paid):,.2f}", st["Normal"]),
             Spacer(1, 30), Paragraph(f"Generated {now()[:10]} · The Exchange Alliance finance engine", st["Italic"])]
    doc.build(story)
    return buf.getvalue()


class PayIn(BaseModel):
    week: str
    account: Literal["bank", "petty"] = "bank"
    note: str = ""


class UnpayIn(BaseModel):
    week: str
    note: str


def build(db, get_user) -> APIRouter:
    r = APIRouter(prefix="/fin/fin-admin", tags=["finance-fin-admin"])

    @r.get("")
    async def get_board(n: int = Query(12, ge=1, le=26), user=Depends(get_user)):
        if not can_view(user):
            raise HTTPException(status_code=403, detail="Only the Financial Admin, a super admin or PMC can see this")
        from .legacy_mirror import allowed  # noqa: PLC0415
        return {**(await board(db, n)), "can_pay": allowed(user), "can_hand_out": can_hand_out(user)}

    @r.get("/cash-due")
    async def cash_due(user=Depends(get_user)):
        """Approved paychecks whose Cash in Hand hasn't been handed out yet — the Financial Admin pays these from Petty Cash."""
        if not can_view(user):
            raise HTTPException(status_code=403, detail="Only the Financial Admin, a super admin or PMC can see this")
        from .cash_ledger import OPERATING, PETTY, REG, cash_out  # noqa: PLC0415
        from .common import C, RESIDENTS  # noqa: PLC0415
        from .fin_admin_collect import INV_START, _et  # noqa: PLC0415
        q = {"status": "verified", "archived": {"$ne": True}, "cash_cleared": {"$ne": True}, "received_at": None, "cash_handed_at": {"$exists": False}, "verified_at": {"$gte": "2026-11-01"}}
        pcs = await db[C["paychecks"]].find(q, {"_id": 0, "id": 1, "resident_id": 1, "employer": 1, "pay_period_start": 1, "pay_period_end": 1, "gross_amount": 1, "split": 1,
                                                 "no_cash": 1, "source": 1, "stipend": 1, "invoice_id": 1, "created_at": 1}).to_list(2000)
        made = {i["id"]: i.get("created_at") async for i in db[C["invoices"]].find({"id": {"$in": list({p["invoice_id"] for p in pcs if p.get("invoice_id")})}}, {"_id": 0, "id": 1, "created_at": 1})}
        pcs = [p for p in pcs if (_et(made.get(p["invoice_id"]) if p.get("invoice_id") else p.get("created_at")) or date.min) >= INV_START
               and (p.get("pay_period_end") or "") >= "2026-11-06"]  # her work starts Fri Nov 13 · nothing for work before Nov 6
        on_reg = set(await db[REG].distinct("ref", {"account_id": {"$in": [PETTY, OPERATING]}, "ref": {"$in": [p["id"] for p in pcs]},  # incl. removed rows: those were settled by correction
                                                    "kind": {"$in": ["payroll_float", "cash_back", "cash_receipt", "ministry_payout"]}}))
        names = {x["id"]: f"{x.get('preferred_name') or x.get('first_name') or ''} {x.get('last_name') or ''}".strip()
                 async for x in db[RESIDENTS].find({"id": {"$in": list({p["resident_id"] for p in pcs})}, "status": "active"}, {"_id": 0, "id": 1, "first_name": 1, "last_name": 1, "preferred_name": 1})}
        out = []
        for p in pcs:
            if not (p.get("no_cash") or p["id"] not in on_reg) or p["resident_id"] not in names:
                continue
            cash = r2(cash_out(p["split"]) + max(p["gross_amount"] - sum(v or 0 for v in p["split"].values()), 0))
            if cash >= 0.01:
                out.append({"id": p["id"], "resident_id": p["resident_id"], "name": names[p["resident_id"]], "employer": p.get("employer"), "cash": cash,
                            "week": f"{p.get('pay_period_start') or '?'} → {p.get('pay_period_end') or '?'}", "kind": "TEA Stipend" if p.get("stipend") else "Ministry Work" if p.get("source") == "ministry_work" else "Paycheck"})
        return {"rows": sorted(out, key=lambda x: (x["name"], x["week"])), "total": r2(sum(x["cash"] for x in out))}

    @r.post("/hand-out/{pid}")
    async def hand_out_cash(pid: str, user=Depends(get_user)):
        """The Financial Admin hands out a resident's Cash in Hand — from Petty Cash only (bank payouts stay with a super admin)."""
        if not can_hand_out(user):
            raise HTTPException(status_code=403, detail="Only the Financial Admin or a super admin can hand out cash")
        from .paychecks import HandOutIn, hand_out  # noqa: PLC0415
        return await hand_out(db, pid, HandOutIn(from_account="petty"), user)

    @r.get("/statement.pdf")
    async def statement(month: str = Query(..., pattern=r"^\d{4}-\d{2}$"), user=Depends(get_user)):
        from fastapi.responses import Response  # noqa: PLC0415
        if not can_view(user):
            raise HTTPException(status_code=403, detail="Only the Financial Admin, a super admin or PMC can see this")
        start = date.fromisoformat(f"{month}-01")
        end = (start.replace(day=28) + timedelta(days=4)).replace(day=1) - timedelta(days=1)
        lf = last_friday()
        if start > lf:
            raise HTTPException(status_code=422, detail="That month hasn't had a Friday yet")
        n = (lf - start).days // 7 + 2
        weeks = [w for w in (await board(db, min(n, 60)))["weeks"] if start.isoformat() <= w["week"] <= end.isoformat()][::-1]
        roles = await db.sys_roles.distinct("id", {"audience": "staff", "permissions": PERM})
        holders = [u.get("name") or u.get("email") async for u in db.users.find({"$or": [{"role_id": {"$in": roles}}, {"staff_permissions": PERM}], "status": {"$ne": "disabled"}}, {"_id": 0, "name": 1, "email": 1})]
        pdf = statement_pdf(month, weeks, holders)
        return Response(pdf, media_type="application/pdf", headers={"Content-Disposition": f'attachment; filename="financial-admin-pay-{month}.pdf"'})

    @r.post("/pay")
    async def pay(body: PayIn, user=Depends(get_user)):
        """Record that this Friday's Financial Admin pay went out of the Bank or Petty Cash."""
        from .legacy_mirror import allowed  # noqa: PLC0415
        from . import cash_ledger as cl  # noqa: PLC0415
        if not allowed(user):
            raise HTTPException(status_code=403, detail="Only a super admin or PMC can pay the Financial Admin")
        if await db[COLL].find_one({"week": body.week, "voided": {"$ne": True}}, {"_id": 1}):
            raise HTTPException(status_code=409, detail="This week is already paid")
        w = next((x for x in (await board(db))["weeks"] if x["week"] == body.week), None)
        if not w:
            raise HTTPException(status_code=422, detail="Pick one of the last 12 Fridays")
        if w["earned"] <= 0:
            raise HTTPException(status_code=422, detail="Nothing earned that week")
        pid, who = new_id(), actor(user)
        acct = cl.PETTY if body.account == "petty" else cl.OPERATING
        try:  # one live payout per Friday, even if two people press Pay at once
            await db[COLL].insert_one({"id": pid, "week": body.week, "claim": True, "voided": False, "at": now()})
        except Exception:  # noqa: BLE001
            raise HTTPException(status_code=409, detail="This week is already paid") from None
        row = await cl.post(db, acct, -w["earned"], KIND, pid, f"Financial Admin pay · week ending {body.week} · {len(w['paid'])} PACT Fees collected", user.get("email") or who.get("name"),
                            auto=False, extra={"week": body.week})
        if not row:
            await db[COLL].delete_one({"id": pid, "claim": True})
            raise HTTPException(status_code=500, detail="Couldn't post to that account — check the Bank / Petty Cash account exists")
        doc = {"id": pid, "week": body.week, "amount": w["earned"], "account": body.account, "residents": len(w["paid"]), "due": w["due"], "note": body.note.strip(),
               "paid_by": who, "paid_at": now(), "cash_entry_id": (row or {}).get("id")}
        await db[COLL].update_one({"id": pid}, {"$set": doc, "$unset": {"claim": ""}})
        return doc

    @r.post("/unpay")
    async def unpay(body: UnpayIn, user=Depends(get_user)):
        from .legacy_mirror import allowed  # noqa: PLC0415
        from . import cash_ledger as cl  # noqa: PLC0415
        if not allowed(user):
            raise HTTPException(status_code=403, detail="Only a super admin or PMC can undo a payment")
        if len(re.findall(r"[A-Za-z]", body.note)) < 5:
            raise HTTPException(status_code=422, detail="Write a note of at least 5 letters")
        p = await db[COLL].find_one({"week": body.week, "voided": {"$ne": True}}, {"_id": 0})
        if not p:
            raise HTTPException(status_code=404, detail="That week isn't paid")
        await cl.reverse(db, KIND, p["id"], user.get("email") or actor(user).get("name"), body.note)
        await db[COLL].update_one({"id": p["id"]}, {"$set": {"voided": True, "voided_by": actor(user), "voided_at": now(), "void_note": body.note}})
        return {"ok": True}

    return r


async def friday_text(db) -> str:
    """Friday 5 PM text: this Friday's PACT collected, who still owes, and what's left to earn."""
    w = (await board(db, 1))["weeks"][0]
    d = date.fromisoformat(w["week"]).strftime("%a %b %-d")
    owe = [x["name"].split(" ")[0] + (" " + x["name"].split(" ")[-1][:1] + "." if " " in x["name"] else "") for x in w["unpaid"]]
    names = ", ".join(owe[:15]) + (f" +{len(owe) - 15} more" if len(owe) > 15 else "")
    head = f"PACT recap {d}: {len(w['paid'])} of {w['due']} paid. You earned ${w['earned']:,.2f} of ${w['potential']:,.2f}."
    if w["waiting"]:
        head += f" {len(w['waiting'])} waiting on employer (${w['waiting_amount']:,.2f} once paid)."
    return head + (f" Still owe ({len(owe)}): {names}. Collect them to earn ${w['missed']:,.2f} more." if owe else " Everyone paid!")


def coming_friday(t: Optional[date] = None) -> date:
    t = t or date.today()
    return t + timedelta(days=(4 - t.weekday()) % 7)


async def pact_owed(db) -> dict:
    """Wednesday nudge: residents whose PACT for the coming Friday isn't paid yet (incl. those waiting on an employer invoice)."""
    w = (await board(db, 1, coming_friday()))["weeks"][0]
    return {x["resident_id"]: {"amount": r2(PACT - x["pact"]), "week": date.fromisoformat(w["week"]).strftime("%a %b %-d")} for x in w["paid"] + w["unpaid"] + w["waiting"] if x["pact"] < PACT - 0.004}


async def startup(db) -> None:
    await db[COLL].create_index("week", unique=True, partialFilterExpression={"voided": False})
    await seed_role(db)
    if not await db.sms_rules.find_one({"trigger": "fin_admin_friday"}):  # owner: on, Fridays 5 PM Eastern, Financial Admin + super admins
        await db.sms_rules.insert_one({"trigger": "fin_admin_friday", "enabled": True, "day": 5, "time": "17:00", "message": "Hi {first_name}, {recap}",
                                       "audience": {"kind": "fin_admin"}, "urgent": False, "updated_at": now()})
    if not await db.sms_rules.find_one({"trigger": "pact_owed"}):  # owner: on, Wednesdays 1 PM Eastern, residents who still owe PACT
        await db.sms_rules.insert_one({"trigger": "pact_owed", "enabled": True, "day": 3, "time": "13:00", "audience": {"kind": "pact_owed"}, "urgent": False, "updated_at": now(),
                                       "message": PACT_MSG})
    if not await db.sys_migrations.find_one({"key": "assign_fin_admin_battle_v1"}):  # owner: Adrienne Battle is the Financial Admin
        await db.sys_migrations.insert_one({"key": "assign_fin_admin_battle_v1", "at": now()})
        await db.users.update_one({"email": "a.b.battleconsulting@gmail.com"}, {"$addToSet": {"staff_permissions": PERM}, "$set": {"mobile_phone_number": "+18433537049"}})


async def seed_role(db) -> None:
    """The owner's new staff role; they set who holds it on the Roles board."""
    if await db.sys_migrations.find_one({"key": "seed_fin_admin_role_v1"}):
        return
    await db.sys_migrations.insert_one({"key": "seed_fin_admin_role_v1", "at": now()})
    if not await db.sys_roles.find_one({"title": {"$regex": "^financial admin$", "$options": "i"}, "audience": "staff"}):
        await db.sys_roles.insert_one({"id": new_id(), "title": "Financial Admin", "audience": "staff", "description": "Collects PACT Fees each Friday · paid $15 per resident who pays",
                                       "permissions": [PERM], "cards": ["cap_fin_20"], "special_cards": [], "created_by": {"id": None, "name": "System"},
                                       "created_at": now(), "updated_at": now()})
