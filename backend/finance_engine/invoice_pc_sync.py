"""Every resident pay line on an employer labor invoice must have its paycheck in Paycheck Intake.
Root cause fixed here: old-portal paychecks were imported without a link to their invoice line, and the 'already has a paycheck'
check matched them only loosely (same amount within 30 days) without ever linking — so the week board found no paycheck for the
invoice's week and the line never reached Invoice Paychecks either. This links each line to its real paycheck, or auto-logs one."""
from datetime import date, timedelta

from .common import C, ENGINE, RESIDENTS, history_entry, new_id, now, post_row
from .paychecks import MINISTRY_NOTE, SOURCES, SPLIT_BUCKET

RENT, CM = 175.0, 125.0
SYS = {"id": None, "name": "System · invoice paycheck sync", "role": "super_admin"}


def _d(v):
    try:
        return date.fromisoformat(str(v)[:10]) if v else None
    except ValueError:
        return None


async def _plan(db, rid: str | None = None) -> tuple:
    lc, pc = C["invoice_lines"], C["paychecks"]
    q = {"resident_id": rid} if rid else {"resident_id": {"$nin": [None, ""]}}
    lines = await db[lc].find({**q, "line_pay": {"$gt": 0}, "paycheck_dismissed": {"$ne": True}}, {"_id": 0}).to_list(50000)
    invs = {i["id"]: i async for i in db[C["invoices"]].find({"id": {"$in": list({x["invoice_id"] for x in lines})}, "flow": "receivable", "voided": {"$ne": True}, "status": {"$ne": "voided"}},
                                                              {"_id": 0, "id": 1, "invoice_number": 1, "period_start": 1, "period_end": 1, "vendor_id": 1, "status": 1, "ministry": 1})}
    rids = list({x["resident_id"] for x in lines})
    pcs = {p["id"]: p async for p in db[pc].find({"resident_id": {"$in": rids}, "status": {"$ne": "voided"}, "archived": {"$ne": True}},
                                                 {"_id": 0, "id": 1, "resident_id": 1, "gross_amount": 1, "pay_period_end": 1, "invoice_id": 1, "invoice_line_id": 1, "source_info": 1})}
    kept = set(await db[pc].distinct("id", {"id": {"$in": [x["paycheck_id"] for x in lines if x.get("paycheck_id")]}, "status": {"$ne": "voided"}}))  # archived (superseded) still counts as linked
    taken = {x["paycheck_id"] for x in lines if x.get("paycheck_id") in kept}
    todo = [x for x in lines if x["invoice_id"] in invs and x.get("paycheck_id") not in kept]
    num = {i["invoice_number"]: i["id"] for i in invs.values()}

    def names(p):  # invoice a paycheck says it belongs to (the old portal's invoice # on it wins over a link)
        n = (p.get("source_info") or {}).get("invoice_short_id")
        return (num.get(n) if n else None) or p.get("invoice_id") or ("?" if n else None)

    link, make, review = [], [], []
    for ln in sorted(todo, key=lambda x: (invs[x["invoice_id"]].get("period_end") or "")):
        inv = invs[ln["invoice_id"]]
        mine = [p for p in pcs.values() if p["resident_id"] == ln["resident_id"] and p["id"] not in taken]
        hit = next((p for p in mine if names(p) == inv["id"] and (not p.get("invoice_line_id") or p["invoice_line_id"] == ln["id"])), None)
        if not hit:
            end = _d(inv.get("period_end"))
            near = [p for p in mine if not names(p) and end and _d(p.get("pay_period_end")) and end - timedelta(days=1) <= _d(p["pay_period_end"]) <= end + timedelta(days=8)]
            near.sort(key=lambda p: (abs((p.get("gross_amount") or 0) - ln["line_pay"]) >= 0.01, abs((_d(p["pay_period_end"]) - end).days)))
            hit = next((p for p in near if abs((p.get("gross_amount") or 0) - ln["line_pay"]) < 0.01), None)
        if hit:
            taken.add(hit["id"])
            link.append((ln, inv, hit))
        elif any(names(p) == inv["id"] for p in pcs.values() if p["resident_id"] == ln["resident_id"]):
            review.append((ln, inv))  # a paycheck names this invoice but is held by another line: staff decide
        elif end and any(_d(p.get("pay_period_end")) and end - timedelta(days=3) <= _d(p["pay_period_end"]) <= end + timedelta(days=10) for p in mine if not names(p)):
            review.append((ln, inv))  # a paycheck of another amount sits in that week (old portal often paid several lines as one): staff decide in Invoice Paychecks
        else:
            make.append((ln, inv))
    return link, make, review


