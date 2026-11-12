"""Old-portal mirror: upload a resident's old-portal 'Invoice-Driven Ledger' PDF, compare it Friday by Friday with the new
portal, and make every week up to a chosen switch-over date match it. Paychecks are re-placed on the old Friday with the old
split, duplicates are voided, missing ones are logged; the week board shows the old figures exactly. Undo reverses it all."""
import io
import re
from collections import defaultdict
from datetime import date
from typing import Optional

from fastapi import APIRouter, Depends, File, HTTPException, UploadFile
from pydantic import BaseModel

from .common import C, RESIDENTS, actor, history_entry, new_id, now, post_row

COLL = "fin_legacy_mirrors"
MON = {m: i + 1 for i, m in enumerate(("JAN", "FEB", "MAR", "APR", "MAY", "JUN", "JUL", "AUG", "SEP", "OCT", "NOV", "DEC"))}
FRI = re.compile(r"^FRI,\s+([A-Z]{3})\s+(\d{1,2}),\s+(\d{4})\s+\d{4}-W\d{2}(.*)$")
INV = re.compile(r"^(\d+)\s+([0-9A-Z]{6,12})\b(.*)$")
MONEY = re.compile(r"^-?\$[\d,]+\.\d{2}$")
HOURS = re.compile(r"^\d+(\.\d+)?(\s*\(\+[\d.]+ OT\))?$")
SKIP = {"PROJECTED", "PORTAL", "ALLOCATION]", "[PORTAL", "FRIDAY · EMPLOYER", "HOURS", "RATE", "GROSS", "CM", "RENT", "SAVINGS · LOAN", "NET CASH", "OVERRIDE]", "[SA"}
TOTALS = ("GROSS", "CM SETTLED", "RENT SETTLED", "RES CASH", "SAVINGS BUCKET", "LOAN ACCRUAL")
TARGET = {"program_fee": "cm", "escrow": "rent", "savings": "savings", "checking": "cash", "loan": None}
FIX_REFS = ("dues_week_adjust", "dues_week_bucket")  # staff 'Fix this week' / week-card typed corrections: the old portal replaces them
RENT, CM = 175.0, 125.0


def _num(s: str) -> float:
    return 0.0 if s == "—" else round(float(s.replace("$", "").replace(",", "")), 2)


def _tok(s: str) -> bool:
    return s == "—" or bool(MONEY.match(s))


def parse_text(text: str) -> dict:
    lines = [x.strip() for x in text.splitlines() if x.strip()]
    first = next((i for i, x in enumerate(lines) if FRI.match(x)), len(lines))
    head = lines[:first]
    totals = {k: _num(head[i + 1]) for i, k in enumerate(head[:-1]) if k in TOTALS and MONEY.match(head[i + 1])}
    name = head[1] if len(head) > 1 and "EXCHANGE ALLIANCE" in head[0].upper() else None
    gen = re.search(r"generated (\d{4}-\d{2}-\d{2})", " ".join(head))
    totals["generated"] = gen.group(1) if gen else None
    weeks, cur, sub = [], None, None
    for x in lines[first:]:
        if x.startswith("LEGEND"):
            break
        m = FRI.match(x)
        if m:
            cur = {"week": date(int(m.group(3)), MON[m.group(1)], int(m.group(2))).isoformat(), "tags": m.group(4), "summary": [], "invoices": []}
            weeks.append(cur)
            sub = None
            continue
        if cur is None:
            continue
        mi = INV.match(x)
        if mi and not _tok(x) and not HOURS.match(x):
            sub = {"number": mi.group(2), "pending": "PENDING" in mi.group(3).upper(), "employer": None, "hours": None, "tokens": []}
            cur["invoices"].append(sub)
            continue
        if x in SKIP or x.startswith("$") and x.endswith("/hr"):
            continue
        if x.startswith("[") or x.endswith("]"):
            cur["tags"] += " " + x
            continue
        if _tok(x):
            (sub["tokens"] if sub else cur["summary"]).append(_num(x))
        elif sub and not sub["employer"]:
            sub["employer"] = x
        elif sub and HOURS.match(x):
            sub["hours"] = x
    out = []
    for w in weeks:
        tags = w["tags"].upper()
        status = "arrears" if "ARREARS" in tags else "awaiting" if "AWAITING" in tags else "settled"
        invs = []
        for s in w["invoices"]:
            t = (s["tokens"] + [0.0] * 5)[:5]
            invs.append({"number": s["number"], "employer": s["employer"], "hours": s["hours"], "gross": t[0], "cm": t[1], "rent": t[2], "savings": t[3], "cash": t[4],
                         "pending": s["pending"] or status == "awaiting"})
        sm = ([0.0] * 5 + w["summary"])[-5:]
        out.append({"week": w["week"], "status": status, "invoices": invs, "gross": round(sum(i["gross"] for i in invs), 2) if invs else max(sm[0], 0.0),
                    "cm": round(sum(i["cm"] for i in invs), 2), "rent": round(sum(i["rent"] for i in invs), 2),
                    "savings": round(sum(i["savings"] for i in invs), 2), "cash": round(sum(i["cash"] for i in invs), 2),
                    "pending": bool(invs) and all(i["pending"] for i in invs)})
    out.sort(key=lambda w: w["week"])
    return {"resident_name": name, "totals": totals, "weeks": out}


