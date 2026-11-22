"""Undo an early self-logged paycheck on a week whose employer invoice is still unpaid, and re-link the week to that invoice line.
Preview first; Confirm posts counter-rows only (no ledger row is edited or deleted), reverts typed Rent / CM fixes with new fix
rows, takes the paycheck's statement lines out, and pins the week to the invoice line so it reads Awaiting employer until paid."""
import re
from datetime import date, timedelta
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from pymongo.errors import DuplicateKeyError

from .common import C, actor, derive_balances, new_id, now, post_row, require_super
from .dues import CM, DEFER, FIXES, RENT, _blank, _d, _residents, friday, weeks_for

COLL = "fin_selflog_undo"
NAMES = {"escrow": "Rent", "program_fee": "PACT Fee", "checking": "Cash in Hand", "savings": "Savings", "loan": "Line of Credit", "payroll": "Gross pay", "overhead": "Agency overhead"}
GONE = ("archived", "exited", "discharged")


def pay_week(inv: dict) -> Optional[date]:
    """Week an invoiced paycheck lands in: the Friday right after the work week ends (owner's rule, Nov 2026), unless staff moved it."""
    if inv.get("pay_week_override"):
        return date.fromisoformat(inv["pay_week_override"])
    end = _d(inv.get("period_end")) or _d(inv.get("invoice_date"))
    return friday(end + timedelta(days=1)) if end else None


def split_line(amount: float) -> tuple:
    """(PACT Fee, Rent) an invoice line pays; under the Safety Floor both are 35% and count as paid in full."""
    if 0 < (amount or 0) < CM + RENT - 0.005:  # short: Safety Floor
        from .paychecks_owed import default_split  # noqa: PLC0415
        sp = default_split(amount)
        return sp["case_management"], sp["rent"]
    cm = round(min(amount, CM), 2)
    return cm, round(min(amount - cm, RENT), 2)


async def lines_for(db, rid: Optional[str] = None) -> list:
    """Receivable invoice lines (with their invoice) per resident, voided invoices left out."""
    lines = await db[C["invoice_lines"]].find({"resident_id": rid} if rid else {"resident_id": {"$ne": None}}, {"_id": 0, "id": 1, "invoice_id": 1, "resident_id": 1, "line_pay": 1, "covers_week": 1}).to_list(50000)
    inv = {i["id"]: i async for i in db[C["invoices"]].find({"id": {"$in": list({x["invoice_id"] for x in lines})}, "flow": "receivable", "voided": {"$ne": True}, "status": {"$ne": "voided"}},
                                                              {"_id": 0, "id": 1, "invoice_number": 1, "status": 1, "period_start": 1, "period_end": 1, "invoice_date": 1, "paid_amount": 1, "total_amount": 1, "board_week": 1, "pay_week_override": 1})}
    # a 2-week line split in half: each half lands in its own pay week
    return [{**x, "inv": {**inv[x["invoice_id"]], "pay_week_override": x["covers_week"]} if x.get("covers_week") else inv[x["invoice_id"]]} for x in lines if x["invoice_id"] in inv]


def unpaid(inv: dict) -> bool:
    return inv["status"] != "paid" and not (inv.get("paid_amount") or 0) > 0.004


def match_line(pc: dict, lines: list, week: Optional[date]) -> Optional[dict]:
    """The invoice line a self-logged paycheck belongs to: same pay amount first (closest pay week), else the line paid that week."""
    mine = [x for x in lines if x["resident_id"] == pc["resident_id"]]
    near = lambda x: abs(((pay_week(x["inv"]) or date.max) - (week or date.min)).days) if week else 0  # noqa: E731
    same = sorted((x for x in mine if abs((x.get("line_pay") or 0) - (pc.get("gross_amount") or 0)) < 0.01), key=near)
    if same and (not week or near(same[0]) <= 21):
        return same[0]
    return next((x for x in mine if week and pay_week(x["inv"]) == week), None)