async def invoice_weeks(db, rid: str | None = None) -> dict:
    """paycheck id → the pay week of the invoice line it belongs to (same week the board puts the invoice in)."""
    from .selflog_undo import lines_for, pay_week, pinned  # noqa: PLC0415
    q = {"resident_id": rid} if rid else {"resident_id": {"$nin": [None, ""]}}
    pins = {p["line_id"]: date.fromisoformat(p["week"]) for p in await pinned(db, rid)}
    lpc = {x["id"]: x.get("paycheck_id") async for x in db[C["invoice_lines"]].find({**q, "paycheck_id": {"$nin": [None, ""]}}, {"_id": 0, "id": 1, "paycheck_id": 1})}
    return {lpc[x["id"]]: pins.get(x["id"]) or pay_week(x["inv"]) for x in await lines_for(db, rid) if lpc.get(x["id"])}


async def relink_by_name(db, rid: str | None = None, dry: bool = False) -> list:
    """Old-portal imports linked some lines to the paycheck one week over; each paycheck names its true invoice — follow that."""
    lc, pc = C["invoice_lines"], C["paychecks"]
    q = {"resident_id": rid} if rid else {"resident_id": {"$nin": [None, ""]}}
    lines = await db[lc].find({**q, "line_pay": {"$gt": 0}}, {"_id": 0, "id": 1, "invoice_id": 1, "resident_id": 1, "paycheck_id": 1, "line_pay": 1}).to_list(50000)
    num = {i["invoice_number"]: i["id"] async for i in db[C["invoices"]].find({"id": {"$in": list({x["invoice_id"] for x in lines})}, "voided": {"$ne": True}, "status": {"$ne": "voided"}},
                                                                                 {"_id": 0, "id": 1, "invoice_number": 1})}
    pcs = {p["id"]: p async for p in db[pc].find({"resident_id": {"$in": list({x["resident_id"] for x in lines})}, "status": {"$ne": "voided"}, "archived": {"$ne": True}},
                                                 {"_id": 0, "id": 1, "resident_id": 1, "gross_amount": 1, "source_info": 1, "auto_logged_by_sync": 1})}
    named = lambda p: num.get((p.get("source_info") or {}).get("invoice_short_id") or "")  # noqa: E731
    cur = {x["id"]: x.get("paycheck_id") for x in lines}
    moves = []
    for _ in range(8):
        held = {cur[x["id"]] for x in lines if cur[x["id"]] in pcs and named(pcs[cur[x["id"]]]) == x["invoice_id"]}
        changed = False
        for x in lines:
            p0 = pcs.get(cur[x["id"]])
            if p0 and named(p0) in (None, x["invoice_id"]) and not p0.get("auto_logged_by_sync"):
                continue
            if not p0 and cur[x["id"]]:
                continue  # linked to an archived / voided paycheck: leave it
            cand = sorted([p for p in pcs.values() if p["resident_id"] == x["resident_id"] and named(p) == x["invoice_id"] and p["id"] not in held
                           and p["id"] != cur[x["id"]] and not p.get("auto_logged_by_sync")],
                          key=lambda p: abs((p.get("gross_amount") or 0) - x["line_pay"]))
            if cand:
                for y in lines:  # whoever held it wrongly lets go
                    if cur[y["id"]] == cand[0]["id"]:
                        cur[y["id"]] = None
                moves.append((x["id"], cur[x["id"]], cand[0]["id"]))
                cur[x["id"]] = cand[0]["id"]
                held.add(cand[0]["id"])
                changed = True
        if not changed:
            break
    if dry:
        return moves
    final = {x["id"]: cur[x["id"]] for x in lines if cur[x["id"]] != x.get("paycheck_id")}
    for lid, new in final.items():
        await db[lc].update_one({"id": lid}, {"$set": {"paycheck_id": new, "paycheck_linked_by": "invoice_pc_sync_relink", "paycheck_linked_at": now()}})
        if new:
            inv_id = next(x["invoice_id"] for x in lines if x["id"] == lid)
            await db[pc].update_one({"id": new}, {"$set": {"invoice_id": inv_id, "invoice_line_id": lid}})
    if final:
        await db.fin_audit_log.insert_one({"id": new_id(), "action": "invoice_paycheck_relink", "at": now(), "by": SYS["name"], "resident_id": rid,
                                           "moves": [{"line_id": k, "was": next(x.get("paycheck_id") for x in lines if x["id"] == k), "now": v} for k, v in final.items()]})
    return list(final.items())