def parse_pdf(data: bytes) -> dict:
    from pypdf import PdfReader  # noqa: PLC0415
    try:
        text = "\n".join(p.extract_text() or "" for p in PdfReader(io.BytesIO(data)).pages)
    except Exception:  # noqa: BLE001
        raise HTTPException(status_code=422, detail="Couldn't read that PDF")
    out = parse_text(text)
    if not out["weeks"]:
        raise HTTPException(status_code=422, detail="No Friday weeks found — upload the old portal's Invoice-Driven Ledger PDF for this resident")
    return out


def allowed(user: dict) -> bool:
    from sch_engine.comm import is_pmc  # noqa: PLC0415
    return user.get("role") == "super_admin" or "pmc" in (user.get("staff_permissions") or []) or is_pmc(user)


def _need(user: dict) -> None:
    if not allowed(user):
        raise HTTPException(status_code=403, detail="Only a super admin or PMC can sync a resident with the old portal")


async def frozen(db, rid: Optional[str] = None) -> dict:
    """resident -> switch-over date for active syncs; the duplicate-paycheck checker leaves those weeks alone."""
    return {m["resident_id"]: m["cutover"] async for m in db[COLL].find({**({"resident_id": rid} if rid else {}), "active": True}, {"_id": 0, "resident_id": 1, "cutover": 1})}


# ---------- board overlay ----------

async def apply_mirror(db, out: dict, rid: Optional[str] = None) -> None:
    """Last step on every week board: weeks up to a resident's switch-over show exactly what the old portal showed."""
    from .dues import _blank  # noqa: PLC0415
    async for m in db[COLL].find({**({"resident_id": rid} if rid else {}), "active": True}, {"_id": 0, "resident_id": 1, "cutover": 1, "weeks": 1, "id": 1, "by": 1, "at": 1, "filename": 1}):
        cut = date.fromisoformat(m["cutover"])
        mine = out.setdefault(m["resident_id"], {})
        for w in [w for w in list(mine) if w <= cut and w.isoformat() not in m["weeks"]]:
            mine[w] = _blank()
        for wk, x in m["weeks"].items():
            pend = x.get("pending")
            v = {**_blank(), "rent": 0.0 if pend else x["rent"], "cm": 0.0 if pend else x["cm"], "rent_pending": x["rent"] if pend else 0.0, "cm_pending": x["cm"] if pend else 0.0,
                 "gross": x["gross"], "source": "old_portal" if x["gross"] else None, "awaiting": bool(pend),
                 "invoices": [{"id": None, "number": i["number"], "amount": i["gross"], "settled": not i.get("pending")} for i in x.get("invoices") or []]}
            v["lock"] = {"id": m["id"], "old_portal": True, "note": f"Old portal · {m.get('filename') or 'ledger PDF'}", "by": m.get("by"), "at": m.get("at"),
                         "values": {"paycheck_logged": x["gross"], "cash_in_hand": x["cash"], "savings_week": x["savings"], "rent_due": RENT, "cm_due": CM}}
            mine[date.fromisoformat(wk)] = v


# ---------- plan ----------

async def _rows(db, p: dict) -> list:
    from .pc_truth import _rows_q  # noqa: PLC0415
    return await db[C["transactions"]].find({**_rows_q(p), "excluded_from_balance": {"$ne": True}}, {"_id": 0}).sort("created_at", 1).to_list(2000)


def _net(rows: list) -> dict:
    out = defaultdict(float)
    for t in rows:
        out[t["bucket"]] += t["amount"] if t["direction"] == "credit" else -t["amount"]
    return {k: round(v, 2) for k, v in out.items()}