async def pinned(db, rid: Optional[str] = None) -> list:
    return await db[COLL].find({**({"resident_id": rid} if rid else {}), "status": "done"}, {"_id": 0}).to_list(5000)


async def apply_pins(db, paid: dict, rid: Optional[str] = None, extra: Optional[list] = None) -> None:
    """A re-linked week shows only its invoice line: settled once the invoice is paid, Awaiting employer until then."""
    pins = await pinned(db, rid) + list(extra or [])
    if not pins:
        return
    inv = {i["id"]: i async for i in db[C["invoices"]].find({"id": {"$in": [p["invoice_id"] for p in pins]}}, {"_id": 0, "id": 1, "status": 1, "invoice_number": 1, "flow": 1,
                                                                                                             "invoice_date": 1, "total_amount": 1, "paid_amount": 1})}
    for p in pins:
        i = inv.get(p["invoice_id"]) or {}
        done = i.get("status") == "paid"
        cm, rent = split_line(p["line_pay"])
        v = paid.setdefault(p["resident_id"], {}).setdefault(date.fromisoformat(p["week"]), _blank())
        v["rent" if done else "rent_pending"] += rent
        v["cm" if done else "cm_pending"] += cm
        v.update(source=v.get("source") or "invoice", relinked=True)
        v["invoices"] = list(v.get("invoices") or []) + [{"id": i.get("id"), "number": i.get("invoice_number"), "amount": p["line_pay"], "settled": done, "can_mark_paid": i.get("flow") == "receivable" and i.get("status") == "approved",
                            "invoice_date": i.get("invoice_date"), "balance_due": round((i.get("total_amount") or 0) - (i.get("paid_amount") or 0), 2)}]
        v.setdefault("refs", []).append({"kind": "invoice", "id": i.get("id"), "label": f"Labor invoice #{i.get('invoice_number')} · re-linked", "funding": "received" if done else "pending_employer",
                                         "invoice_id": i.get("id"), "rent": rent if done else 0.0, "cm": cm if done else 0.0, "rent_pending": 0.0 if done else rent, "cm_pending": 0.0 if done else cm})


async def week_unpaid_invoice(db, rid: str, wk: str) -> Optional[str]:
    """Invoice number of an unpaid employer invoice line paid in this week (or re-linked to it), else None."""
    w = date.fromisoformat(wk)
    for p in await pinned(db, rid):
        if p["week"] == wk:
            i = await db[C["invoices"]].find_one({"id": p["invoice_id"]}, {"_id": 0, "status": 1, "invoice_number": 1, "paid_amount": 1})
            return i["invoice_number"] if i and unpaid(i) else None
    x = next((x for x in await lines_for(db, rid) if pay_week(x["inv"]) == w and unpaid(x["inv"])), None)
    return x and x["inv"]["invoice_number"]


async def unpaid_line_on(db, rid: str, ppe: str, gross: float) -> Optional[dict]:
    """For an Invoiced resident: the unpaid invoice line a new self-log would duplicate (work period covers it, or same pay)."""
    pin = await db["fin_pay_source_pins"].find_one({"resident_id": rid}, {"_id": 0, "mode": 1})
    if pin and pin.get("mode") == "self_logs":
        return None
    lines = await lines_for(db, rid)
    if not (pin and pin.get("mode") == "invoiced") and not any(unpaid(x["inv"]) for x in lines):
        return None
    pe = _d(ppe)
    for x in lines:
        a, z = _d(x["inv"].get("period_start")), _d(x["inv"].get("period_end"))
        if unpaid(x["inv"]) and ((pe and a and z and a <= pe <= z) or abs((x.get("line_pay") or 0) - (gross or 0)) < 0.01):
            return x
    return None