async def drop_orphans(db, rid: str | None = None) -> int:
    """A paycheck this sync auto-logged whose line now has its real paycheck is voided and its ledger rows reversed."""
    lc, pc = C["invoice_lines"], C["paychecks"]
    dead = await db[C["invoices"]].distinct("id", {"status": "voided"})  # a voided invoice takes its auto-logged paycheck with it
    held = set(await db[lc].distinct("paycheck_id", {"paycheck_id": {"$nin": [None, ""]}, "invoice_id": {"$nin": dead}}))
    n = 0
    async for p in db[pc].find({**({"resident_id": rid} if rid else {}), "auto_logged_by_sync": True, "status": "verified", "id": {"$nin": list(held)}}, {"_id": 0}):
        note = ("Invoice voided — its paycheck goes with it" if p.get("invoice_id") in dead
                else "Duplicate — the invoice line was re-linked to its real old-portal paycheck")
        if not (await db[pc].update_one({"id": p["id"], "status": "verified"}, {"$set": {"status": "voided", "voided_by": SYS, "voided_at": now(), "updated_at": now()},
                                                                                "$push": {"history": history_entry(SYS, "verified", "voided", note)}})).modified_count:
            continue
        async for t in db[C["transactions"]].find({"id": {"$in": p.get("ledger_txn_ids") or []}, "voided": {"$ne": True}}, {"_id": 0}):
            row = await post_row(db, SYS, resident_id=t["resident_id"], type="correction", bucket=t["bucket"], amount=t["amount"], direction="credit" if t["direction"] == "debit" else "debit",
                                 description=f"Paycheck voided · {p['pay_period_end']} · {note}", reference_id=p["id"], reference_type="paycheck_correction", reason=note,
                                 original_txn_id=t["id"], void_of=t["id"])
            await db[C["transactions"]].update_one({"id": t["id"]}, {"$set": {"voided": True, "voided_by_txn": row["id"]}})
        n += 1
    return n