def _target(r: dict) -> dict:
    t = {"cm": r["cm"], "rent": r["rent"], "savings": r["savings"], "cash": r["cash"]}
    t["cash"] = round(t["cash"] + r["gross"] - sum(t.values()), 2)  # anything the old split doesn't place stays as Cash in Hand
    return {b: (t[k] if k else 0.0) for b, k in TARGET.items()}


async def plan(db, rid: str, weeks: list, cutover: date) -> dict:
    from .pc_place import pc_week  # noqa: PLC0415
    from .dues import weeks_for  # noqa: PLC0415
    old = [w for w in weeks if date.fromisoformat(w["week"]) <= cutover]
    rows = [{**i, "week": w["week"]} for w in old for i in w["invoices"] if i["gross"] > 0]
    pcs = [p async for p in db[C["paychecks"]].find({"resident_id": rid, "status": "verified"}, {"_id": 0, "history": 0})]
    pcs = [p for p in pcs if (pc_week(p) or date.max) <= cutover]
    live = [p for p in pcs if not p.get("archived")]
    hidden = [p for p in pcs if p.get("archived") and (p.get("superseded") or {}).get("auto")]
    lines = await db[C["invoice_lines"]].find({"resident_id": rid}, {"_id": 0, "id": 1, "invoice_id": 1, "paycheck_id": 1}).to_list(5000)
    nums = {i["id"]: i["invoice_number"] async for i in db[C["invoices"]].find({"id": {"$in": list({x["invoice_id"] for x in lines} | {p.get("invoice_id") for p in pcs if p.get("invoice_id")})}},
                                                                                {"_id": 0, "id": 1, "invoice_number": 1})}
    linked = {x["paycheck_id"]: nums.get(x["invoice_id"]) for x in lines if x.get("paycheck_id")}

    def number(p):
        return linked.get(p["id"]) or (p.get("source_info") or {}).get("invoice_short_id") or nums.get(p.get("invoice_id"))

    match, used = {}, set()
    for i, r in enumerate(rows):  # 1: same invoice number (the invoice-linked paycheck first)
        c = sorted([p for p in live if p["id"] not in used and number(p) == r["number"]], key=lambda p: (p["id"] not in linked, abs((p.get("gross_amount") or 0) - r["gross"])))
        if c:
            match[i] = c[0]
            used.add(c[0]["id"])
    for i, r in enumerate(rows):  # 2: same gross within 4 weeks
        if i in match:
            continue
        wk = date.fromisoformat(r["week"])
        c = sorted([p for p in live if p["id"] not in used and abs((p.get("gross_amount") or 0) - r["gross"]) < 0.01 and abs(((pc_week(p) or wk) - wk).days) <= 28],
                   key=lambda p: abs(((pc_week(p) or wk) - wk).days))
        if c:
            match[i] = c[0]
            used.add(c[0]["id"])
    steps = []
    for i, r in enumerate(rows):
        tgt = _target(r)
        p = match.get(i)
        if not p:
            steps.append({"action": "create", "week": r["week"], "invoice": r["number"], "employer": r["employer"], "gross": r["gross"], "target": tgt, "row": r})
            continue
        net = _net(await _rows(db, p))
        delta = {b: round(tgt[b] - net.get(b, 0.0), 2) for b in TARGET if abs(tgt[b] - net.get(b, 0.0)) >= 0.005}
        fw = pc_week(p)
        steps.append({"action": "match", "paycheck_id": p["id"], "week": r["week"], "from_week": fw.isoformat() if fw else None, "invoice": r["number"], "employer": p.get("employer") or r["employer"],
                      "gross": p.get("gross_amount"), "old_gross": r["gross"], "target": tgt, "delta": delta, "row": r})
    for p in live:
        if p["id"] in used:
            continue
        fw = pc_week(p)
        base = {"paycheck_id": p["id"], "from_week": fw.isoformat() if fw else None, "employer": p.get("employer"), "gross": p.get("gross_amount"), "invoice": number(p)}
        if p["id"] in linked:
            steps.append({"action": "leave", **base, "why": "Tied to an employer invoice line the old portal doesn't show — left as is; check it in Invoice Paychecks"})
        else:
            steps.append({"action": "void", **base, "why": "Not on the old portal for any week (duplicate or wrong week)"})
    for p in hidden:
        if p["id"] not in linked:
            fw = pc_week(p)
            steps.append({"action": "retire", "paycheck_id": p["id"], "from_week": fw.isoformat() if fw else None, "employer": p.get("employer"), "gross": p.get("gross_amount"), "invoice": number(p),
                          "why": "Already set aside as a duplicate — closed so it can't come back"})
    fixes = await db[C["transactions"]].find({"resident_id": rid, "reference_type": {"$in": list(FIX_REFS)}, "dues_week": {"$lte": cutover.isoformat()}, "voided": {"$ne": True},
                                              "void_of": None, "excluded_from_balance": {"$ne": True}}, {"_id": 0}).sort("created_at", 1).to_list(2000)
    for t in fixes:
        steps.append({"action": "unfix", "txn_id": t["id"], "week": t["dues_week"], "bucket": t["bucket"], "amount": t["amount"], "direction": t["direction"], "why": (t.get("description") or "")[:120]})
    from .box_truth import paycheck_boxes  # noqa: PLC0415
    bal = await paycheck_boxes(db, rid)  # same numbers as the resident's balance tiles
    proj = {b: bal.get(b, 0.0) for b in ("checking", "savings", "escrow", "program_fee")}
    sk = {"checking": "checking", "savings": "savings", "escrow": "rent", "program_fee": "case_management"}
    for s in steps:
        if s["action"] == "match":
            sp = (await db[C["paychecks"]].find_one({"id": s["paycheck_id"]}, {"_id": 0, "split": 1}) or {}).get("split") or {}
            for b in proj:
                proj[b] += s["target"][b] - (sp.get(sk[b]) or 0) + (-(sp.get("tithe") or 0) if b == "checking" else 0)
        elif s["action"] == "create":
            for b in proj:
                proj[b] += s["target"].get(b, 0.0)
        elif s["action"] == "void":
            sp = (await db[C["paychecks"]].find_one({"id": s["paycheck_id"]}, {"_id": 0, "split": 1}) or {}).get("split") or {}
            for b in proj:
                proj[b] -= sp.get(sk[b]) or 0
    board = await weeks_for(db, rid)
    now_w = {w["week_ending"]: w for w in board["weeks_detail"]}
    oldw = {w["week"]: w for w in old}
    diff = []
    for wk in sorted(set(oldw) | {k for k in now_w if date.fromisoformat(k) <= cutover}):
        o, n = oldw.get(wk), now_w.get(wk) or {}
        a = {k: (o or {}).get(k, 0.0) for k in ("gross", "cm", "rent", "savings", "cash")}
        b = {"gross": n.get("paycheck_logged", 0.0), "cm": round((n.get("cm_paid") or 0) + (n.get("cm_pending") or 0), 2), "rent": round((n.get("rent_paid") or 0) + (n.get("rent_pending") or 0), 2),
             "savings": n.get("savings_week", 0.0), "cash": n.get("cash_in_hand", 0.0)}
        diff.append({"week": wk, "old": {**a, "status": (o or {}).get("status", "not on old portal"), "invoices": [i["number"] for i in (o or {}).get("invoices", [])]},
                     "new": {**b, "loc_owed": n.get("loc_owed", 0.0), "invoices": [i.get("number") for i in n.get("invoices") or []]},
                     "differs": any(abs((a[k] or 0) - (b[k] or 0)) >= 0.005 for k in a)})
    return {"cutover": cutover.isoformat(), "weeks": diff, "steps": steps, "differing": sum(1 for d in diff if d["differs"]),
            "warnings": [{"week": d["week"], "invoices": d["new"]["invoices"]} for d in diff if not d["old"]["gross"] and (d["new"]["gross"] or d["new"]["invoices"])],
            "counts": {k: sum(1 for s in steps if s["action"] == k) for k in ("match", "create", "void", "retire", "leave", "unfix")},
            "line_of_credit_now": bal.get("line_of_credit"), "balances_now": {b: bal.get(b, 0.0) for b in proj}, "balances_after": {b: round(v, 2) for b, v in proj.items()}}


