"""Problems Inbox: every open flag across the platform, computed live from the records (so it clears itself when fixed)."""
from datetime import datetime, timezone

from fastapi import APIRouter, Depends

from problems_obsolete import BulkObsoleteIn, ObsoleteIn, RestoreIn  # noqa: F401
from resident_engine.lifepass import _due_at

ACTIVE = {"status": {"$ne": "archived"}}


async def collect(db) -> list:
    res = {r["id"]: r async for r in db.re_residents.find(ACTIVE, {"_id": 0, "id": 1, "first_name": 1, "last_name": 1,
                                                                  "program_agreement_signed_at": 1, "pin_hash": 1, "created_at": 1})}
    name = lambda rid: (f"{res[rid]['first_name']} {res[rid]['last_name']}" if rid in res else None)  # noqa: E731
    out = []

    def add(code, pid, title, detail, rid=None, since=None, **ctx):
        out.append({"id": f"{code}:{pid}", "code": code, "title": title, "detail": detail, "resident_id": rid,
                    "resident_name": name(rid) if rid else None, "since": since, "ctx": {"residentId": rid, **ctx}})

    async for p in db.fin_paychecks.find({"status": "flagged", "archived": {"$ne": True}, "resident_id": {"$in": list(res)}}, {"_id": 0}):
        dup = (p.get("notes") or "").startswith("Likely duplicate")
        add("paycheck_duplicate" if dup else "paycheck_flagged", p["id"], "Paycheck looks like a duplicate" if dup else "Paycheck flagged",
            f"{p.get('employer') or 'Paycheck'} · {p['pay_period_start']} → {p['pay_period_end']} · ${p.get('gross_amount', 0):,.2f} · {p.get('notes') or ''}",
            p["resident_id"], p.get("updated_at") or p.get("self_reported_at"), paycheckId=p["id"])
    async for c in db.fin_clearinghouse.find({"status": "flagged", "archived": {"$ne": True}}, {"_id": 0}):
        add("clearinghouse_flagged", c["id"], "Clearinghouse period flagged", f"{c.get('label')} · {c.get('flag_reason') or ''}", since=c.get("updated_at"), periodId=c["id"])
    async for i in db.fin_invoices.find({"archived": {"$ne": True}, "$expr": {"$gt": ["$paid_amount", "$total_amount"]}}, {"_id": 0}):
        add("invoice_overpaid", i["id"], "Invoice overpaid", f"{i.get('invoice_number') or 'Invoice'} · overpaid by ${i['paid_amount'] - i['total_amount']:,.2f}", since=i.get("updated_at"), invoiceId=i["id"])
    now = datetime.now(timezone.utc)
    async for o in db.re_campus_checkouts.find({"returned_at": None, "archived": {"$ne": True}, "resident_id": {"$in": list(res)}}, {"_id": 0}):
        try:
            due = _due_at(o)
        except Exception:  # noqa: BLE001
            due = None
        if due and due < now:
            add("checkout_overdue", o["id"], "Past back-by time", f"Went to {o.get('destination') or 'unknown'} · back by {o.get('expected_return')}", o["resident_id"], o.get("left_at"), checkoutId=o["id"])
    async for a in db.re_pillar_assignments.find({"status": "resident_submitted", "archived": {"$ne": True}, "resident_id": {"$in": list(res)}}, {"_id": 0}):
        add("pillar_review", a["id"], "Homework waiting for review", f"{a.get('node_snapshot', {}).get('title') or a.get('pillar_id')}", a["resident_id"], a.get("submitted_at"), assignmentId=a["id"])
    async for h in db.re_homework_tasks.find({"status": "overdue", "archived": {"$ne": True}, "resident_id": {"$in": list(res)}}, {"_id": 0}):
        add("pillar_overdue", h["id"], "Homework overdue", f"{h.get('title') or h.get('pillar_id') or 'Homework'} · due {str(h.get('due_at'))[:10]}", h["resident_id"], h.get("due_at"), homeworkId=h["id"])
    pts = {}
    async for x in db.re_conduct_ledger.find({"voided": {"$ne": True}, "archived": {"$ne": True}, "resident_id": {"$in": list(res)}}, {"_id": 0, "resident_id": 1, "points": 1}):
        pts[x["resident_id"]] = pts.get(x["resident_id"], 0) + (x.get("points") or 0)
    for rid, p in pts.items():
        if 100 - p < 50:
            add("conduct_low", rid, "Conduct score is low", f"Score {100 - p} of 100", rid)
    from doc_engine.packs import resident_pending  # noqa: PLC0415
    pack = await resident_pending(db)
    has_pack = await db.doc_library.count_documents({"audience": "resident", "required": True, "status": "active"}) > 0
    agr = {d["id"] async for d in db.doc_documents.find({"title": {"$regex": "agreement", "$options": "i"}}, {"_id": 0, "id": 1})}
    signed = {a["recipient_id"] async for a in db.doc_assignments.find({"document_id": {"$in": list(agr)}, "recipient_type": "resident",
                                                                         "status": {"$in": ["signed", "acknowledged"]}}, {"_id": 0, "recipient_id": 1})}
    for rid, r in res.items():
        if has_pack:
            if pack.get(rid):
                add("agreement_unsigned", rid, "Required documents not signed", f"{len(pack[rid])} waiting: {', '.join(pack[rid][:4])}", rid, r.get("created_at"), docs=sorted(pack[rid]))
        elif not r.get("program_agreement_signed_at") and rid not in signed:
            add("agreement_unsigned", rid, "Program agreement not signed", "No signed agreement on file", rid, r.get("created_at"))
        if not r.get("pin_hash"):
            add("no_pin", rid, "No PACT Life Pass PIN", "Resident can't sign in to PACT Life Pass with a PIN", rid, r.get("created_at"))
    async for p in db.fin_paychecks.find({"waterfall.breaks.0": {"$exists": True}, "waterfall.reviewed": None, "status": {"$ne": "voided"}, "archived": {"$ne": True},
                                          "resident_id": {"$in": list(res)}}, {"_id": 0, "id": 1, "resident_id": 1, "employer": 1, "gross_amount": 1, "pay_period_end": 1, "waterfall": 1, "created_at": 1}):
        add("waterfall_break", p["id"], "Paycheck split skipped the payment order",
            f"{p.get('employer') or 'Paycheck'} · ${p.get('gross_amount', 0):,.2f} · {' · '.join(b['text'] for b in p['waterfall']['breaks'])}", p["resident_id"], p.get("created_at"), paycheckId=p["id"])
    truth = await db.fin_pc_truth.find({"status": "open"}, {"_id": 0}).to_list(5000)
    gone = {r["id"]: f"{r['first_name']} {r['last_name']} (archived)" async for r in db.re_residents.find(
        {"id": {"$in": [c["resident_id"] for c in truth if c["resident_id"] not in res]}}, {"_id": 0, "id": 1, "first_name": 1, "last_name": 1})}
    for c in truth:
        lost = [x for x in c.get("superseded") or [] if not x.get("kept") and not x.get("restored")]
        add("paycheck_superseded", c["id"], "Paycheck week resolved — please review",
            ("Amounts differ a lot — check this one · " if c.get("gross_gap") else "") + f"Week of {c['week']} · kept {c['winner']['source'].lower()} ${c['winner'].get('gross_amount') or 0:,.2f} · set aside "
            + ", ".join(f"{x['source'].lower()} ${x.get('gross_amount') or 0:,.2f}" for x in lost), c["resident_id"], c.get("created_at"), truthId=c["id"], week=c["week"])
        if c["resident_id"] in gone:
            out[-1]["resident_name"] = gone[c["resident_id"]]
    from finance_engine.selflog_undo import candidates  # noqa: PLC0415
    for c in await candidates(db):
        p = c["paycheck"]
        if p["resident_id"] in res:
            add("selflog_unpaid_invoice", p["id"], "Self-log on unpaid invoice",
                f"Week ending {c['week']} · self-logged {p.get('employer') or 'paycheck'} ${p.get('gross_amount', 0):,.2f} · invoice #{c['invoice']['invoice_number']} not paid yet",
                p["resident_id"], p.get("created_at"), paycheckId=p["id"], week=c["week"], invoiceNumber=c["invoice"]["invoice_number"], exactMatch=c["exact"])
    async for t in db.fin_transactions.find({"reference_type": "resident_advance", "voided": {"$ne": True}, "advance_reviewed": None, "resident_id": {"$in": list(res)},
                                             "$or": [{"category": {"$in": [None, ""]}}, {"reason": {"$in": [None, ""]}}]}, {"_id": 0}):
        add("advance_missing_info", t["id"], "Resident advance is missing its category or note", f"${t['amount']:,.2f} · {t.get('description') or ''}", t["resident_id"], t.get("created_at"), txnId=t["id"])
    async for g in db.sys_glitch_reports.find({"status": "open"}, {"_id": 0}):
        add("system_glitch", g["id"], f"Possible system glitch · {g['area_label']}", g["reason"][:300], g.get("resident_id"), g["at"])
    return out