def _refs(pc: dict) -> set:
    out = {pc["id"][:8].upper()}
    for k in ("source_id", "id"):
        s = str((pc.get("legacy") or {}).get(k) or "")
        if s:
            out.add(s.replace("sa-mirror-", "")[:8].upper())
    if pc.get("statement_ref"):
        out.add(pc["statement_ref"].upper())
    return out


class UndoIn(BaseModel):
    week: str
    paycheck_id: str
    include_moves: Optional[list[str]] = None
    include_fixes: Optional[list[str]] = None
    shortfall: Optional[str] = None  # "loc" leaves a shortfall on the Line of Credit
    note: str = ""


async def plan(db, rid: str, body: UndoIn) -> dict:
    x = next((y for y in await _residents(db) if y["id"] == rid), None)
    if not x:
        raise HTTPException(status_code=404, detail="Resident not found")
    pc = await db[C["paychecks"]].find_one({"id": body.paycheck_id, "resident_id": rid}, {"_id": 0, "history": 0})
    if not pc:
        raise HTTPException(status_code=404, detail="Paycheck not found for this resident")
    done = await db[COLL].find_one({"paycheck_id": pc["id"]}, {"_id": 0, "at": 1, "by": 1, "status": 1})
    if done:
        raise HTTPException(status_code=409, detail=f"Already undone on {str(done.get('at'))[:10]} by {(done.get('by') or {}).get('name') or '—'} — nothing to do")
    if pc["status"] != "verified" or pc.get("archived"):
        raise HTTPException(status_code=409, detail=f"This paycheck is {pc['status']} — only a verified self-logged paycheck can be undone")
    if not hand_logged(pc):
        raise HTTPException(status_code=409, detail="This paycheck came from the employer invoice itself — it isn't a self-log")
    wk = body.week
    from .pc_place import pc_week  # noqa: PLC0415
    if (pc_week(pc) or date.min).isoformat() != wk:
        raise HTTPException(status_code=422, detail="That paycheck isn't counted in this week")
    if await db[DEFER].find_one({"resident_id": rid, "week": wk}):
        raise HTTPException(status_code=409, detail="This week is deferred — deferred weeks are not touched")
    line = match_line(pc, await lines_for(db, rid), date.fromisoformat(wk))
    if not line:
        raise HTTPException(status_code=409, detail="This paycheck isn't on any employer invoice — nothing to re-link")
    inv = line["inv"]
    if not unpaid(inv):
        raise HTTPException(status_code=409, detail=f"Invoice #{inv['invoice_number']} is already {'paid' if inv['status'] == 'paid' else 'partly paid'} — the self-log is backed by real money, not undone")
    if await db[COLL].find_one({"line_id": line["id"], "status": "done"}):
        raise HTTPException(status_code=409, detail=f"Invoice #{inv['invoice_number']}'s line is already re-linked to another week")
    ors = [{"id": {"$in": pc.get("ledger_txn_ids") or []}}, {"reference_id": pc["id"]}]
    if (pc.get("legacy") or {}).get("source_id"):
        ors.append({"legacy.linked_paycheck_id": pc["legacy"]["source_id"]})
    rows = [t for t in await db[C["transactions"]].find({"resident_id": rid, "$or": ors, "excluded_from_balance": {"$ne": True}}, {"_id": 0, "legacy": 0}).sort("created_at", 1).to_list(200)
            if not t.get("voided") and not t.get("void_of")]
    counters = [{"kind": "void_row", "of": t["id"], "bucket": t["bucket"], "direction": "debit" if t["direction"] == "credit" else "credit", "amount": t["amount"],
                 "label": f"Reverse {NAMES.get(t['bucket'], t['bucket'])} {t['direction']} ${t['amount']:,.2f} · {t.get('description') or ''}"[:160]} for t in rows]
    placed = {}
    for t in rows:
        placed[t["bucket"]] = round(placed.get(t["bucket"], 0) + (t["amount"] if t["direction"] == "credit" else -t["amount"]), 2)
    fixes = await db[FIXES].find({"resident_id": rid, "undone": {"$ne": True}}, {"_id": 0, "before": 0, "after": 0}).sort("at", 1).to_list(500)
    typed = [f for f in fixes if f["action"] == "adjust" and f.get("week") == wk and f.get("field") in ("rent_paid", "cm_paid")]
    txn = {t["id"]: t async for t in db[C["transactions"]].find({"id": {"$in": [i for f in fixes for i in f.get("txn_ids") or []]}}, {"_id": 0, "legacy": 0})}
    reverts = [{"kind": "revert_fix", "fix_id": f["id"], "field": f["field"], "delta": f.get("delta"), "by": (f.get("by") or {}).get("name"), "at": f["at"], "note": f.get("note"),
                "included": (f["id"] in body.include_fixes) if body.include_fixes is not None else (f.get("delta") or 0) > 0,
                "warn": None if (f.get("delta") or 0) > 0 else f"This fix lowered an over-count — reverting it adds ${abs(f.get('delta') or 0):,.2f} back that never came in",
                "rows": [txn[i] for i in f.get("txn_ids") or [] if i in txn and not txn[i].get("voided")]} for f in typed]
    moves = []
    for f in fixes:
        if f["action"] == "bucket" and f.get("week", "") >= wk and f.get("from_bucket") in ("checking", "savings"):
            funded = round(max(min(f["amount"], placed.get(f["from_bucket"], 0)), 0), 2)
            inc = (f["id"] in body.include_moves) if body.include_moves is not None else funded > 0
            back = funded if 0 < funded < f["amount"] else f["amount"]
            moves.append({"kind": "move", "fix_id": f["id"], "week": f["week"], "from": f["from_bucket"], "to": f["to_bucket"], "amount": f["amount"], "note": f.get("note"), "funded": funded, "reverse_amount": back,
                          "funded_text": (f"${funded:,.2f} of it came from this paycheck — reverses only that ${back:,.2f}" if 0 < funded < f["amount"] else "All of it came from this paycheck" if funded
                                          else "Not funded by this paycheck (it put nothing in " + NAMES[f["from_bucket"]] + ")"),
                          "included": inc, "rows": [{**txn[i], "amount": back} for i in f.get("txn_ids") or [] if i in txn and not txn[i].get("voided")]})
    stmts = []
    refs = _refs(pc)
    own = await db[C["paychecks"]].find_one({"id": (await db[C["invoice_lines"]].find_one({"id": line["id"]}, {"_id": 0, "paycheck_id": 1}) or {}).get("paycheck_id") or "-"}, {"_id": 0, "history": 0})
    own_refs = _refs(own) if own and own["resident_id"] == rid else set()
    refs |= own_refs
    async for st in db["fin_statements"].find({"status": "ready", "archived": {"$ne": True}}, {"_id": 0, "id": 1, "header": 1, "lines": 1}):
        for ln in st["lines"]:
            if ln.get("kind") in ("rent", "cm") and not ln.get("removed") and (ln.get("reference") or "").upper() in refs:
                stmts.append({"statement_id": st["id"], "month": st["header"]["month"], "n": ln["n"], "kind": ln["kind"], "amount": ln["amount"], "date": ln.get("date_moved") or ln.get("date_earned"), "reference": ln.get("reference"),
                              "why": "the invoice line's own paycheck — the re-link counts it instead" if (ln.get("reference") or "").upper() in own_refs else "this self-log"})
    delta = {}
    for c in counters + [dict(r_, direction="debit" if r_["direction"] == "credit" else "credit") for f in reverts + moves if f["included"] for r_ in f["rows"]]:
        if c.get("excluded_from_balance"):
            continue
        delta[c["bucket"]] = round(delta.get(c["bucket"], 0) + (c["amount"] if c["direction"] == "credit" else -c["amount"]), 2)
    bal = dict(await derive_balances(rid, db))
    after = {b: round(bal.get(b, 0) + delta.get(b, 0), 2) for b in ("escrow", "program_fee", "checking", "savings", "loan")}
    short = {b: round(max(-after[b], 0) - max(-bal.get(b, 0), 0), 2) for b in ("checking", "savings")}
    short = {b: a for b, a in short.items() if a > 0.004}  # only what this undo pushes below $0
    gone = x["status"] in GONE
    if short and body.shortfall == "loc" and gone:
        raise HTTPException(status_code=409, detail="This resident has left the program — no new Line of Credit charge. Cancel instead")
    loc_rows = [{"resident_id": rid, "amount": a, "direction": "debit", "created_at": now()} for a in short.values()] if short and body.shortfall == "loc" else []
    if loc_rows:
        for b, a in short.items():
            after[b] = round(after[b] + a, 2)
        after["loan"] = round(after["loan"] - sum(short.values()), 2)
    pin = {"resident_id": rid, "week": wk, "invoice_id": inv["id"], "line_id": line["id"], "line_pay": round(line.get("line_pay") or 0, 2)}
    b0 = await weeks_for(db, rid)
    b1 = await weeks_for(db, rid, sim={"pins": [pin], "skip_fixes": [f["fix_id"] for f in reverts + moves if f["included"] and (f["kind"] == "revert_fix" or f["reverse_amount"] >= f["amount"])], "loan_rows": loc_rows})
    after["loan"] = round(after["loan"] - (b1["line_of_credit"] - b0["line_of_credit"]), 2)
    row = lambda b: next(({k: r_.get(k) for k in ("rent_paid", "rent_pending", "cm_paid", "cm_pending", "rent_balance", "cm_balance", "loc_balance")} for r_ in b["weeks_detail"] if r_["week_ending"] == wk), None)  # noqa: E731
    cm, rent = split_line(pin["line_pay"])
    return {"resident": x, "paycheck": pc, "invoice": {"id": inv["id"], "number": inv["invoice_number"], "status": inv["status"], "line_id": line["id"], "line_pay": pin["line_pay"],
                                                        "period_start": inv.get("period_start"), "period_end": inv.get("period_end"), "rent_pending": rent, "cm_pending": cm},
            "pin": pin, "counters": counters, "reverts": reverts, "moves": moves, "statement_lines": stmts, "shortfall": short, "shortfall_choice": body.shortfall,
            "needs_choice": bool(short) and body.shortfall != "loc", "left_program": gone, "loc_rows": loc_rows,
            "balances": {k: {"label": NAMES[k], "before": round(bal.get(k, 0), 2), "after": after[k]} for k in ("escrow", "program_fee", "checking", "savings", "loan")},
            "line_of_credit": {"before": b0["line_of_credit"], "after": b1["line_of_credit"]}, "week_before": row(b0), "week_after": row(b1)}