# ---------- apply / undo ----------

async def _post(db, user, posted: list, **kw) -> dict:
    row = await post_row(db, user, **kw)
    posted.append(row["id"])
    return row


async def apply(db, user: dict, rid: str, weeks: list, cutover: date, note: str, filename: str, header: dict, match_totals: bool = False) -> dict:
    from .week_loc import arrived_at  # noqa: PLC0415
    p = await plan(db, rid, weeks, cutover)
    mid, ts, who, posted = new_id(), now(), actor(user), []
    voided, changed, created = [], [], []
    tag = f"Old portal sync · {note}"[:200]
    pcc = db[C["paychecks"]]
    for s in p["steps"]:
        if s["action"] == "match":
            pc = await pcc.find_one({"id": s["paycheck_id"]}, {"_id": 0})
            rows = await _rows(db, pc)
            at = rows[0]["created_at"] if rows else arrived_at(date.fromisoformat(s["week"]))
            for b, amt in s["delta"].items():
                await _post(db, user, posted, resident_id=rid, type="correction", bucket=b, amount=abs(amt), direction="credit" if amt > 0 else "debit",
                            description=f"Old portal sync · {pc.get('employer') or 'Paycheck'} #{s['invoice']} · week ending {s['week']}"[:300], reference_id=pc["id"],
                            reference_type="legacy_mirror", reason=tag, created_at=at, mirror_id=mid, paycheck_id=pc["id"])
            t = s["target"]
            changed.append({"id": pc["id"], "prev": {k: pc.get(k) for k in ("for_week", "split", "supersede_override")}})
            await pcc.update_one({"id": pc["id"]}, {"$set": {"for_week": s["week"], "supersede_override": "keep", "legacy_mirror_id": mid,
                                                             "split": {"case_management": t["program_fee"], "rent": t["escrow"], "savings": t["savings"], "checking": t["checking"], "loan": 0.0, "tithe": 0.0}},
                                                    "$push": {"history": history_entry(user, "verified", "verified", f"Old portal sync · counts in week ending {s['week']}")}})
        elif s["action"] == "create":
            r, t, pid = s["row"], s["target"], new_id()
            at = arrived_at(date.fromisoformat(s["week"]))
            ids = []
            for b, k in (("program_fee", "case_management"), ("escrow", "rent"), ("savings", "savings"), ("checking", "checking")):
                if t[b] > 0:
                    row = await _post(db, user, posted, resident_id=rid, type="paycheck_split", bucket=b, amount=t[b], direction="credit",
                                      description=f"{r['employer'] or 'Paycheck'} · {k.replace('_', ' ')} · old portal #{r['number']} · week ending {s['week']}"[:300],
                                      reference_id=pid, reference_type="fin_paychecks", created_at=at, mirror_id=mid)
                    ids.append(row["id"])
            await pcc.insert_one({"id": pid, "resident_id": rid, "pay_period_end": s["week"], "for_week": s["week"], "employer": r["employer"] or "Employer", "gross_amount": r["gross"],
                                  "source": "employer_paycheck", "status": "verified", "no_cash": True, "supersede_override": "keep", "legacy_mirror_id": mid,
                                  "split": {"case_management": t["program_fee"], "rent": t["escrow"], "savings": t["savings"], "checking": t["checking"], "loan": 0.0, "tithe": 0.0},
                                  "source_info": {"kind": "old_portal", "invoice_short_id": r["number"], "label": f"Old portal ledger · invoice {r['number']}"},
                                  "notes": f"Logged from the old portal ledger · {note}", "verified_by": who, "verified_at": ts, "created_at": ts, "ledger_txn_ids": ids,
                                  "history": [history_entry(user, None, "verified", tag)]})
            created.append(pid)
        elif s["action"] in ("void", "retire"):
            pc = await pcc.find_one({"id": s["paycheck_id"]}, {"_id": 0})
            if s["action"] == "void":
                for t in await _rows(db, pc):
                    if t.get("voided") or t.get("void_of"):
                        continue
                    await _post(db, user, posted, resident_id=rid, type="correction", bucket=t["bucket"], amount=t["amount"], direction="credit" if t["direction"] == "debit" else "debit",
                                description=f"Paycheck voided · old portal sync · {pc.get('pay_period_end')}"[:300], reference_id=pc["id"], reference_type="paycheck_correction",
                                reason=tag, original_txn_id=t["id"], void_of=t["id"], created_at=t["created_at"], mirror_id=mid)
                    await db[C["transactions"]].update_one({"id": t["id"]}, {"$set": {"voided": True, "voided_by_txn": posted[-1]}})
            voided.append({"id": pc["id"], "status": pc.get("status"), "archived": pc.get("archived"), "superseded_auto": (pc.get("superseded") or {}).get("auto")})
            await pcc.update_one({"id": pc["id"]}, {"$set": {"status": "voided", "voided_by": who, "voided_at": ts, "legacy_mirror_id": mid, "superseded.auto": False},
                                                    "$push": {"history": history_entry(user, "verified", "voided", f"{s['why']} · {tag}")}})
            if s["action"] == "void":
                from .cash_ledger import on_paycheck_voided  # noqa: PLC0415
                await on_paycheck_voided(db, pc["id"], user.get("email"), tag)
        elif s["action"] == "unfix":
            t = await db[C["transactions"]].find_one({"id": s["txn_id"]}, {"_id": 0})
            await _post(db, user, posted, resident_id=rid, type="correction", bucket=t["bucket"], amount=t["amount"], direction="credit" if t["direction"] == "debit" else "debit",
                        description=f"Undone by old portal sync · {t.get('description') or ''}"[:300], reference_id=t.get("reference_id"), reference_type=t.get("reference_type"),
                        reason=tag, original_txn_id=t["id"], void_of=t["id"], created_at=t["created_at"], dues_week=t.get("dues_week"), mirror_id=mid)
            await db[C["transactions"]].update_one({"id": t["id"]}, {"$set": {"voided": True, "voided_by_txn": posted[-1]}})
    if match_totals:
        from .box_truth import paycheck_boxes  # noqa: PLC0415
        bal = await paycheck_boxes(db, rid)
        last = max((w["week"] for w in weeks if date.fromisoformat(w["week"]) <= cutover), default=cutover.isoformat())
        for b, k, ty in (("checking", "RES CASH", "withdrawal"), ("savings", "SAVINGS BUCKET", "savings_withdrawal")):
            want = (header.get("totals") or {}).get(k)
            d = round((want or 0) - bal.get(b, 0.0), 2) if want is not None else 0
            if abs(d) >= 0.005:  # what the old portal paid out (or put in) that the new portal never got
                await _post(db, user, posted, resident_id=rid, type=ty, bucket=b, amount=abs(d), direction="credit" if d > 0 else "debit",
                            description=f"Old portal sync · {'Cash in Hand' if b == 'checking' else 'Savings'} {'withdrawals' if d < 0 else 'deposits'} on the old portal · set to ${want:,.2f}"[:300],
                            reference_type="legacy_mirror", reason=tag, created_at=arrived_at(date.fromisoformat(last)), mirror_id=mid)
    keep = {w["week"]: {k: w[k] for k in ("gross", "cm", "rent", "savings", "cash", "pending", "status", "invoices")} for w in weeks if date.fromisoformat(w["week"]) <= cutover}
    await db[COLL].insert_one({"id": mid, "resident_id": rid, "active": True, "cutover": cutover.isoformat(), "filename": filename, "header": header, "weeks": keep, "note": note,
                               "by": who, "at": ts, "match_totals": match_totals, "posted_txn_ids": posted, "voided_pcs": voided, "changed_pcs": changed, "created_pcs": created, "counts": p["counts"]})
    from .row_admin import rebuild_balances  # noqa: PLC0415
    await rebuild_balances(db, rid)
    from .dues import weeks_for  # noqa: PLC0415
    await weeks_for(db, rid, sync=True)
    await db.fin_audit_log.insert_one({"id": new_id(), "action": "legacy_mirror_applied", "by": who, "at": ts, "resident_id": rid, "mirror_id": mid, "cutover": cutover.isoformat(),
                                       "counts": p["counts"], "rows_posted": len(posted), "note": note})
    b = await weeks_for(db, rid)
    return {"ok": True, "mirror_id": mid, "counts": p["counts"], "rows_posted": len(posted), "line_of_credit": b.get("line_of_credit")}