async def sync(db, rid: str | None = None, dry: bool = False) -> dict:
    if not dry:
        await relink_by_name(db, rid)
        await drop_orphans(db, rid)
    link, make, review = await _plan(db, rid)
    if dry:
        return {"link": [(ln["resident_id"], inv["invoice_number"], p["id"]) for ln, inv, p in link], "make": [(ln["resident_id"], inv["invoice_number"], ln["line_pay"]) for ln, inv in make],
                "review": [(ln["resident_id"], inv["invoice_number"], ln["line_pay"]) for ln, inv in review]}
    lc, pc = C["invoice_lines"], C["paychecks"]
    for ln, inv, p in link:
        if (await db[lc].update_one({"id": ln["id"], "paycheck_id": ln.get("paycheck_id")}, {"$set": {"paycheck_id": p["id"], "paycheck_linked_by": "invoice_pc_sync", "paycheck_linked_at": now()}})).modified_count:
            await db[pc].update_one({"id": p["id"], "invoice_line_id": {"$in": [None, ""]}}, {"$set": {"invoice_id": inv["id"], "invoice_line_id": ln["id"]}})
    vendors = {v["id"]: v["name"] async for v in db[C["vendors"]].find({}, {"_id": 0, "id": 1, "name": 1})}
    known = set(await db[RESIDENTS].distinct("id", {"id": {"$in": list({ln["resident_id"] for ln, _ in make})}}))
    from .paychecks_owed import default_split  # noqa: PLC0415
    made = []
    for ln, inv in make:
        if ln["resident_id"] not in known:
            continue
        ts, pid, g = now(), new_id(), round(ln["line_pay"], 2)
        if not (await db[lc].update_one({"id": ln["id"], "paycheck_id": ln.get("paycheck_id")}, {"$set": {"paycheck_id": pid, "paycheck_linked_by": "invoice_pc_sync"}})).modified_count:
            continue
        split = default_split(g, ln["resident_id"])  # Safety Floor under $428.57 (35% Rent, 35% PACT Fee, 30% resident); else Rent + PACT Fee, rest Cash in Hand
        vn = vendors.get(inv.get("vendor_id"), "Employer")
        mw = bool(inv.get("ministry"))
        what = (f"Ministry Work from invoice {inv['invoice_number']} · Rent & PACT Fee covered by ministry (no money moves) · net pay is cash disbursed to the resident"
                if mw else f"Auto-logged from labor invoice {inv['invoice_number']} · ledger only, no cash movement")
        await db[pc].insert_one({
            "id": pid, "resident_id": ln["resident_id"], "pay_period_start": inv["period_start"], "pay_period_end": inv["period_end"], "employer": vn,
            "gross_amount": g, "source": "ministry_work" if mw else "employer_paycheck", "split": split, "notes": what,
            "source_info": {"kind": "invoice", "invoice_id": inv["id"], "invoice_short_id": inv["invoice_number"], "line_id": ln["id"],
                            "label": f"Labor invoice {inv['invoice_number']} · work {inv['period_start']} → {inv['period_end']}", "work_start": inv["period_start"], "work_end": inv["period_end"]},
            "invoice_id": inv["id"], "invoice_line_id": ln["id"], "status": "verified", "no_cash": True, "self_reported_at": ts, "self_reported_by": SYS,
            "verified_by": SYS, "verified_at": ts, "engine_recommendation": ENGINE, "created_at": ts, "auto_logged_by_sync": True,
            "history": [history_entry(SYS, None, "verified", what)]})
        ids = []
        for k, amt in split.items():
            if amt > 0:
                note = f" · {MINISTRY_NOTE[k]}" if mw and k in MINISTRY_NOTE else ""
                t = await post_row(db, SYS, resident_id=ln["resident_id"], type=SOURCES["ministry_work" if mw else "employer_paycheck"], bucket=SPLIT_BUCKET[k], amount=amt, direction="credit",
                                   description=f"{vn} · {'PACT fee' if mw and k == 'case_management' else 'net pay' if mw and k == 'checking' else k.replace('_', ' ')}{note} · {inv['period_start']}→{inv['period_end']}", reference_id=pid, reference_type="fin_paychecks")
                ids.append(t["id"])
        await db[pc].update_one({"id": pid}, {"$set": {"ledger_txn_ids": ids}})
        made.append(pid)
    iw = {k: v.isoformat() for k, v in (await invoice_weeks(db, rid)).items() if v}
    q = {"resident_id": rid} if rid else {}
    async for p in db[pc].find({**q, "$or": [{"id": {"$in": list(iw)}}, {"invoice_week": {"$exists": True}}]}, {"_id": 0, "id": 1, "invoice_week": 1}):
        if p.get("invoice_week") != iw.get(p["id"]):
            await db[pc].update_one({"id": p["id"]}, {"$set": {"invoice_week": iw[p["id"]]}} if p["id"] in iw else {"$unset": {"invoice_week": ""}})
    await rest_to_cash(db, rid)
    if link or made:
        await db.fin_audit_log.insert_one({"id": new_id(), "action": "invoice_paycheck_sync", "at": now(), "by": SYS["name"], "linked": len(link), "created": len(made), "resident_id": rid})
    return {"linked": len(link), "created": len(made), "review": len(review)}


PLACED = ("program_fee", "escrow", "savings", "checking", "loan")


async def rest_to_cash(db, rid: str | None = None) -> int:
    """Auto-logged invoice paychecks used to place only Rent + PACT Fee; whatever is left of the gross is the resident's Cash in Hand."""
    q = {"$or": [{"auto_logged_by_sync": True}, {"self_reported_by.name": "System · invoice paycheck auto-log"}], "status": "verified", "archived": {"$ne": True}, "legacy_mirror_id": None, "split_edited_at": None, "rest_to_cash_at": None, **({"resident_id": rid} if rid else {})}
    n = 0
    async for p in db[C["paychecks"]].find(q, {"_id": 0, "id": 1, "resident_id": 1, "gross_amount": 1, "split": 1, "employer": 1, "pay_period_start": 1, "pay_period_end": 1, "ledger_txn_ids": 1}):
        rows = await db[C["transactions"]].find({"reference_id": p["id"], "bucket": {"$in": list(PLACED)}, "excluded_from_balance": {"$ne": True}}, {"_id": 0, "amount": 1, "direction": 1, "created_at": 1}).to_list(100)
        rest = round((p.get("gross_amount") or 0) - sum(t["amount"] if t["direction"] == "credit" else -t["amount"] for t in rows), 2)
        if rest <= 0.004 or not rows:
            continue
        if not (await db[C["paychecks"]].update_one({"id": p["id"], "rest_to_cash_at": None}, {"$set": {"rest_to_cash_at": now()}})).modified_count:
            continue  # another sync already placed it
        t = await post_row(db, SYS, resident_id=p["resident_id"], type=SOURCES["employer_paycheck"], bucket="checking", amount=rest, direction="credit",
                           description=f"{p.get('employer') or 'Employer'} · checking · {p.get('pay_period_start')}→{p.get('pay_period_end')} · rest of the check to Cash in Hand",
                           reference_id=p["id"], reference_type="fin_paychecks", created_at=min(x["created_at"] for x in rows))
        sp = {**(p.get("split") or {}), "checking": round(((p.get("split") or {}).get("checking") or 0) + rest, 2)}
        await db[C["paychecks"]].update_one({"id": p["id"]}, {"$set": {"split": sp}, "$push": {"ledger_txn_ids": t["id"],
                                             "history": history_entry(SYS, "verified", "verified", f"Rest of the check ${rest:,.2f} placed in Cash in Hand")}})
        n += 1
    if n:
        await db.fin_audit_log.insert_one({"id": new_id(), "action": "invoice_paycheck_rest_to_cash", "at": now(), "by": SYS["name"], "paychecks": n, "resident_id": rid})
    return n