def _view(p: dict) -> dict:
    strip = lambda rows: [{k: v for k, v in r_.items() if k in ("id", "bucket", "direction", "amount", "description")} for r_ in rows]  # noqa: E731
    return {"preview": True, "week": p["pin"]["week"], "resident": p["resident"]["name"], "paycheck": {k: p["paycheck"].get(k) for k in ("id", "gross_amount", "employer", "pay_period_end", "split")},
            "invoice": p["invoice"], "counters": p["counters"], "reverts": [{**r_, "rows": strip(r_["rows"])} for r_ in p["reverts"]],
            "moves": [{**m, "rows": strip(m["rows"])} for m in p["moves"]], "statement_lines": p["statement_lines"], "shortfall": p["shortfall"], "needs_choice": p["needs_choice"],
            "left_program": p["left_program"], "balances": p["balances"], "line_of_credit": p["line_of_credit"], "week_before": p["week_before"], "week_after": p["week_after"]}


async def _audit(db, who, rid, wk, step, note, **extra):
    await db.fin_audit_log.insert_one({"id": new_id(), "action": f"selflog_undo.{step}", "by": who, "at": now(), "resident_id": rid, "week": wk, "reason": note, **extra})


async def run(db, user: dict, rid: str, body: UndoIn) -> dict:
    note = body.note.strip()
    if len(re.findall(r"[A-Za-z]", note)) < 5:
        raise HTTPException(status_code=422, detail="Write a reason of at least 5 letters")
    p = await plan(db, rid, body)
    if p["needs_choice"]:
        raise HTTPException(status_code=409, detail="Reversing would push " + " and ".join(f"{NAMES[b]} ${a:,.2f} below $0" for b, a in p["shortfall"].items()) + " — choose Leave it on Line of Credit, or cancel")
    who, wk, uid, pc = actor(user), p["pin"]["week"], new_id(), p["paycheck"]
    try:
        await db[COLL].insert_one({"id": uid, "status": "running", **p["pin"], "paycheck_id": pc["id"], "by": who, "at": now(), "note": note})
    except DuplicateKeyError:
        raise HTTPException(status_code=409, detail="Already undone — nothing to do") from None
    claim = await db[C["paychecks"]].update_one({"id": pc["id"], "status": "verified"}, {"$set": {"status": "voided", "voided_by": who, "voided_at": now(), "void_reason": f"Early self-log undone · {note}",
                                                                                              "relinked_invoice_id": p["invoice"]["id"], "relinked_line_id": p["invoice"]["line_id"]},
                                                                                     "$push": {"history": {"at": now(), "by": who, "from": "verified", "to": "voided", "note": f"Early self-log undone · re-linked to invoice #{p['invoice']['number']} · {note}"}}})
    if not claim.modified_count:
        await db[COLL].delete_one({"id": uid})
        raise HTTPException(status_code=409, detail="Paycheck changed — reload and try again")
    await _audit(db, who, rid, wk, "void_paycheck", note, paycheck_id=pc["id"], amount=pc.get("gross_amount"), invoice_id=p["invoice"]["id"])
    posted = []

    async def counter(t: dict, desc: str):
        full = await db[C["transactions"]].find_one({"id": t["id"]}, {"_id": 0, "amount": 1})
        part = t["amount"] < full["amount"] - 0.004
        row = await post_row(db, user, resident_id=rid, type="correction", bucket=t["bucket"], amount=t["amount"], direction="credit" if t["direction"] == "debit" else "debit",
                             description=desc, reference_id=uid, reference_type="selflog_undo", reason=note, original_txn_id=t["id"], dues_week=wk, **({} if part else {"void_of": t["id"]}))
        if not part:
            await db[C["transactions"]].update_one({"id": t["id"]}, {"$set": {"voided": True, "voided_by_txn": row["id"]}})
        posted.append(row["id"])
        return row

    for c in p["counters"]:
        t = await db[C["transactions"]].find_one({"id": c["of"]}, {"_id": 0})
        await counter(t, f"Early self-log undone · {pc.get('pay_period_end')} · {note}")
        await _audit(db, who, rid, wk, "reverse_row", note, txn_id=c["of"], bucket=c["bucket"], amount=c["amount"])
    for kind, items in (("revert_fix", [f for f in p["reverts"] if f["included"]]), ("revert_move", [m for m in p["moves"] if m["included"]])):
        for f in items:
            ids = [(await counter(t, f"Revert {'typed fix' if kind == 'revert_fix' else 'money move'} {f['fix_id'][:8]} · early self-log undone · {note}"))["id"] for t in f["rows"]]
            fid = new_id()
            await db[FIXES].insert_one({"id": fid, "resident_id": rid, "action": "revert", "reverts": f["fix_id"], "week": f.get("week") or wk, "note": note, "by": who, "at": now(), "txn_ids": ids,
                                        "what": (f"Reverted typed {f['field'].replace('_', ' ')} by {f.get('by') or '—'}" if kind == 'revert_fix' else f"Reversed ${f['reverse_amount']:,.2f} of the ${f['amount']:,.2f} move {NAMES[f['from']]} → {NAMES[f['to']]}"), "via": "selflog_undo", "undo_id": uid})
            if kind == "revert_fix" or f["reverse_amount"] >= f["amount"]:
                await db[FIXES].update_one({"id": f["fix_id"]}, {"$set": {"undone": True, "undone_by_fix": fid, "undone_at": now()}})
            else:
                await db[FIXES].update_one({"id": f["fix_id"]}, {"$set": {"partly_reversed": round(f["reverse_amount"], 2), "partly_reversed_by_fix": fid}})
            await _audit(db, who, rid, wk, kind, note, fix_id=f["fix_id"], txn_ids=ids)
    for b, a in (p["shortfall"].items() if p["loc_rows"] else []):
        for bucket, d in (("loan", "debit"), (b, "credit")):
            row = await post_row(db, user, resident_id=rid, type="loan_taken" if bucket == "loan" else "transfer", bucket=bucket, amount=a, direction=d,
                                 description=f"Shortfall from undoing early self-log · {NAMES[b]} → Line of Credit · {note}", reference_id=uid, reference_type="selflog_undo", reason=note, dues_week=wk)
            posted.append(row["id"])
        await _audit(db, who, rid, wk, "shortfall_to_loc", note, bucket=b, amount=a)
    by_st = {}
    for s in p["statement_lines"]:
        by_st.setdefault(s["statement_id"], set()).add(s["n"])
    for sid, ns in by_st.items():
        st = await db["fin_statements"].find_one({"id": sid}, {"_id": 0, "lines": 1})
        mark = {"at": now(), "by": who, "reason": f"Early self-log undone · {note}", "via": "selflog_undo"}
        for ln in st["lines"]:
            if ln["n"] in ns:
                ln["removed"] = mark
        await db["fin_statements"].update_one({"id": sid}, {"$set": {"lines": st["lines"]}, "$push": {"log": {"action": "remove_lines", "lines": sorted(ns), "note": note, "by": who, "at": now(), "via": "selflog_undo"}}})
        await _audit(db, who, rid, wk, "statement_lines", note, statement_id=sid, lines=sorted(ns))
    await db[COLL].update_one({"id": uid}, {"$set": {"own_lines_fixed": True, "status": "done", "txn_ids": posted, "done_at": now(), "preview": {k: v for k, v in _view(p).items() if k not in ("counters",)}}})
    await _audit(db, who, rid, wk, "relink", note, invoice_id=p["invoice"]["id"], line_id=p["invoice"]["line_id"], rent_pending=p["invoice"]["rent_pending"], cm_pending=p["invoice"]["cm_pending"])
    from .funding import evaluate  # noqa: PLC0415
    await evaluate(db, user, rid, "early self-log undone")
    from problems import _count  # noqa: PLC0415
    _count.clear()
    return {"ok": True, "id": uid, "posted": len(posted), "board": await weeks_for(db, rid, sync=True)}