async def undo(db, user: dict, rid: str, note: str) -> dict:
    m = await db[COLL].find_one({"resident_id": rid, "active": True}, {"_id": 0})
    if not m:
        raise HTTPException(status_code=404, detail="No old-portal sync is applied to this resident")
    why, ts, who = f"Old portal sync undone · {note}"[:200], now(), actor(user)
    txc, pcc = db[C["transactions"]], db[C["paychecks"]]
    gone = await txc.find({"id": {"$in": m["posted_txn_ids"]}}, {"_id": 0}).to_list(5000)
    await db.fin_audit_log.insert_one({"id": new_id(), "action": "legacy_mirror_rows_removed", "by": who, "at": ts, "resident_id": rid, "mirror_id": m["id"], "rows": gone})
    await txc.delete_many({"id": {"$in": m["posted_txn_ids"]}})  # the sync's own lines come out, so every week reads exactly as before
    await txc.update_many({"voided_by_txn": {"$in": m["posted_txn_ids"]}}, {"$set": {"voided": False}, "$unset": {"voided_by_txn": ""}})
    for v in m["voided_pcs"]:
        await pcc.update_one({"id": v["id"]}, {"$set": {"status": v["status"], "superseded.auto": bool(v.get("superseded_auto"))}, "$unset": {"voided_by": "", "voided_at": "", "legacy_mirror_id": ""},
                                               "$push": {"history": history_entry(user, "voided", v["status"], why)}})
    for c in m["changed_pcs"]:
        st = {k: v for k, v in c["prev"].items() if v is not None}
        un = {k: "" for k, v in c["prev"].items() if v is None}
        await pcc.update_one({"id": c["id"]}, {"$set": st, "$unset": {**un, "legacy_mirror_id": ""}, "$push": {"history": history_entry(user, "verified", "verified", why)}})
    if m["created_pcs"]:  # paychecks the sync itself logged (their lines are already gone)
        await db.fin_audit_log.insert_one({"id": new_id(), "action": "legacy_mirror_paychecks_removed", "by": who, "at": ts, "resident_id": rid, "mirror_id": m["id"],
                                           "paychecks": await pcc.find({"id": {"$in": m["created_pcs"]}}, {"_id": 0}).to_list(500)})
        await pcc.delete_many({"id": {"$in": m["created_pcs"]}, "legacy_mirror_id": m["id"]})
    from .pc_truth import _hide  # noqa: PLC0415
    async for p in pcc.find({"resident_id": rid, "superseded.restored_at": {"$gte": m["at"]}, "archived": False, "status": "verified"}, {"_id": 0, "history": 0}):
        # set-aside duplicates the checker brought back while this sync was on go back aside
        h = await _hide(db, p, {"id": p["superseded"].get("by")})
        await pcc.update_one({"id": p["id"]}, {"$set": {"archived": True, "superseded.auto": True, "superseded.hidden_rows": h["hidden_rows"], "superseded.hidden_net": h["hidden_net"]},
                                               "$unset": {"superseded.restored_at": ""}, "$push": {"history": history_entry(user, "verified", "verified", f"Set aside again as a duplicate · {why}")}})
    await db[COLL].update_one({"id": m["id"]}, {"$set": {"active": False, "undone_by": who, "undone_at": ts, "undo_note": note}})
    from .row_admin import rebuild_balances  # noqa: PLC0415
    await rebuild_balances(db, rid)
    from .dues import weeks_for  # noqa: PLC0415
    await weeks_for(db, rid, sync=True)
    await db.fin_audit_log.insert_one({"id": new_id(), "action": "legacy_mirror_undone", "by": who, "at": ts, "resident_id": rid, "mirror_id": m["id"], "note": note})
    return {"ok": True}