async def floor_fix(db, dry: bool = False, rids_only: list | None = None) -> dict:
    """One time (owner): short paychecks from Nov 1 on that were split Rent-then-PACT get the Safety Floor — 35% Rent + 35% PACT
    Fee paid in full, the rest Cash in Hand. Only the differences post (ledger correction); hand-edited splits are left alone."""
    from .cash_ledger import START  # noqa: PLC0415
    from .dues import FLOOR_GROSS  # noqa: PLC0415
    from .paychecks import apply_correction  # noqa: PLC0415
    from .paychecks_owed import default_split  # noqa: PLC0415
    q = {"status": "verified", "archived": {"$ne": True}, "source": "employer_paycheck", "gross_amount": {"$gt": 0, "$lt": FLOOR_GROSS - 0.005},
         "pay_period_end": {"$gte": "2026-10-25"}, "split_edited_at": None, "legacy_import": {"$ne": True}, "legacy_mirror_id": None,
         **({"resident_id": {"$in": rids_only}} if rids_only is not None else {})}
    fixed, rids = [], set()
    async for p in db[C["paychecks"]].find(q, {"_id": 0}):
        sp, g = p.get("split") or {}, p["gross_amount"]
        if p.get("pay_period_end", "") < START and (p.get("invoice_week") or "") < START:
            continue
        f = default_split(g, p["resident_id"])
        if (sp.get("rent") or 0) + (sp.get("case_management") or 0) >= CM + RENT - 0.005:
            continue  # full Rent + PACT Fee was paid: nothing in arrears, leave it
        if abs((sp.get("rent") or 0) - f["rent"]) <= 0.02 and abs((sp.get("case_management") or 0) - f["case_management"]) <= 0.02:
            continue
        rest = round(g - f["rent"] - f["case_management"] - (sp.get("savings") or 0) - (sp.get("loan") or 0) - (sp.get("tithe") or 0), 2)
        if rest < 0:
            continue  # savings / LoC took part of it: leave for staff
        new = {"split": {"tithe": sp.get("tithe") or 0, "rent": f["rent"], "case_management": f["case_management"], "savings": sp.get("savings") or 0, "loan": sp.get("loan") or 0, "checking": rest}}
        fixed.append({"paycheck": p["id"], "resident": p["resident_id"], "gross": g, "was": [sp.get("rent"), sp.get("case_management")], "now": [f["rent"], f["case_management"]]})
        if not dry:
            await apply_correction(db, SYS, p, new, "Safety Floor: short paycheck pays 35% Rent + 35% PACT Fee in full, the rest to Cash in Hand")
            rids.add(p["resident_id"])
    if not dry and rids:
        from .funding import evaluate  # noqa: PLC0415
        for rid in rids:
            await evaluate(db, SYS, rid, "Safety Floor applied to short paychecks")
    return {"fixed": fixed}


async def floor_fix_long(db) -> None:
    """Owner (one time): put Darrin Long's short paychecks on the Safety Floor; staff fix everyone else by hand."""
    key = "floor_fix_long_v1"
    if await db.sys_migrations.find_one({"key": key}):
        return
    await db.sys_migrations.insert_one({"key": key, "started_at": now()})
    rids = await db[RESIDENTS].distinct("id", {"first_name": {"$regex": "^darrin$", "$options": "i"}, "last_name": {"$regex": "^long$", "$options": "i"}})
    out = await floor_fix(db, rids_only=rids) if rids else {"fixed": []}
    await db.sys_migrations.update_one({"key": key}, {"$set": {"done_at": now(), "residents": rids, "fixed": out["fixed"]}})