def hand_logged(pc: dict) -> bool:
    """A self-log is only a paycheck someone typed in by hand — never one made by invoice processing or a statement import."""
    return not (pc.get("invoice_id") or (pc.get("source_info") or {}).get("kind") == "invoice" or pc.get("statement_id") or pc.get("invoice_line_id"))


async def candidates(db) -> list:
    """Every verified self-logged paycheck sitting on an unpaid employer invoice line (not undone yet)."""
    lines = await lines_for(db)
    done = set(await db[COLL].distinct("paycheck_id"))
    used = set(await db[COLL].distinct("line_id", {"status": "done"}))
    res = {r["id"]: r async for r in db["re_residents"].find({"status": {"$nin": list(GONE)}}, {"_id": 0, "id": 1})}
    from .pc_place import pc_week  # noqa: PLC0415
    out = []
    async for pc in db[C["paychecks"]].find({"status": "verified", "archived": {"$ne": True}, "invoice_id": None, "resident_id": {"$in": list(res)}}, {"_id": 0, "history": 0, "legacy": 0}):
        if pc["id"] in done or pc.get("invoice_pending") or not hand_logged(pc):
            continue
        w = pc_week(pc)
        line = match_line(pc, lines, w)
        if w and line and unpaid(line["inv"]) and line["id"] not in used:
            used.add(line["id"])
            out.append({"paycheck": pc, "week": w.isoformat(), "invoice": line["inv"], "line": line, "exact": abs((line.get("line_pay") or 0) - (pc.get("gross_amount") or 0)) < 0.01})
    return out