class PlanIn(BaseModel):
    weeks: list[dict]
    cutover: str


class ApplyIn(PlanIn):
    note: str
    filename: str = ""
    header: dict = {}
    match_totals: bool = False


class UndoIn(BaseModel):
    note: str


class CutIn(UndoIn):
    cutover: str


def _cut(s: str) -> date:
    try:
        return date.fromisoformat(s[:10])
    except ValueError:
        raise HTTPException(status_code=422, detail="Pick a switch-over date")


def _clean(weeks: list) -> list:
    out = []
    for w in weeks:
        try:
            wk = date.fromisoformat(str(w["week"])[:10])
        except (KeyError, ValueError):
            raise HTTPException(status_code=422, detail="Every row needs a week-ending date")
        if wk.weekday() != 4:
            raise HTTPException(status_code=422, detail=f"{wk} isn't a Friday")
        invs = [{"number": str(i.get("number") or "—"), "employer": i.get("employer"), "hours": i.get("hours"), "pending": bool(i.get("pending")),
                 **{k: round(float(i.get(k) or 0), 2) for k in ("gross", "cm", "rent", "savings", "cash")}} for i in w.get("invoices") or []]
        out.append({"week": wk.isoformat(), "status": w.get("status") or "settled", "invoices": invs, "pending": bool(invs) and all(i["pending"] for i in invs),
                    **{k: round(sum(i[k] for i in invs), 2) for k in ("gross", "cm", "rent", "savings", "cash")}})
    return sorted(out, key=lambda w: w["week"])