async def notices(db) -> list:
    """Low priority, not counted: out-of-order paychecks logged with a reason on file (last 30 days)."""
    from datetime import timedelta  # noqa: PLC0415
    since = (datetime.now(timezone.utc) - timedelta(days=30)).isoformat()
    res = {r["id"]: f"{r['first_name']} {r['last_name']}" async for r in db.re_residents.find(ACTIVE, {"_id": 0, "id": 1, "first_name": 1, "last_name": 1})}
    out = []
    async for p in db.fin_paychecks.find({"waterfall.order_skipped": True, "waterfall.note": {"$nin": [None, ""]}, "status": {"$ne": "voided"}, "archived": {"$ne": True},
                                          "created_at": {"$gte": since}, "resident_id": {"$in": list(res)}}, {"_id": 0, "id": 1, "resident_id": 1, "employer": 1, "gross_amount": 1, "waterfall": 1, "created_at": 1}):
        rv = p["waterfall"].get("reviewed") or {}
        out.append({"id": f"paycheck_order_noted:{p['id']}", "code": "paycheck_order_noted", "title": "Paycheck logged with warning · reason on file", "priority": "low",
                    "detail": f"{p.get('employer') or 'Paycheck'} · ${p.get('gross_amount', 0):,.2f} · logged out of order by {(rv.get('by') or {}).get('name') or 'staff'} · {p['waterfall']['note']}",
                    "resident_id": p["resident_id"], "resident_name": res.get(p["resident_id"]), "since": p.get("created_at"), "ctx": {"residentId": p["resident_id"], "paycheckId": p["id"]}})
    return sorted(out, key=lambda x: str(x["since"] or ""), reverse=True)