def build(db, get_user) -> APIRouter:
    r = APIRouter(prefix="/fin/flow/dues", tags=["finance-flow"])

    @r.post("/{rid}/undo-selflog/preview")
    async def preview(rid: str, body: UndoIn, user=Depends(get_user)):
        require_super(user, "undo an early self-log")
        return _view(await plan(db, rid, body))

    @r.post("/{rid}/undo-selflog")
    async def confirm(rid: str, body: UndoIn, user=Depends(get_user)):
        require_super(user, "undo an early self-log")
        return await run(db, user, rid, body)

    @r.post("/undo-selflog/repair")
    async def repair(user=Depends(get_user)):
        require_super(user, "repair re-linked weeks")
        return {"repaired": await repair_own_lines(db, user)}

    @r.get("/{rid}/undo-selflog/options")
    async def options(rid: str, week: str, user=Depends(get_user)):
        require_super(user, "undo an early self-log")
        return {"paychecks": [{"paycheck_id": c["paycheck"]["id"], "gross": c["paycheck"].get("gross_amount"), "invoice": c["invoice"]["invoice_number"]}
                              for c in await candidates(db) if c["paycheck"]["resident_id"] == rid and c["week"] == week]}

    return r


async def repair_own_lines(db, user: dict) -> list:
    """Undos done before the re-link became additive: take out the invoice line's own paycheck statement lines (once)."""
    out = []
    for u in await db[COLL].find({"status": "done", "own_lines_fixed": {"$ne": True}}, {"_id": 0}).to_list(500):
        lp = (await db[C["invoice_lines"]].find_one({"id": u["line_id"]}, {"_id": 0, "paycheck_id": 1}) or {}).get("paycheck_id")
        own = lp and await db[C["paychecks"]].find_one({"id": lp, "resident_id": u["resident_id"]}, {"_id": 0, "history": 0})
        refs, n = _refs(own) if own else set(), []
        async for st in db["fin_statements"].find({"status": "ready", "archived": {"$ne": True}}, {"_id": 0, "id": 1, "lines": 1}):
            ns = {ln["n"] for ln in st["lines"] if ln.get("kind") in ("rent", "cm") and not ln.get("removed") and (ln.get("reference") or "").upper() in refs}
            if ns:
                mark = {"at": now(), "by": actor(user), "reason": "Re-linked invoice line's own paycheck — counted by the re-link", "via": "selflog_undo"}
                for ln in st["lines"]:
                    if ln["n"] in ns:
                        ln["removed"] = mark
                await db["fin_statements"].update_one({"id": st["id"]}, {"$set": {"lines": st["lines"]}, "$push": {"log": {"action": "remove_lines", "lines": sorted(ns), "note": mark["reason"], "by": actor(user), "at": now(), "via": "selflog_undo"}}})
                await _audit(db, actor(user), u["resident_id"], u["week"], "statement_lines", mark["reason"], statement_id=st["id"], lines=sorted(ns), undo_id=u["id"])
                n += sorted(ns)
        await db[COLL].update_one({"id": u["id"]}, {"$set": {"own_lines_fixed": True}})
        out.append({"undo_id": u["id"], "resident_id": u["resident_id"], "week": u["week"], "lines": n})
    return out


async def startup(db) -> None:
    await db[COLL].create_index("paycheck_id", unique=True)