def _letters(s: str) -> str:
    s = (s or "").strip()
    if len(re.findall(r"[A-Za-z]", s)) < 5:
        raise HTTPException(status_code=422, detail="Write a note of at least 5 letters")
    return s


def build(db, get_user) -> APIRouter:
    r = APIRouter(prefix="/fin/legacy-mirror", tags=["finance-legacy-mirror"])

    async def _res(rid: str) -> dict:
        x = await db[RESIDENTS].find_one({"id": rid}, {"_id": 0, "id": 1, "first_name": 1, "last_name": 1})
        if not x:
            raise HTTPException(status_code=404, detail="Resident not found")
        return x

    @r.get("/{rid}")
    async def status(rid: str, user=Depends(get_user)):
        _need(user)
        await _res(rid)
        m = await db[COLL].find_one({"resident_id": rid, "active": True}, {"_id": 0, "posted_txn_ids": 0})
        if m:
            m["last_pay_week"] = max((k for k, v in m.pop("weeks").items() if v.get("gross")), default=None)
        hist = await db[COLL].find({"resident_id": rid}, {"_id": 0, "id": 1, "active": 1, "at": 1, "by": 1, "cutover": 1, "filename": 1, "undone_at": 1, "counts": 1}).sort("at", -1).to_list(20)
        return {"allowed": True, "mirror": m, "history": hist}

    @r.post("/{rid}/parse")
    async def parse(rid: str, file: UploadFile = File(...), user=Depends(get_user)):
        _need(user)
        x = await _res(rid)
        data = await file.read()
        if len(data) > 15 * 1024 * 1024:
            raise HTTPException(status_code=413, detail="PDF is too large")
        out = parse_pdf(data)
        mine = " ".join(f"{x.get('first_name', '')} {x.get('last_name', '')}".lower().split())
        theirs = " ".join((out["resident_name"] or "").lower().split())
        out["name_matches"] = not theirs or theirs == mine or theirs.split()[:1] == mine.split()[:1] and theirs.split()[-1:] == mine.split()[-1:]
        out["filename"] = file.filename
        return out

    @r.post("/{rid}/preview")
    async def preview(rid: str, body: PlanIn, user=Depends(get_user)):
        _need(user)
        await _res(rid)
        if await db[COLL].find_one({"resident_id": rid, "active": True}, {"_id": 1}):
            raise HTTPException(status_code=409, detail="An old-portal sync is already applied to this resident — undo it first, then sync again")
        return await plan(db, rid, _clean(body.weeks), _cut(body.cutover))

    @r.post("/{rid}/apply")
    async def do_apply(rid: str, body: ApplyIn, user=Depends(get_user)):
        _need(user)
        await _res(rid)
        note = _letters(body.note)
        if await db[COLL].find_one({"resident_id": rid, "active": True}, {"_id": 1}):
            raise HTTPException(status_code=409, detail="An old-portal sync is already applied to this resident — undo it first, then sync again")
        return await apply(db, user, rid, _clean(body.weeks), _cut(body.cutover), note, body.filename, body.header, body.match_totals)

    @r.post("/{rid}/cutover")
    async def move_cutover(rid: str, body: CutIn, user=Depends(get_user)):
        """Re-run the active sync with a new switch-over date from the weeks it already holds — no re-upload."""
        _need(user)
        note = _letters(body.note)
        m = await db[COLL].find_one({"resident_id": rid, "active": True}, {"_id": 0})
        if not m:
            raise HTTPException(status_code=404, detail="No old-portal sync is applied to this resident")
        cut = _cut(body.cutover)
        if cut.isoformat() > m["cutover"]:
            raise HTTPException(status_code=422, detail=f"This sync only reaches {m['cutover']} — pick that date or earlier (undo and re-upload to go later)")
        weeks = _clean([{"week": k, **v} for k, v in m["weeks"].items()])
        mt = m.get("match_totals")
        if mt is None:
            mt = bool(await db[C["transactions"]].find_one({"id": {"$in": m["posted_txn_ids"]}, "type": {"$in": ["withdrawal", "savings_withdrawal"]}}, {"_id": 1}))
        await undo(db, user, rid, f"Switch-over moved to {cut} · {note}")
        return await apply(db, user, rid, weeks, cut, note, m.get("filename") or "", m.get("header") or {}, mt)

    @r.post("/{rid}/undo")
    async def do_undo(rid: str, body: UndoIn, user=Depends(get_user)):
        _need(user)
        return await undo(db, user, rid, _letters(body.note))

    return r


async def startup(db) -> None:
    await db[COLL].create_index([("resident_id", 1), ("active", 1)])