async def visible(db) -> list:
    """Open problems minus the ones a super admin marked obsolete (for that exact record)."""
    from problems_obsolete import cleared_keys, key_of  # noqa: PLC0415
    hidden = await cleared_keys(db)
    return [x for x in await collect(db) if key_of(x) not in hidden]


ORDER = ["system_glitch", "checkout_overdue", "paycheck_flagged", "paycheck_duplicate", "paycheck_superseded", "selflog_unpaid_invoice", "waterfall_break", "advance_missing_info", "invoice_overpaid", "clearinghouse_flagged", "pillar_review",
         "pillar_overdue", "conduct_low", "agreement_unsigned", "no_pin"]
_count = {}


async def open_count(db) -> int:
    """Cached count for the desktop card metric (60s)."""
    import time  # noqa: PLC0415
    if _count.get("exp", 0) < time.time():
        _count.update(n=len(await visible(db)), exp=time.time() + 60)
    return _count["n"]


def build(db, get_user) -> APIRouter:
    r = APIRouter(prefix="/problems", tags=["problems"])

    @r.post("/glitch/{gid}/resolve")
    async def resolve_glitch(gid: str, user=Depends(get_user)):
        from datetime import datetime, timezone  # noqa: PLC0415
        res = await db.sys_glitch_reports.update_one({"id": gid, "status": "open"}, {"$set": {"status": "resolved", "resolved_by": user.get("name") or user.get("email"),
                                                                                             "resolved_at": datetime.now(timezone.utc).isoformat()}})
        if not res.matched_count:
            from fastapi import HTTPException  # noqa: PLC0415
            raise HTTPException(status_code=404, detail="Glitch report not found or already resolved")
        return {"ok": True}

    @r.get("")
    async def problems(user=Depends(get_user)):
        import problems_obsolete as ob  # noqa: PLC0415
        live = await collect(db)
        hidden = await ob.cleared_keys(db)
        rows = [x for x in live if ob.key_of(x) not in hidden]
        rows.sort(key=lambda x: str(x.get("since") or ""), reverse=True)
        rows.sort(key=lambda x: ORDER.index(x["code"]) if x["code"] in ORDER else len(ORDER))
        counts = {}
        for x in rows:
            counts[x["code"]] = counts.get(x["code"], 0) + 1
        out = {"problems": rows, "counts": counts, "total": len(rows), "can_obsolete": ob.can(user), "notices": await notices(db)}
        live_keys = {ob.key_of(x) for x in live}
        await ob.resolve_fixed(db, live_keys)
        if out["can_obsolete"]:
            out["cleared"] = await ob.cleared_view(db, live_keys)
        return out

    @r.post("/obsolete")
    async def mark_obsolete(body: ObsoleteIn, user=Depends(get_user)):
        import problems_obsolete as ob  # noqa: PLC0415
        doc = await ob.clear(db, user, await collect(db), body)
        _count.clear()
        return doc

    @r.post("/obsolete/bulk")
    async def bulk_obsolete(body: BulkObsoleteIn, user=Depends(get_user)):
        import problems_obsolete as ob  # noqa: PLC0415
        out = await ob.clear_many(db, user, await collect(db), body)
        _count.clear()
        return out

    @r.post("/obsolete/restore")
    async def restore_obsolete(body: RestoreIn, user=Depends(get_user)):
        import problems_obsolete as ob  # noqa: PLC0415
        doc = await ob.restore(db, user, body)
        _count.clear()
        return {**doc, "still_open": any(ob.key_of(x) == doc["key"] for x in await collect(db))}

    @r.get("/duplicate/{pid}")
    async def duplicate(pid: str, user=Depends(get_user)):  # noqa: ARG001
        """Find the paycheck this one duplicates, and recommend which to remove and how."""
        from datetime import date  # noqa: PLC0415
        from fastapi import HTTPException  # noqa: PLC0415
        pc = await db.fin_paychecks.find_one({"id": pid}, {"_id": 0})
        if not pc:
            raise HTTPException(status_code=404, detail="Paycheck not found")
        d = lambda v: date.fromisoformat(str(v)[:10])  # noqa: E731
        posted = lambda p: bool(p.get("ledger_already_posted") or p.get("ledger_txn_ids") or p.get("status") == "verified")  # noqa: E731
        import re  # noqa: PLC0415
        hint = re.search(r"as the (\d{4}-\d{2}-\d{2}) paycheck \(.*?\$([\d,.]+)\)", pc.get("notes") or "")
        h_date, h_amt = (hint.group(1), float(hint.group(2).replace(",", "").rstrip("."))) if hint else (None, None)
        matches, archived = [], []
        async for o in db.fin_paychecks.find({"resident_id": pc["resident_id"], "id": {"$ne": pid}, "status": {"$ne": "voided"}}, {"_id": 0}):
            try:
                days = (min(d(pc["pay_period_end"]), d(o["pay_period_end"])) - max(d(pc["pay_period_start"]), d(o["pay_period_start"]))).days + 1
            except Exception:  # noqa: BLE001
                continue
            same_gross = abs((o.get("gross_amount") or 0) - (pc.get("gross_amount") or 0)) < 0.01
            named = h_amt is not None and abs((o.get("gross_amount") or 0) - h_amt) < 0.01 and abs((d(o["pay_period_end"]) - d(h_date)).days) <= 7
            if days < 4 and not (same_gross and days > 0) and not named:
                continue
            score = (100 - abs((d(o["pay_period_end"]) - d(h_date)).days) if named else 0) + max(days, 0) + (5 if same_gross else 0) + (2 if (o.get("employer") or "").lower() == (pc.get("employer") or "").lower() else 0)
            (archived if o.get("archived") else matches).append({**o, "overlap_days": days, "same_gross": same_gross, "posted": posted(o), "score": score})
        matches.sort(key=lambda m: -m["score"])
        archived.sort(key=lambda m: -m["score"])
        best = matches[0] if matches else None
        why, remove, keep = [], pc, best
        if best:
            why.append(f"Both cover the same work week ({best['overlap_days']} days overlap: {pc['pay_period_start']}→{pc['pay_period_end']} and {best['pay_period_start']}→{best['pay_period_end']})."
                       if best["overlap_days"] >= 4 else f"The flag note names this match: the {best['pay_period_end']} paycheck for ${best.get('gross_amount', 0):,.2f} (old-portal work weeks were shifted when imported).")
            why.append("Same gross pay." if best["same_gross"] else f"Gross differs: ${pc.get('gross_amount', 0):,.2f} vs ${best.get('gross_amount', 0):,.2f}.")
            if best.get("status") == "flagged" and pc.get("status") != "flagged":
                remove, keep = best, pc
            inv = lambda x: (x.get("source_info") or {}).get("kind") == "invoice"  # noqa: E731
            if inv(remove) != inv(keep):
                if inv(remove):
                    remove, keep = keep, remove
                why.append(f"Invoice paychecks take precedence: keep the one backed by labor invoice {(keep.get('source_info') or {}).get('invoice_short_id')}.")
            elif posted(remove) and not posted(keep):
                remove, keep = keep, remove
            label = "the flagged copy" if remove.get("status") == "flagged" else f"the {remove.get('status', '').replace('_', ' ')} copy"
            why.append(f"Remove {label} ({remove.get('employer') or 'paycheck'}, {remove.get('pay_period_start')}→{remove.get('pay_period_end')}, ${remove.get('gross_amount', 0):,.2f})."
                       + (" Its money is in the ledger, so archiving it also takes that money out of the balances." if posted(remove) else " It never posted to the ledger, so voiding it changes no balance."))
        return {"paycheck": {**pc, "posted": posted(pc)}, "matches": matches[:3], "archived_match": None if best else (archived[0] if archived else None),
                "recommendation": best and {"remove_id": remove["id"], "keep_id": keep["id"], "method": "archive" if posted(remove) else "void", "why": why}}

    @r.get("/item/{pid:path}")
    async def item(pid: str, user=Depends(get_user)):  # noqa: ARG001
        """One problem (null once fixed) plus the records the guided fix needs."""
        prob = next((x for x in await collect(db) if x["id"] == pid), None)
        code, _, ref = pid.partition(":")
        one = lambda coll, q: db[coll].find_one(q, {"_id": 0})  # noqa: E731
        ctx = {}
        if code == "checkout_overdue":
            o = await one("re_campus_checkouts", {"id": ref}) or {}
            due = _due_at(o) if o.get("left_at") else None
            ctx["checkout"] = {k: o.get(k) for k in ("id", "destination", "expected_return", "left_at", "left_at_local", "returned_at", "resident_id")}
            ctx["checkout"]["overdue_minutes"] = int((datetime.now(timezone.utc) - due).total_seconds() // 60) if due else None
            ctx["properties"] = [{"id": p["id"], "name": p.get("property_name") or p.get("name")} async for p in db.re_properties.find({}, {"_id": 0, "id": 1, "name": 1, "property_name": 1})]
        elif code in ("waterfall_break", "selflog_unpaid_invoice"):
            ctx["paycheck"] = await one("fin_paychecks", {"id": ref})
        elif code == "advance_missing_info":
            ctx["advance"] = await one("fin_transactions", {"id": ref})
            from finance_engine.moves import ADVANCE_CATS  # noqa: PLC0415
            ctx["categories"] = list(ADVANCE_CATS)
        elif code == "paycheck_superseded":
            ctx["truth"] = await one("fin_pc_truth", {"id": ref})
        elif code in ("paycheck_flagged", "paycheck_duplicate"):
            ctx["paycheck"] = await one("fin_paychecks", {"id": ref})
        elif code == "invoice_overpaid":
            inv = await one("fin_invoices", {"id": ref}) or {}
            ctx["invoice"] = {k: inv.get(k) for k in ("id", "invoice_number", "total_amount", "paid_amount", "status")}
            ctx["invoice"]["payments"] = [{**{k: p.get(k) for k in ("amount", "method", "reference", "received_on", "memo", "reversed")}, "idx": i}
                                          for i, p in enumerate(inv.get("payments") or [])]
        elif code == "clearinghouse_flagged":
            c = await one("fin_clearinghouse", {"id": ref}) or {}
            ctx["period"] = {k: c.get(k) for k in ("id", "label", "flag_reason", "status", "period_start", "period_end", "total_variance")}
        elif code == "pillar_review":
            a = await one("re_pillar_assignments", {"id": ref}) or {}
            ctx["assignment"] = {"id": a.get("id"), "title": (a.get("node_snapshot") or {}).get("title") or (a.get("node_snapshot") or {}).get("question_text"),
                                 "question": (a.get("node_snapshot") or {}).get("question_text"), "pillar_id": a.get("pillar_id"),
                                 "selected_option": a.get("selected_option"), "resident_reason": a.get("resident_reason"), "submitted_at": a.get("submitted_at")}
        elif code == "pillar_overdue":
            h = await one("re_homework_tasks", {"id": ref}) or {}
            ctx["homework"] = {k: h.get(k) for k in ("id", "title", "pillar_id", "due_at", "assigned_at", "status", "description")}
        elif code == "conduct_low":
            ctx["demerits"] = await db.re_conduct_ledger.find({"resident_id": ref, "voided": {"$ne": True}, "archived": {"$ne": True}},
                                                             {"_id": 0, "id": 1, "incident_at": 1, "infraction_label": 1, "points": 1, "signature_status": 1, "notes": 1}).sort("incident_at", -1).to_list(10)
        elif code == "agreement_unsigned" and await db.doc_library.count_documents({"audience": "resident", "required": True, "status": "active"}):
            from doc_engine.packs import required_ids  # noqa: PLC0415
            ctx["pack"] = await db.doc_requests.find({"person_type": "resident", "person_id": ref, "status": "pending", "library_id": {"$in": await required_ids(db, "resident")}},
                                                    {"_id": 0, "id": 1, "title": 1, "sent_at": 1, "reminders": 1}).to_list(50)
        elif code == "agreement_unsigned":
            ctx["documents"] = await db.doc_documents.find({"title": {"$regex": "agreement", "$options": "i"}, "status": {"$in": ["finalized", "assigned", "signed"]}},
                                                         {"_id": 0, "id": 1, "title": 1}).to_list(50)
            ctx["sent"] = await db.doc_assignments.find({"recipient_id": ref, "recipient_type": "resident", "document_id": {"$in": [d["id"] for d in ctx["documents"]]}},
                                                      {"_id": 0, "id": 1, "document_id": 1, "status": 1, "sent_at": 1}).to_list(20)
        elif code == "no_pin":
            rr = await one("re_residents", {"id": ref}) or {}
            ctx["pin"] = {"has_phone": bool(rr.get("mobile_phone_hash")), "phone_last4": rr.get("mobile_phone_last4")}
        return {"problem": prob, "context": ctx}

    from fastapi import HTTPException  # noqa: PLC0415
    from pydantic import BaseModel  # noqa: PLC0415

    class ExtendIn(BaseModel):
        due_on: str
        reason: str

    class SignedIn(BaseModel):
        signed_on: str
        note: str

    def _who(user):
        return {"id": user.get("id"), "name": user.get("name") or user.get("email")}

    @r.post("/homework/{hid}/extend")
    async def extend(hid: str, body: ExtendIn, user=Depends(get_user)):
        """Give overdue homework a new due date (end of that local day) with a reason."""
        from datetime import date, time  # noqa: PLC0415
        if not body.reason.strip():
            raise HTTPException(status_code=422, detail="Say why you're extending it")
        try:
            day = date.fromisoformat(body.due_on)
        except ValueError as e:
            raise HTTPException(status_code=422, detail="Pick a real date") from e
        if day <= datetime.now(timezone.utc).date():
            raise HTTPException(status_code=422, detail="The new due date must be after today")
        h = await db.re_homework_tasks.find_one({"id": hid}, {"_id": 0})
        if not h:
            raise HTTPException(status_code=404, detail="Homework not found")
        if h.get("status") != "overdue":
            raise HTTPException(status_code=409, detail="This homework isn't overdue anymore")
        due = datetime.combine(day, time(23, 59), tzinfo=timezone.utc).isoformat()
        ts = datetime.now(timezone.utc).isoformat()
        await db.re_homework_tasks.update_one({"id": hid}, {"$set": {"status": "assigned", "due_at": due, "updated_at": ts},
                                                            "$push": {"history": {"at": ts, "actor": _who(user), "action": "extended", "from": h.get("due_at"), "to": due, "note": body.reason.strip()}}})
        _count.clear()
        return {"ok": True, "due_at": due}

    @r.post("/agreement/{rid}/mark-signed")
    async def mark_signed(rid: str, body: SignedIn, user=Depends(get_user)):
        """Record a program agreement the resident signed on paper."""
        if user.get("role") != "super_admin":
            raise HTTPException(status_code=403, detail="Only a super admin can record a paper agreement")
        if not body.note.strip():
            raise HTTPException(status_code=422, detail="Add a note saying where the paper copy is kept")
        try:
            day = datetime.fromisoformat(body.signed_on).date()
        except ValueError as e:
            raise HTTPException(status_code=422, detail="Pick a real date") from e
        if day > datetime.now(timezone.utc).date():
            raise HTTPException(status_code=422, detail="Signed date can't be in the future")
        res = await db.re_residents.update_one({"id": rid}, {"$set": {"program_agreement_signed_at": f"{day.isoformat()}T12:00:00+00:00",
                                                                     "program_agreement_source": {"kind": "paper", "note": body.note.strip(), "by": _who(user),
                                                                                                  "at": datetime.now(timezone.utc).isoformat()}}})
        if not res.matched_count:
            raise HTTPException(status_code=404, detail="Resident not found")
        _count.clear()
        return {"ok": True}

    class AdvanceFixIn(BaseModel):
        category: str
        note: str

    @r.post("/advance/{tid}/fix")
    async def fix_advance(tid: str, body: AdvanceFixIn, user=Depends(get_user)):
        """Add the missing category and note to a resident advance (the amount stays as posted)."""
        from finance_engine.moves import ADVANCE_CATS  # noqa: PLC0415
        if body.category not in ADVANCE_CATS or not body.note.strip():
            raise HTTPException(status_code=422, detail="Pick a category and write a note")
        res = await db.fin_transactions.update_one({"id": tid, "reference_type": "resident_advance"}, {"$set": {
            "category": body.category, "reason": body.note.strip(), "description": f"Resident advance · {body.category} · {body.note.strip()}",
            "advance_reviewed": {**_who(user), "at": datetime.now(timezone.utc).isoformat()}}})
        if not res.matched_count:
            raise HTTPException(status_code=404, detail="Advance not found")
        _count.clear()
        return {"ok": True}

    return r
