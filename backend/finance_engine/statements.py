"""Monthly statement check: upload last month's old-site statement PDF (source of truth), AI reads every itemized line,
and each line is matched to the app's records (reference first, then resident + date + amount). The super admin then
adds what's missing, fixes amounts, or archives / deletes app records that aren't in the PDF."""
import asyncio
import io
import json
import os
import re
from typing import List, Optional
import uuid
from collections import defaultdict
from datetime import date, timedelta

from fastapi import APIRouter, Depends, File, HTTPException, UploadFile
from pydantic import BaseModel

from documents import APP_NAME, put_object

from .common import C, RESIDENTS, actor, new_id, now, post_row, require_super
from .flow import friday
from .paychecks import SOURCES, SPLIT_BUCKET, apply_correction
from .row_admin import rebuild_balances

COLL, SPEND = "fin_statements", "fin_program_spend"
SKIP_PAYROLL = re.compile(r"Payroll\b.*h\s*[×x]\s*\$15(\.0+)?\s*/\s*hr", re.I)  # staff hours at $15/hr: tracked on the statement, no money paid
MOVES = ("loan_taken", "loan_repaid", "deposit", "withdrawal")
# Bookkeeping / accrual lines — CM homework slices, payouts or fees owed, kickbacks, invoices awaiting payment: no cash moved.
TRACK = re.compile(r"cm allocation|slice of \$?[\d.,]+ ?cm|allocated to verified homework|homework verified|kickback|\bowed\b|awaiting payment|not yet received", re.I)
BUCKET_OF = {"housing_escrow": "escrow", "discretionary_cash": "checking", "emergency_contingency": "checking", "house_loan_balance": "loan", "savings": "savings"}
SYS = """You read one page of a monthly financial statement and return its ITEMIZED lines as JSON only:
{"lines":[{"section":1,"date_moved":"YYYY-MM-DD or null","date_earned":"YYYY-MM-DD or null","category":"","from_to":"","resident":"name or null","description":"","reference":"8 hex chars without # or null","status":"","amount":0.0}]}
Sections: 1 Cash In, 2 Cash Out, 3 Internal allocations, 4 Accrued / pending, 5 Manual corrections.
Only rows from the itemized tables (columns DATE MOVED, EARNED, CATEGORY, FROM/TO, RESIDENT, DESCRIPTION · REFERENCE, STATUS, AMOUNT).
Skip "by category" summary tables, section totals, headers, footers and explanations. A row's text may wrap over several lines - join it.
"—" means empty (null). The reference is the "#XXXXXXXX" code at the end of the description; remove it from the description.
Amounts are positive numbers. Keep every row, in order, even if it looks like a duplicate."""


def _money(s: str) -> float:
    return float(s.replace("$", "").replace(",", ""))


def _d(s) -> date | None:
    try:
        return date.fromisoformat(str(s)[:10])
    except (TypeError, ValueError):
        return None


def _norm(s) -> str:
    return re.sub(r"[^a-z]", "", (s or "").lower())


def kind_of(x: dict) -> str:
    c = (x.get("category") or "").lower()
    st = (x.get("status") or "").lower()
    if "employer payment" in c:
        return "gross"
    if "resident payout" in c:
        return "payout"
    if "landlord" in c:
        return "landlord"
    if "rent retained" in c:
        return "rent"
    if "case-management" in c or "case management fee" in c:
        return "cm"
    if "overflow to resident savings" in c:
        return "savings"
    if "loan" in c and ("charge" in c or st == "loan_taken"):
        return "loan_taken"
    if "loan repaid" in c or st == "loan_repaid":
        return "loan_repaid"
    if "deposit" in c or st == "deposit":
        return "deposit"
    if "withdrawal" in c or st == "withdrawal":
        return "withdrawal"
    return "track" if is_track(x) else "spend"


def is_track(x: dict) -> bool:
    return bool(TRACK.search(" ".join(str(x.get(k) or "") for k in ("category", "description", "status", "from_to"))))


async def _ask(text: str, start_section: int) -> list:
    from emergentintegrations.llm.chat import LlmChat, UserMessage  # noqa: PLC0415
    from resident_engine.reviews import MODEL  # noqa: PLC0415
    chat = LlmChat(api_key=os.environ["EMERGENT_LLM_KEY"], session_id=f"stmt-{uuid.uuid4().hex}", system_message=SYS).with_model(*MODEL)
    raw = await asyncio.wait_for(chat.send_message(UserMessage(text=f"This page starts in section {start_section}.\n\n{text}")), timeout=180)
    return json.loads(re.search(r"\{.*\}", raw, re.S).group(0)).get("lines") or []


def _header(full: str) -> dict:
    m = re.search(r"Period (\d{4}-\d{2}-\d{2}) → (\d{4}-\d{2}-\d{2})", full)
    if not m:
        raise HTTPException(status_code=422, detail="This doesn't look like a TEA Monthly Financial Statement (no period found)")
    sec = {n: {"lines": int(c), "total": _money(t)} for n, c, t in re.findall(r"Section (\d) · [^\n]*\n(\d+) line\(s\) · section total (\$[\d,]+\.\d\d)", full)}
    tot = re.search(r"ITEMIZED LINES\s*\n(\$[\d,.]+)\s*\n(\$[\d,.]+)\s*\n(-?\$[\d,.]+)", full)
    return {"period_start": m.group(1), "period_end": m.group(2), "month": m.group(1)[:7], "sections": sec,
            "cash_in": _money(tot.group(1)) if tot else None, "cash_out": _money(tot.group(2)) if tot else None}


async def _read(db, sid: str, pages: list) -> None:
    try:
        starts, cur = [], 1
        for p in pages:
            starts.append(cur)
            found = re.findall(r"Section (\d) ·", p)
            cur = int(found[-1]) if found else cur
        sem = asyncio.Semaphore(4)

        async def one(i):
            if "DATE" not in pages[i] or "MOVED" not in pages[i]:
                return []
            async with sem:
                for attempt in (0, 1):
                    try:
                        return await _ask(pages[i], starts[i])
                    except Exception:  # noqa: BLE001
                        if attempt:
                            raise
        got = await asyncio.gather(*(one(i) for i in range(len(pages))))
        lines = []
        for i, rows in enumerate(got):
            for x in rows:
                ref = re.sub(r"[^0-9A-F]", "", str(x.get("reference") or "").upper())[:8] or None
                ln = {"n": len(lines) + 1, "page": i + 1, "section": int(x.get("section") or starts[i]), "date_moved": x.get("date_moved") or None,
                      "date_earned": x.get("date_earned") or None, "category": (x.get("category") or "").strip(), "from_to": (x.get("from_to") or "").strip(),
                      "resident": (x.get("resident") or "").strip() or None, "description": (x.get("description") or "").strip(), "reference": ref,
                      "status": (x.get("status") or "").strip(), "amount": round(float(x.get("amount") or 0), 2)}
                ln["kind"] = kind_of(ln)
                lines.append(ln)
        st = await db[COLL].find_one({"id": sid}, {"_id": 0, "header": 1})
        counts = defaultdict(lambda: [0, 0.0])
        for x in lines:
            counts[x["section"]][0] += 1
            counts[x["section"]][1] += x["amount"]
        warn = [f"Section {n}: read {counts[n][0]} line(s) · ${counts[n][1]:,.2f}, the PDF says {s['lines']} · ${s['total']:,.2f}"
                for n, s in st["header"]["sections"].items() if counts[int(n)][0] != s["lines"] or abs(counts[int(n)][1] - s["total"]) > 0.02]
        await db[COLL].update_one({"id": sid}, {"$set": {"status": "ready", "lines": lines, "warnings": warn, "read_at": now()}})
    except Exception as e:  # noqa: BLE001
        await db[COLL].update_one({"id": sid}, {"$set": {"status": "failed", "error": f"Couldn't read the PDF: {str(e)[:200]}"}})


def _refs(*vals) -> set:
    return {m.upper() for v in vals if v for m in re.findall(r"([0-9a-fA-F]{8})-[0-9a-fA-F]{4}-", str(v))}


async def _residents(db) -> dict:
    out = {}
    raw = getattr(db, "_raw", db)  # test residents must still be recognised by name so their lines can be left out (not booked to the org)
    async for r in raw[RESIDENTS].find({}, {"_id": 0, "id": 1, "first_name": 1, "last_name": 1, "preferred_name": 1, "status": 1, "is_test": 1}):
        nm = f"{r.get('first_name', '')} {r.get('last_name', '')}".strip()
        out[_norm(nm)] = {"id": r["id"], "name": nm, "status": r.get("status"), "is_test": bool(r.get("is_test"))}
    return out


def suggest(names: str | None, res: dict) -> list:
    """Residents named in a PDF cell that may list several people ("A, B & C", last one cut short)."""
    words = lambda nm: [w for w in re.split(r"\s+", (nm or "").lower().strip(" .…")) if w]  # noqa: E731
    out = []
    for part in re.split(r",|&|;|/|·|\band\b", names or "", flags=re.I):
        n, w = _norm(part.strip(" .…")), words(part)
        if not n:
            continue
        hit = res.get(n) or next((v for k, v in res.items() if k.startswith(n) and len(n) >= 5), None) \
            or next((v for v in res.values() if len(w) > 1 and words(v["name"])[:1] == w[:1] and words(v["name"])[-1:] == w[-1:]), None)
        if hit and hit["id"] not in {x["resident_id"] for x in out}:
            out.append({"resident_id": hit["id"], "name": hit["name"], "status": hit.get("status")})
    return out


async def invoice_split(db, ref: str | None, res: dict, amount: float = 0, names_text: str = "") -> list:
    """A combined line whose reference is a labor invoice: each resident's amount from that invoice's lines."""
    if not ref:
        return []
    inv = await db[C["invoices"]].find_one({"invoice_number": ref.upper(), "voided": {"$ne": True}, "status": {"$ne": "voided"}},
                                         {"_id": 0, "id": 1, "invoice_number": 1}, sort=[("created_at", -1)])
    if not inv and amount:
        # Same invoice under another number in the app: same total and the same residents named on the line.
        named = {_norm(x) for x in re.split(r",|&|;|/|·", names_text or "")}
        for c in await db[C["invoices"]].find({"flow": "receivable", "voided": {"$ne": True}, "status": {"$ne": "voided"}, "archived": {"$ne": True},
                                               "total_amount": {"$gte": amount - 0.01, "$lte": amount + 0.01}}, {"_id": 0, "id": 1, "invoice_number": 1}).to_list(50):
            got = {_norm(ln.get("resident_name")) async for ln in db[C["invoice_lines"]].find({"invoice_id": c["id"]}, {"_id": 0, "resident_name": 1})}
            if got and got <= named:
                inv = {**c, "invoice_number": f"{c['invoice_number']} (the PDF calls it #{ref.upper()})"}
                break
    if not inv:
        return []
    names, per = {v["id"]: v for v in res.values()}, defaultdict(float)
    async for ln in db[C["invoice_lines"]].find({"invoice_id": inv["id"]}, {"_id": 0, "resident_id": 1, "line_total": 1}):
        if ln.get("resident_id"):
            per[ln["resident_id"]] += ln.get("line_total") or 0
    return [{"resident_id": k, "name": (names.get(k) or {}).get("name", "—"), "status": (names.get(k) or {}).get("status"), "amount": round(a, 2),
             "source": f"Labor invoice #{inv['invoice_number']}"} for k, a in per.items() if k in names]


async def report_split(db, ref: str | None, res: dict) -> list:
    """Invoice not in the app but in the latest employer invoice report: each resident's billed amount from the report."""
    if not ref:
        return []
    rp = await db["fin_portal_reports"].find_one({"invoices.invoice_number": ref.upper()}, {"_id": 0, "invoices.$": 1}, sort=[("created_at", -1)])
    if not rp:
        return []
    out = {}
    for ln in rp["invoices"][0]["lines"]:
        hit = res.get(_norm(ln["resident"])) or next(iter(suggest(ln["resident"], res)), None)
        rid = (hit or {}).get("id") or (hit or {}).get("resident_id")
        if rid:
            x = out.setdefault(rid, {"resident_id": rid, "name": hit["name"], "status": hit.get("status"), "amount": 0.0, "source": "Employer invoice report"})
            x["amount"] = round(x["amount"] + ln["billed"], 2)
    return list(out.values())


def _near(a, b, days) -> bool:
    return bool(a and b) and abs((a - b).days) <= days


async def compare(db, st: dict) -> dict:
    f, t = date.fromisoformat(st["header"]["period_start"]), date.fromisoformat(st["header"]["period_end"])
    fs, ts = f.isoformat(), (t + timedelta(days=1)).isoformat()
    res = await _residents(db)
    rid_of = lambda nm: (lambda v: None if v.get("is_test") else v.get("id"))(res.get(_norm(nm)) or {})  # noqa: E731
    name_of = {v["id"]: v["name"] for v in res.values()}
    lines = [x for x in st.get("lines") or [] if not x.get("removed") and x["kind"] != "track" and not (x["kind"] == "spend" and SKIP_PAYROLL.search(x["description"] or ""))
             and not (res.get(_norm(x["resident"])) or {}).get("is_test")]
    skipped = len(st.get("lines") or []) - len(lines)
    # paycheck groups from the PDF: gross + payout + rent / cm / savings withheld share one reference
    groups, other = {}, []
    for x in lines:
        if x["kind"] in ("gross", "payout", "rent", "cm", "savings"):
            g = groups.setdefault(x["reference"] or f"{_norm(x['resident'])}:{x['date_earned']}", {"ref": x["reference"], "resident": x["resident"], "lines": [], "v": defaultdict(float), "has": set()})
            g["has"].add(x["kind"])
            g["lines"].append(x["n"])
            g["v"][x["kind"]] += x["amount"]
            g["earned"] = g.get("earned") or x["date_earned"]
            g["moved"] = g.get("moved") or x["date_moved"]
            if x["kind"] == "gross":
                g["employer"], g["description"] = x["from_to"], x["description"]
        else:
            other.append(x)
    pcs = await db[C["paychecks"]].find({"status": {"$ne": "voided"}, "archived": {"$ne": True}}, {"_id": 0, "history": 0}).to_list(50000)
    for p in pcs:
        p["_refs"] = _refs(p["id"], (p.get("legacy") or {}).get("source_id"), (p.get("legacy") or {}).get("id")) | ({p["statement_ref"]} if p.get("statement_ref") else set())
    by_ref = {r: p for p in pcs for r in p["_refs"]}
    splits = st.get("splits") or {}
    used, items = {x["id"] for sp in splits.values() for x in sp["parts"]}, []

    def split_hit(it: dict) -> bool:
        sp = splits.get(it["key"])
        if not sp:
            return False
        used.update(x["id"] for x in sp["parts"])
        it.update(state="match", diffs=[], app={"kind": "split", "id": None, **{k: round(sum(x["pdf"].get(k, 0) for x in sp["parts"]), 2) for k in it["pdf"]},
                                               "label": "Split between " + ", ".join(name_of.get(x["resident_id"], "—") for x in sp["parts"])})
        return True

    for key, g in groups.items():
        rid = rid_of(g["resident"])
        p = by_ref.get(g["ref"]) if g["ref"] else None
        if not p and rid and "gross" in g["has"]:
            p = next((q for q in pcs if q["id"] not in used and q["resident_id"] == rid and abs(q["gross_amount"] - g["v"]["gross"]) < 0.01
                      and _near(_d(q["pay_period_end"]), _d(g["earned"]), 10)), None)
        has = g["has"]
        pdf = {k: round(g["v"][k], 2) for k in ("gross", "rent", "cm", "savings", "payout") if k in has}
        it = {"key": f"pc:{key}", "type": "paycheck", "resident": g["resident"], "resident_id": rid, "date": g["earned"] or g["moved"], "lines": g["lines"],
              "label": g.get("description") or ("Resident payout (net wages)" if "gross" not in has else "Paycheck"), "employer": g.get("employer"), "reference": g["ref"], "pdf": pdf,
              **({"note": "Only the payout is in this statement — its paycheck was received in another month"} if "gross" not in has else {})}
        if split_hit(it):
            pass
        elif p:
            used.add(p["id"])
            sp = p.get("split") or {}
            app = {"gross": p["gross_amount"], "rent": sp.get("rent", 0), "cm": sp.get("case_management", 0), "savings": sp.get("savings", 0), "payout": sp.get("checking", 0)}
            diffs = [{"field": k, "pdf": v, "app": round(app[k], 2)} for k, v in pdf.items() if abs(v - app[k]) > 0.005]
            app = {k: v for k, v in app.items() if k in pdf or k == "gross"}
            it.update(state="diff" if diffs else "match", diffs=diffs, app={"kind": "paychecks", "id": p["id"], **app, "date": p["pay_period_end"], "status": p["status"]})
        else:
            it["state"] = "pdf_only"
        items.append(it)
    last = max((x["date_earned"] or "" for x in lines if x["kind"] == "gross"), default="")
    for p in pcs:
        if p["id"] not in used and fs <= (p.get("pay_period_end") or "") < ts:
            sp = p.get("split") or {}
            items.append({"key": f"app:pc:{p['id']}", "type": "paycheck", "state": "app_only", "resident": name_of.get(p["resident_id"]), "resident_id": p["resident_id"],
                          "date": p["pay_period_end"], "label": f"{p.get('employer') or 'Paycheck'} · gross ${p['gross_amount']:,.2f}",
                          **({"note": "Pay period ends after the last paycheck in this statement — it may be in next month's statement"} if p["pay_period_end"] > last else {}),
                          "app": {"kind": "paychecks", "id": p["id"], "gross": p["gross_amount"], "rent": sp.get("rent", 0), "cm": sp.get("case_management", 0),
                                  "savings": sp.get("savings", 0), "payout": sp.get("checking", 0), "date": p["pay_period_end"], "status": p["status"]}})
    # resident money movements, landlord checks, program / staff spending
    txq = {"type": {"$in": list(MOVES)}, "voided": {"$ne": True}, "void_of": None, "archived": {"$ne": True}, "excluded_from_balance": {"$ne": True}}
    txs = await db[C["transactions"]].find({**txq, "created_at": {"$gte": fs, "$lt": ts}}, {"_id": 0}).to_list(50000)
    refs = [x["reference"] for x in other if x["kind"] in MOVES and x["reference"]]
    if refs:
        seen = {y["id"] for y in txs}
        txs += [y for y in await db[C["transactions"]].find({**txq, "$or": [{"id": {"$regex": "^(" + "|".join(r.lower() for r in refs) + ")"}}, {"statement_ref": {"$in": refs}}]}, {"_id": 0}).to_list(500) if y["id"] not in seen]
    voided = {y["id"][:8].upper(): y["id"] for y in await db[C["transactions"]].find({"voided": True, "id": {"$regex": "^(" + "|".join(r.lower() for r in refs) + ")"}}, {"_id": 0, "id": 1}).to_list(500)} if refs else {}
    lls = await db["fin_landlord_escrow"].find({"kind": "debit", "source": {"$ne": "pay_landlord"}, "voided": {"$ne": True}, "archived": {"$ne": True}, "occurred_at": {"$gte": fs, "$lt": ts}}, {"_id": 0}).to_list(5000)
    sps = [y for y in await db[SPEND].find({"archived": {"$ne": True}, "date": {"$gte": fs, "$lt": ts}}, {"_id": 0}).to_list(5000) if not SKIP_PAYROLL.search(y.get("description") or "")]
    pools = {"move": txs, "landlord": lls, "spend": sps}
    merged, seen_ll = [], {}
    for x in other:
        if x["kind"] == "landlord" and x["reference"]:
            if x["reference"] in seen_ll:
                m = seen_ll[x["reference"]]
                m["amount"] = round(m["amount"] + x["amount"], 2)
                m["_lines"].append(x["n"])
                m["_who"].append(x["resident"])
                continue
            x = {**x, "_lines": [x["n"]], "_who": [x["resident"]]}
            seen_ll[x["reference"]] = x
        merged.append(x)
    for x in merged:
        if x.get("_who") and len(x["_who"]) > 1:
            x["description"] = f"Landlord check · rent invoice #{x['reference']} · {len(x['_who'])} residents ({', '.join(w for w in x['_who'] if w)})"
            x["resident"] = None
    other = merged
    for x in other:
        typ = "move" if x["kind"] in MOVES else x["kind"]
        pool, rid = pools[typ], rid_of(x["resident"])
        dx = _d(x["date_moved"] or x["date_earned"])
        cands = [y for y in pool if y["id"] not in used]
        hit = next((y for y in cands if x["reference"] and x["reference"] in (y["id"][:8].upper(), y.get("reference"), y.get("statement_ref"))), None)
        if not hit:
            if typ == "move":
                hit = next((y for y in cands if y["resident_id"] == rid and y["type"] == x["kind"] and abs(y["amount"] - x["amount"]) < 0.01 and _near(_d(y["created_at"]), dx, 3)), None)
            elif typ == "landlord":
                hit = next((y for y in cands if _near(_d(y["occurred_at"]), dx, 7) and abs(y["amount"] - x["amount"]) < 0.01), None) or \
                    next((y for y in cands if _near(_d(y["occurred_at"]), dx, 3)), None)
            else:
                hit = next((y for y in cands if y.get("date") == x["date_moved"] and abs(y["amount"] - x["amount"]) < 0.01 and y.get("category") == x["category"]), None)
        it = {"key": f"ln:{x['n']}", "type": typ, "kind": x["kind"], "resident": x["resident"], "resident_id": rid, "date": x["date_moved"] or x["date_earned"],
              "lines": x.get("_lines") or [x["n"]], "label": f"{x['category']} · {x['description']}".strip(" ·"), "reference": x["reference"], "pdf": {"amount": x["amount"]}, "section": x["section"]}
        if split_hit(it):
            items.append(it)
            continue
        if hit:
            used.add(hit["id"])
            diffs = [{"field": "amount", "pdf": x["amount"], "app": hit["amount"]}] if abs(hit["amount"] - x["amount"]) > 0.005 else []
            it.update(state="diff" if diffs else "match", diffs=diffs, app=_app(typ, hit))
        else:
            it["state"] = "pdf_only"
            if typ == "move" and voided.get(x["reference"]):
                it["restore"] = voided[x["reference"]]
                it["note"] = "This entry was voided in the app — Add to app un-voids the original"
        items.append(it)
    for typ, pool in pools.items():
        for y in pool:
            if y["id"] not in used:
                a = _app(typ, y)
                items.append({"key": f"app:{typ}:{y['id']}", "type": typ, "kind": y.get("type"), "state": "app_only", "resident": name_of.get(y.get("resident_id")),
                              "resident_id": y.get("resident_id"), "date": a["date"], "label": a["label"], "app": a})
    for it in items:
        parts = await invoice_split(db, it.get("reference"), res, it["pdf"].get("gross", 0), it.get("resident") or "") if it["state"] == "pdf_only" and it["type"] == "paycheck" and "gross" in it["pdf"] else []
        if parts:
            # Already in the app as a labor invoice: the line matches when the invoice's per-resident lines add up to it.
            tot = round(sum(x["amount"] for x in parts), 2)
            it.update(state="match" if abs(tot - it["pdf"]["gross"]) < 0.01 else "diff", parts=parts,
                      diffs=[] if abs(tot - it["pdf"]["gross"]) < 0.01 else [{"field": "gross", "pdf": it["pdf"]["gross"], "app": tot}],
                      app={"kind": "invoice", "id": None, "gross": tot, "label": f"{parts[0]['source']} · " + ", ".join(f"{x['name']} ${x['amount']:,.2f}" for x in parts)})
        elif it["state"] == "pdf_only" and it["type"] in ("paycheck", "move") and not it.get("resident_id"):
            rp = await report_split(db, it.get("reference"), res)
            it["needs_pick"], it["suggest"] = True, rp or suggest(it.get("resident"), res)
            if rp:
                it["note"] = (f"Labor invoice #{it['reference']} isn't in the app yet. Add it from the Employer invoice report check and this line will match it "
                              "— or split it here (amounts below are from that report).")
    rs = st.get("resolutions") or {}
    for it in items:
        if it["key"] in rs and it["state"] != "match":
            it["resolved"] = rs[it["key"]]
    order = {"diff": 0, "pdf_only": 1, "app_only": 2, "match": 3}
    items.sort(key=lambda z: (bool(z.get("resolved")), order[z["state"]], z.get("resident") or "~", z.get("date") or ""))
    cnt = defaultdict(int)
    for it in items:
        cnt["resolved" if it.get("resolved") else it["state"]] += 1
    return {"items": items, "counts": dict(cnt), "skipped_payroll": skipped}


def _app(typ: str, y: dict) -> dict:
    if typ == "move":
        return {"kind": "ledger", "id": y["id"], "amount": y["amount"], "date": y["created_at"][:10], "label": f"{y['type'].replace('_', ' ')} · {y['bucket']} · {y.get('description') or ''}".strip(" ·")}
    if typ == "landlord":
        return {"kind": "landlord", "id": y["id"], "amount": y["amount"], "date": y["occurred_at"][:10], "label": f"Landlord check · {y.get('notes') or y.get('cycle') or ''}".strip(" ·")}
    return {"kind": "spend", "id": y["id"], "amount": y["amount"], "date": y["date"], "label": f"{y.get('category')} · {y.get('description') or ''}".strip(" ·")}


LINE_CAT = {"gross": ("paychecks", "credit"), "cm": ("fees", "credit"), "rent": ("rent", "credit"), "landlord": ("rent", "debit"), "payout": ("payouts", "debit"),
            "savings": ("savings", "credit"), "loan_taken": ("loans", "debit"), "loan_repaid": ("loans", "credit"), "spend": ("spending", "debit"),
            "track": ("tracking", "debit")}


LEDGER_BUCKET = {"gross": "payroll", "cm": "program_fee", "rent": "escrow", "landlord": "escrow", "payout": "payout", "savings": "savings",
                 "loan_taken": "loan", "loan_repaid": "loan", "spend": "overhead"}


PERIOD_RE = re.compile(r"pay period ending (\d{4}-\d{2}-\d{2})")
BY_PERIOD_KEY = "statement_by_pay_period"


def period_week(desc: str) -> date | None:
    """'pay period ending <Sat>' → the Friday-ending week the work fell in (Sat end → the Friday before)."""
    m = PERIOD_RE.search(desc or "")
    return friday(date.fromisoformat(m.group(1)) - timedelta(days=1)) if m else None


async def by_period_on(db) -> bool:
    return bool(await db.fin_settings.find_one({"key": BY_PERIOD_KEY, "on": True}, {"_id": 1}))


def _cap(weeks: dict, blank) -> None:
    """No week holds more than one week's Rent / CM; the extra rolls to the next week that has room."""
    from .dues import CM, RENT  # noqa: PLC0415
    for k, lim in (("rent", RENT), ("cm", CM)):
        for w in sorted(weeks):
            extra = round(weeks[w][k] - lim, 2)
            if extra <= 0.004:
                continue
            weeks[w][k] = lim
            n = w
            while extra > 0.004:
                n += timedelta(days=7)
                v = weeks.setdefault(n, blank())
                v["source"] = v["source"] or "statement"
                room = max(lim - v[k], 0.0)
                v[k], extra = round(v[k] + min(room, extra), 2), round(extra - min(room, extra), 2)


async def statement_paid(db, paid: dict, rid: str | None = None, placed: dict | None = None, by_period: bool | None = None) -> None:
    """Dues: for weeks inside a locked statement month, rent / case management paid come from the statement. A line placed
    on its paycheck's week (fin_pc_placement, approved) counts there instead of the week it was posted. With by_period on,
    a line counts in its own pay-period week (once per paycheck), capped at one week's Rent / CM."""
    from .dues import _blank  # noqa: PLC0415
    if by_period is None:
        by_period = await by_period_on(db)
    if placed is None:
        placed = {x["row_id"]: date.fromisoformat(x["to_week"]) async for x in db.fin_pc_placement.find({"status": "placed", **({"resident_id": rid} if rid else {})}, {"_id": 0})}
    stmts = await locked(db)
    if not stmts:
        return
    from .selflog_undo import _refs  # noqa: PLC0415
    from .pc_place import placed_weeks  # noqa: PLC0415
    pcw, pc_refs = await placed_weeks(db, rid), defaultdict(set)
    async for p in db[C["paychecks"]].find({**({"resident_id": rid} if rid else {}), "status": "verified", "archived": {"$ne": True}}, {"_id": 0, "id": 1, "resident_id": 1, "legacy": 1, "statement_ref": 1}):
        pc_refs[p["resident_id"]] |= _refs(p)
    spans = [(date.fromisoformat(st["header"]["period_start"]), date.fromisoformat(st["header"]["period_end"])) for st in stmts]
    for ps, pe in spans:
        for weeks in paid.values():
            for w, v in weeks.items():
                if ps <= w <= pe:
                    v.update(rent=0.0, cm=0.0, rent_pending=0.0, cm_pending=0.0, source="statement", invoices=[])
    seen, touched = set(), set()
    if by_period:
        from .dues import _residents  # noqa: PLC0415
        first = {r["id"]: friday(r["move_in"]) for r in await _residents(db)}
    for x in await statement_rows(db, stmts, "0000-01-01", "9999-12-31"):
        if x["type"] not in ("rent", "cm") or not x["resident_id"] or (rid and x["resident_id"] != rid):
            continue
        d = date.fromisoformat(x["effective_date"])
        st = next(s_ for s_ in stmts if s_["id"] == x["statement_id"])
        w = friday(d)
        if w > date.fromisoformat(st["header"]["period_end"]):
            w -= timedelta(days=7)
        if by_period:
            tag = (x["resident_id"], x["type"], (re.search(r"#([0-9A-F]{8})\s*$", x.get("description") or "") or [None, x["id"]])[1])
            if tag in seen:
                continue
            seen.add(tag)
            pw = period_week(x.get("description"))
            w = max(pw, first.get(x["resident_id"], pw)) if pw else w
            touched.add(x["resident_id"])
        w = placed.get(x["id"], w)
        v = paid[x["resident_id"]][w] if isinstance(paid.get(x["resident_id"]), dict) and w in paid[x["resident_id"]] else None
        if w in pcw.get(x["resident_id"], {}) or (x.get("reference") or "").upper() in pc_refs[x["resident_id"]]:
            continue  # a logged paycheck decides this week; its money isn't counted twice
        if v is None:
            paid.setdefault(x["resident_id"], {})[w] = v = _blank()
        v[x["type"]] += x["amount"]
        v["source"] = "statement"
    for r in touched:
        _cap(paid[r], _blank)
    for r, weeks in pcw.items():  # locked months: Rent / CM settled = what the week's logged paychecks put in Rent / CM
        for w, a in weeks.items():
            if any(ps <= w <= pe for ps, pe in spans):
                v = paid.setdefault(r, {}).setdefault(w, _blank())
                v.update(rent=a["rent"], cm=a["cm"], rent_pending=0.0, cm_pending=0.0, source="paycheck", invoices=[])


async def statement_checks(db, checks: list, upto: str) -> list:
    """Landlord checks: inside a locked month the statement's landlord payments replace the recorded ones."""
    stmts = await locked(db)
    if not stmts:
        return checks
    inside = lambda d: any(s_["header"]["period_start"] <= d <= s_["header"]["period_end"] for s_ in stmts)  # noqa: E731
    out = [c for c in checks if c.get("keep") or not inside(c["date"])]  # Pay landlord payments are never on an old-portal statement
    out += [{"id": x["id"], "date": x["effective_date"], "amount": x["amount"], "notes": f"{x['description']} · from locked statement", "legacy": False}
            for x in await statement_rows(db, stmts, "0000-01-01", upto) if x["type"] == "landlord"]
    return sorted(out, key=lambda c: c["date"], reverse=True)


async def locked(db) -> list:
    """The source of truth for each month's Finance Report cards: the locked statement, else the newest one that's been read."""
    rows = await db[COLL].find({"status": "ready", "archived": {"$ne": True}}, {"_id": 0, "id": 1, "header": 1, "lines": 1, "locked": 1, "created_at": 1}).to_list(200)
    best = {}
    for x in sorted(rows, key=lambda y: (bool(y.get("locked")), y.get("created_at") or "")):
        best[x["header"]["month"]] = x
    return list(best.values())


async def statement_rows(db, stmts: list, f: str, t: str, cards: bool = False) -> list:
    """Each line of the locked statements in [f, t], shaped like a ledger row. Cards (cash in / out / internal) count every
    line exactly as the PDF does, staff payroll and test lines included; balances leave those out."""
    res = await _residents(db)
    out = []
    for st in stmts:
        for x in st["lines"]:
            d = x["date_moved"] or x["date_earned"]
            if x.get("removed") or not d or not f <= d <= t or x["section"] in (4, 5, 6) or (not cards and x["kind"] == "track") or (not cards and ("test" in (x["resident"] or "").lower() or (x["kind"] == "spend" and SKIP_PAYROLL.search(x["description"] or "")))):
                continue
            if x["kind"] in ("deposit", "withdrawal"):
                cat = "savings" if "savings" in f"{x['from_to']} {x['category']}".lower() else "accounts"
                dirn = "credit" if x["kind"] == "deposit" else "debit"
            else:
                cat, dirn = ("hours", "debit") if x["kind"] == "spend" and SKIP_PAYROLL.search(x["description"] or "") else LINE_CAT[x["kind"]]
            r = res.get(_norm(x["resident"])) or {}
            if r.get("is_test"):
                continue  # test account: left out of every total, like its ledger rows
            lb = LEDGER_BUCKET.get(x["kind"]) or BUCKET_OF.get(re.sub(r"^bucket\s*·\s*", "", x["from_to"].lower()).strip(), "checking")
            if x["kind"] == "spend" and x["from_to"].strip().upper() == "LIFE LLC":
                lb = "life_llc"  # bills paid to LIFE LLC come out of the LIFE LLC account (still counted as program spending)
            out.append({"ledger_bucket": lb, "id": f"stmt:{st['id']}:{x['n']}", "statement_id": st["id"], "from_statement": True, "effective_date": d, "earned_date": x["date_earned"] or d, "created_at": f"{d}T12:00:00+00:00",
                        "resident_id": r.get("id"), "resident_name": r.get("name") or x["resident"] or "—", "category": cat, "direction": dirn, "amount": x["amount"],
                        "bucket": cat, "type": x["kind"], "type_label": x["category"], "reference": x["reference"] or "",
                        "description": f"{x['description']}{' · #' + x['reference'] if x['reference'] else ''}"})
    return out


async def resume_reading(db) -> None:
    """A restart (e.g. republish) kills the background read — pick every stuck statement back up from its stored PDF."""
    from pypdf import PdfReader  # noqa: PLC0415
    from documents import get_object  # noqa: PLC0415
    async for st in db[COLL].find({"status": "reading"}, {"_id": 0, "id": 1, "storage_path": 1}):
        try:
            data, _ = await asyncio.to_thread(get_object, st["storage_path"])
            pages = [p.extract_text() or "" for p in PdfReader(io.BytesIO(data)).pages]
        except Exception as e:  # noqa: BLE001
            await db[COLL].update_one({"id": st["id"]}, {"$set": {"status": "failed", "error": f"Couldn't re-open the PDF: {str(e)[:150]} — upload it again"}})
            continue
        asyncio.create_task(_read(db, st["id"], pages))


async def reclassify_tracking(db) -> None:
    """Every statement (past months too): bookkeeping lines tagged as spending become tracking-only, and any program-spend
    record that was added from one is archived so it no longer counts as cash out."""
    async for st in db[COLL].find({"lines.kind": "spend"}, {"_id": 0, "id": 1, "lines": 1}):
        hit = [x for x in st["lines"] if x["kind"] == "spend" and is_track(x)]
        if not hit:
            continue
        for x in hit:
            x["kind"] = "track"
        await db[COLL].update_one({"id": st["id"]}, {"$set": {"lines": st["lines"]}})
    async for y in db[SPEND].find({"archived": {"$ne": True}}, {"_id": 0}):
        if is_track(y):
            await db[SPEND].update_one({"id": y["id"]}, {"$set": {"archived": True, "archived_at": now(), "archived_reason": "Tracking-only line (no cash) — not program spending"}})


async def extra_rows(db, f: str, t: str) -> list:
    """Landlord checks and program spending for months without a locked statement."""
    out = []
    async for y in db["fin_landlord_escrow"].find({"kind": "debit", "voided": {"$ne": True}, "archived": {"$ne": True}, "occurred_at": {"$gte": f, "$lte": f"{t}T23:59:59"}}, {"_id": 0}):
        out.append({"id": f"ll:{y['id']}", "from_statement": True, "effective_date": y["occurred_at"][:10], "created_at": y["occurred_at"], "resident_id": None, "resident_name": "—",
                    "category": "rent", "direction": "debit", "amount": y["amount"], "bucket": "rent", "ledger_bucket": "escrow", "type": "landlord", "type_label": "Landlord rent payment",
                    "description": y.get("notes") or "", "pay_landlord": y.get("source") == "pay_landlord"})
    async for y in db[SPEND].find({"archived": {"$ne": True}, "date": {"$gte": f, "$lte": t}}, {"_id": 0}):
        out.append({"id": f"sp:{y['id']}", "from_statement": True, "effective_date": y["date"], "created_at": f"{y['date']}T12:00:00+00:00", "resident_id": None, "resident_name": "—",
                    "category": "hours" if SKIP_PAYROLL.search(y.get("description") or "") else "payouts" if y.get("resident_move") == "withdraw" else "spending", "direction": "debit", "amount": y["amount"], "bucket": "spending", "type": "spend",
                    "type_label": y["category"], "description": y.get("description") or ""})
    return out


class RemoveIn(BaseModel):
    kind: str
    ids: list[str]
    action: str
    note: str = ""


class Alloc(BaseModel):
    resident_id: str
    amount: float


class ActIn(BaseModel):
    key: str
    action: str  # add | use_pdf | archive | delete | keep | reopen
    note: str = ""
    allocations: Optional[List[Alloc]] = None  # add: who the line belongs to when the PDF names nobody / several people


def _split(it: dict, allocs: list, known: set) -> list:
    """One copy of the line per resident; paycheck fields scale with each resident's share of the gross."""
    if any(a.resident_id not in known for a in allocs) or len({a.resident_id for a in allocs}) != len(allocs) or any(a.amount <= 0 for a in allocs):
        raise HTTPException(status_code=422, detail="Pick each resident once, with an amount above $0")
    base = it["pdf"]["gross" if it["type"] == "paycheck" else "amount"]
    if abs(sum(a.amount for a in allocs) - base) > 0.01:
        raise HTTPException(status_code=422, detail=f"The split adds up to ${sum(a.amount for a in allocs):,.2f} — it must equal the PDF's ${base:,.2f}")
    out, left = [], dict(it["pdf"])
    for i, a in enumerate(allocs):
        last = i == len(allocs) - 1
        pdf = dict(left) if last else {k: round(v * a.amount / base, 2) for k, v in it["pdf"].items()}
        if not last:
            left = {k: round(left[k] - pdf[k], 2) for k in left}
        if it["type"] == "paycheck" and "payout" in pdf:
            pdf["payout"] = round(pdf["gross"] - sum(pdf.get(k, 0) for k in ("rent", "cm", "savings")), 2)
        if it["type"] == "paycheck" and infer_split(pdf)["checking"] < 0:
            raise HTTPException(status_code=422, detail=f"${a.amount:,.2f} is less than this resident's rent + case management share — change the split")
        out.append({**it, "resident_id": a.resident_id, "pdf": pdf})
    return out


async def _add(db, user: dict, st: dict, it: dict) -> str | None:
    lines = {x["n"]: x for x in st["lines"]}
    src = f"From uploaded statement {st['header']['month']}"
    if it["type"] == "paycheck":
        if not it.get("resident_id"):
            raise HTTPException(status_code=422, detail=f"No resident named \"{it['resident']}\" in the app — add them first")
        v = it["pdf"]
        if "gross" not in v:
            raise HTTPException(status_code=422, detail="Only the payout is in this statement — add the paycheck from the month it was received")
        split = infer_split(v)
        if split["checking"] < 0:
            raise HTTPException(status_code=422, detail="Rent + case management + savings is more than the gross — fix it by hand")
        end = it["date"] or st["header"]["period_end"]
        pid, ts = new_id(), now()
        doc = {"id": pid, "resident_id": it["resident_id"], "pay_period_start": (date.fromisoformat(end) - timedelta(days=6)).isoformat(), "pay_period_end": end,
               "employer": it.get("employer") or "", "gross_amount": v["gross"], "source": "employer_paycheck", "split": split, "notes": f"{src} · #{it.get('reference') or ''}",
               "self_reported_at": ts, "self_reported_by": actor(user), "verified_by": actor(user), "verified_at": ts, "status": "verified", "ledger_txn_ids": [],
               "statement_id": st["id"], "statement_ref": it.get("reference"), "created_at": ts,
               "history": [{"at": ts, "by": actor(user), "from": None, "to": "verified", "note": src}]}
        await db[C["paychecks"]].insert_one(dict(doc))
        ids = []
        for key, bucket in SPLIT_BUCKET.items():
            if split.get(key, 0) > 0:
                row = await post_row(db, user, resident_id=it["resident_id"], type=SOURCES["employer_paycheck"], bucket=bucket, amount=split[key], direction="credit",
                                     description=f"{doc['employer'] or 'Paycheck'} · {key.replace('_', ' ')} · {doc['pay_period_start']}→{end}", reference_id=pid, reference_type="fin_paychecks")
                ids.append(row["id"])
        await db[C["paychecks"]].update_one({"id": pid}, {"$set": {"ledger_txn_ids": ids}})
        from .pc_truth import after_change  # noqa: PLC0415
        await after_change(db, it["resident_id"])
        return pid
    x = lines[it["lines"][0]]
    if it["type"] == "move" and it.get("restore"):
        await db[C["transactions"]].delete_many({"void_of": it["restore"]})
        await db[C["transactions"]].update_one({"id": it["restore"]}, {"$set": {"voided": False, "restored_at": now(), "restored_by": actor(user), "restored_via": "statement_check"}})
        await _settle(db, user, it["resident_id"])
        return
    if it["type"] == "move":
        if not it.get("resident_id"):
            raise HTTPException(status_code=422, detail=f"No resident named \"{it['resident']}\" in the app — add them first")
        bk = BUCKET_OF.get(re.sub(r"^bucket\s*·\s*", "", x["from_to"].lower()).strip(), "loan" if "loan" in x["kind"] else "checking")
        dirn = {"loan_taken": "debit", "loan_repaid": "credit", "deposit": "credit", "withdrawal": "debit"}[x["kind"]]
        row = await post_row(db, user, resident_id=it["resident_id"], type=x["kind"], bucket=bk, amount=it["pdf"]["amount"], direction=dirn,
                             description=x["description"], reference_type="statement_import", reference_id=st["id"], reason=src, statement_ref=x["reference"])
        if x["date_moved"]:
            await db[C["transactions"]].update_one({"id": row["id"]}, {"$set": {"created_at": f"{x['date_moved']}T12:00:00+00:00", "recorded_at": row["created_at"]}})
        await _settle(db, user, it["resident_id"])
        return row["id"]
    elif it["type"] == "landlord":
        await db["fin_landlord_escrow"].insert_one({"id": new_id(), "kind": "debit", "amount": it["pdf"]["amount"], "occurred_at": f"{x['date_moved'] or st['header']['period_end']}T12:00:00+00:00",
                                                     "cycle": st["header"]["month"], "source": "statement_import", "notes": f"{x['description']} · {src}".strip(" ·"),
                                                     "resident_id": None, "created_at": now(), "created_by": actor(user), "statement_id": st["id"]})
    else:
        await db[SPEND].insert_one({"id": new_id(), "date": x["date_moved"] or x["date_earned"], "earned": x["date_earned"], "section": x["section"], "category": x["category"],
                                    "from_to": x["from_to"], "description": x["description"], "reference": x["reference"], "status": x["status"], "amount": x["amount"],
                                    "statement_id": st["id"], "created_at": now(), "created_by": actor(user)})


def infer_split(v: dict) -> dict:
    """Statement paycheck → split. Rent / case management / savings lines win; otherwise what wasn't paid out went to
    case management first ($125), then rent ($175), then savings."""
    gross, payout = v["gross"], v.get("payout")
    rent, cm, sav = v.get("rent"), v.get("cm"), v.get("savings")
    if payout is not None and rent is None and cm is None:
        left = round(gross - payout - (sav or 0), 2)
        cm = min(max(left, 0), 125.0)
        rent = min(max(left - cm, 0), 175.0)
        sav = round((sav or 0) + max(left - cm - rent, 0), 2)
    rent, cm, sav = rent or 0.0, cm or 0.0, sav or 0.0
    chk = payout if payout is not None else round(gross - rent - cm - sav, 2)
    if chk < 0 or rent + cm + sav + chk > gross + 0.005:
        raise HTTPException(status_code=422, detail="The statement's numbers for this paycheck don't add up — fix it by hand")
    return {"tithe": round(gross - rent - cm - sav - chk, 2), "rent": rent, "case_management": cm, "savings": sav, "checking": chk}


async def _settle(db, user: dict, rid: str) -> None:
    res = await db[RESIDENTS].find_one({"id": rid}, {"_id": 0, "status": 1})
    if res and res.get("status") == "archived":
        from .archived_funds import resweep  # noqa: PLC0415
        await resweep(db, user, rid)
    else:
        await rebuild_balances(db, rid)


async def _use_pdf(db, user: dict, it: dict) -> None:
    a, amt = it["app"], it["pdf"].get("amount")
    if a["kind"] == "invoice":
        raise HTTPException(status_code=422, detail=f"This is {a['label'].split(' · ')[0]} — fix the residents' amounts on the invoice so they add up to the PDF")
    if it["type"] == "paycheck":
        pc = await db[C["paychecks"]].find_one({"id": a["id"]}, {"_id": 0})
        if pc["status"] != "verified":
            raise HTTPException(status_code=409, detail="Approve this paycheck first, then match it to the statement")
        v, sp = it["pdf"], {k: 0.0 for k in ("tithe", "rent", "case_management", "savings", "checking")} | (pc.get("split") or {})
        gross = v.get("gross", pc["gross_amount"])
        if "gross" in v:
            sp.update(rent=v.get("rent", sp["rent"]), case_management=v.get("cm", sp["case_management"]), savings=v.get("savings", sp["savings"]))
        if "gross" in v and "payout" in v and "rent" not in v and "cm" not in v and not (sp["rent"] or sp["case_management"]):
            sp.update(infer_split(v))
        elif "payout" in v:
            sp["checking"] = v["payout"]
        if "gross" in v and "rent" in v:
            sp["checking"] = sp["checking"] if "payout" in v else max(round(gross - sp["rent"] - sp["case_management"] - sp["savings"] - sp["tithe"], 2), 0)
            sp["tithe"] = max(round(gross - sp["rent"] - sp["case_management"] - sp["savings"] - sp["checking"], 2), 0)
        if "gross" not in v:
            # Payout-only lines (paycheck received another month): the PDF's rent / case mgmt / savings still rule; gross grows if they no longer fit.
            sp.update({k2: v[k] for k, k2 in (("rent", "rent"), ("cm", "case_management"), ("savings", "savings")) if k in v})
            left = round(gross - sp["rent"] - sp["case_management"] - sp["savings"] - sp["checking"], 2)
            gross, sp["tithe"] = (gross, left) if left >= 0 else (round(gross - left, 2), 0.0)
        await apply_correction(db, user, pc, {"gross_amount": gross, "split": sp}, f"Matched to uploaded statement {it.get('reference') or ''}".strip(), balance=False)
        return
    coll = {"ledger": C["transactions"], "landlord": "fin_landlord_escrow", "spend": SPEND}[a["kind"]]
    doc = await db[coll].find_one({"id": a["id"]}, {"_id": 0})
    await db[coll].update_one({"id": a["id"]}, {"$set": {"amount": amt, "edited_at": now(), "edited_by": actor(user)},
                                                "$push": {"edit_history": {"at": now(), "by": actor(user), "before": {"amount": doc["amount"]}, "note": "Matched to uploaded statement"}}})
    if a["kind"] == "ledger":
        await rebuild_balances(db, doc["resident_id"])


async def _remove(db, user: dict, it: dict, action: str, note: str) -> None:
    """Archive (or delete) an app paycheck / ledger line that isn't in the statement. For an archived resident the
    leftover is folded into their Archived Funds so their balances stay at zero."""
    from archive_center import money_out  # noqa: PLC0415
    from .archived_funds import resweep  # noqa: PLC0415
    kind, rid_ = it["app"]["kind"], it["app"]["id"]
    coll = C["paychecks"] if kind == "paychecks" else C["transactions"]
    doc = await db[coll].find_one({"id": rid_}, {"_id": 0})
    if not doc:
        raise HTTPException(status_code=404, detail="Already gone — reload the review")
    if not doc.get("archived"):
        await db[coll].update_one({"id": rid_}, {"$set": {"archived": True, "archived_at": now(), "archived_by": actor(user),
                                                         "archive_reason": (note or "Not in uploaded statement")[:500]}})
        await money_out(db, kind, [rid_], user)
    res = await db[RESIDENTS].find_one({"id": doc["resident_id"]}, {"_id": 0, "status": 1})
    if res and res.get("status") == "archived":
        await resweep(db, user, doc["resident_id"])
    else:
        await rebuild_balances(db, doc["resident_id"])
    if action == "delete":
        extra = doc.get("ledger_txn_ids") or [] if kind == "paychecks" else []
        n = (await db[C["transactions"]].delete_many({"$or": [{"reference_id": rid_}, {"id": {"$in": extra}}], "archive_excluded": True})).deleted_count if kind == "paychecks" else 0
        await db[coll].delete_one({"id": rid_})
        await db.sys_deletion_log.insert_one({"at": now(), "by": actor(user), "kind": kind, "count": 1, "items": [{"id": rid_}], "linked": {"fin_transactions": n}, "via": "statement_check"})


def build(db, get_user) -> APIRouter:
    r = APIRouter(prefix="/fin/statements", tags=["finance-engine"])

    async def _get(sid: str) -> dict:
        st = await db[COLL].find_one({"id": sid}, {"_id": 0})
        if not st:
            raise HTTPException(status_code=404, detail="Statement not found")
        return st

    async def _create(file: UploadFile, user: dict, month: str | None = None) -> dict:
        data = await file.read()
        if not data.startswith(b"%PDF"):
            raise HTTPException(status_code=422, detail="Upload a PDF file")
        from pypdf import PdfReader  # noqa: PLC0415
        try:
            pages = [p.extract_text() or "" for p in PdfReader(io.BytesIO(data)).pages]
        except Exception as e:  # noqa: BLE001
            raise HTTPException(status_code=422, detail="This PDF is damaged or can't be read — export it again and retry") from e
        header = _header("\n".join(pages))
        if month and header["month"] != month:
            raise HTTPException(status_code=422, detail=f"This PDF is for {header['month']}, not {month} — pick the corrected {month} statement")
        sid = new_id()
        path = f"{APP_NAME}/fin_statements/{sid}.pdf"
        put_object(path, data, "application/pdf")
        doc = {"id": sid, "filename": file.filename, "storage_path": path, "header": header, "status": "reading", "lines": [], "warnings": [],
               "resolutions": {}, "uploaded_by": actor(user), "created_at": now()}
        await db[COLL].insert_one(dict(doc))
        asyncio.create_task(_read(db, sid, pages))
        return doc

    async def _drop(st: dict, user: dict, why: str) -> None:
        await db[COLL].delete_one({"id": st["id"]})
        await db.sys_deletion_log.insert_one({"at": now(), "by": actor(user), "kind": "fin_statements", "count": 1, "via": why,
                                              "items": [{"id": st["id"], "month": st["header"]["month"], "filename": st.get("filename"), "locked": bool(st.get("locked"))}]})

    @r.post("", status_code=201)
    async def upload(file: UploadFile = File(...), user=Depends(get_user)):
        require_super(user, "upload a monthly statement")
        return await _create(file, user)

    @r.post("/{sid}/replace", status_code=201)
    async def replace(sid: str, file: UploadFile = File(...), user=Depends(get_user)):
        """Upload a corrected PDF for the same month; the old one is deleted. A locked month unlocks until the new one is reviewed."""
        require_super(user, "replace a monthly statement")
        old = await _get(sid)
        doc = await _create(file, user, old["header"]["month"])
        await db[COLL].update_one({"id": doc["id"]}, {"$set": {"replaces": {"id": sid, "filename": old.get("filename"), "was_locked": bool(old.get("locked"))}}})
        await _drop(old, user, "replaced")
        return {**doc, "replaced": sid}

    @r.post("/records/remove")
    async def remove_records(body: RemoveIn, user=Depends(get_user)):
        """Archive / delete paychecks or ledger lines from anywhere in the Finance Report — works for archived residents too."""
        require_super(user, "archive or delete money records")
        if body.kind not in ("paychecks", "ledger") or body.action not in ("archive", "delete") or not body.ids:
            raise HTTPException(status_code=422, detail="Pick paychecks or ledger lines to archive or delete")
        for i in body.ids:
            await _remove(db, user, {"app": {"kind": body.kind, "id": i}}, body.action, body.note)
        return {"done": len(body.ids)}

    @r.get("")
    async def list_statements(user=Depends(get_user)):
        require_super(user, "see uploaded statements")
        return {"items": await db[COLL].find({"archived": {"$ne": True}}, {"_id": 0, "lines": 0}).sort("created_at", -1).to_list(200)}

    @r.get("/spending")
    async def spending(user=Depends(get_user)):
        require_super(user, "see program spending")
        rows = await db[SPEND].find({"archived": {"$ne": True}}, {"_id": 0}).sort("date", -1).to_list(5000)
        by = defaultdict(lambda: defaultdict(float))
        for x in rows:
            by[(x.get("date") or "")[:7]][x.get("category") or "Other"] += x["amount"]
        return {"months": [{"month": m, "total": round(sum(v.values()), 2), "categories": sorted(({"category": k, "amount": round(a, 2)} for k, a in v.items()), key=lambda z: -z["amount"])}
                           for m, v in sorted(by.items(), reverse=True)]}

    @r.get("/{sid}")
    async def review(sid: str, user=Depends(get_user)):
        require_super(user, "review a statement")
        st = await _get(sid)
        out = {k: v for k, v in st.items() if k != "lines"}
        out["line_count"] = len(st.get("lines") or [])
        if st["status"] == "ready":
            out.update(await compare(db, st))
            out["residents"] = sorted(({"id": v["id"], "name": v["name"], "status": v.get("status")} for v in (await _residents(db)).values()), key=lambda v: v["name"].lower())
        return out

    @r.post("/{sid}/act")
    async def act(sid: str, body: ActIn, user=Depends(get_user)):
        require_super(user, "fix records from a statement")
        st = await _get(sid)
        it = next((z for z in (await compare(db, st))["items"] if z["key"] == body.key), None)
        if not it:
            raise HTTPException(status_code=404, detail="That line changed — reload the review")
        if body.action == "add" and it.get("type") == "paycheck":
            raise HTTPException(status_code=410, detail="Paychecks are logged only from the Paycheck Intake card")
        if body.action == "add" and it["state"] == "pdf_only" and body.allocations:
            if it["type"] not in ("paycheck", "move"):
                raise HTTPException(status_code=422, detail="Only paychecks and resident money can be split between residents")
            known = {v["id"] for v in (await _residents(db)).values()}
            parts = [{"resident_id": p["resident_id"], "pdf": p["pdf"], "id": await _add(db, user, st, p)} for p in _split(it, body.allocations, known)]
            await db[COLL].update_one({"id": sid}, {"$set": {f"splits.{body.key}": {"parts": parts, "by": actor(user), "at": now()}}})
        elif body.action == "add" and it["state"] == "pdf_only" and it.get("needs_pick"):
            raise HTTPException(status_code=422, detail=f"\"{it['resident'] or 'No resident'}\" isn't one resident in the app — open Add to app and pick who it belongs to")
        elif body.action == "add" and it["state"] == "pdf_only":
            await _add(db, user, st, it)
        elif body.action == "use_pdf" and it["state"] == "diff":
            await _use_pdf(db, user, it)
        elif body.action in ("archive", "delete") and it["state"] == "app_only" and it["app"]["kind"] in ("paychecks", "ledger"):
            await _remove(db, user, it, body.action, body.note)
        elif body.action in ("archive", "delete") and it.get("app") and it["app"]["kind"] in ("landlord", "spend"):
            coll = "fin_landlord_escrow" if it["app"]["kind"] == "landlord" else SPEND
            if body.action == "archive":
                await db[coll].update_one({"id": it["app"]["id"]}, {"$set": {"archived": True, "archived_at": now(), "archived_by": actor(user), "archive_note": body.note}})
            else:
                await db[coll].delete_one({"id": it["app"]["id"]})
        elif body.action in ("keep", "reopen"):
            op = {"$set": {f"resolutions.{body.key}": {"action": "kept", "note": body.note, "by": actor(user), "at": now()}}} if body.action == "keep" else {"$unset": {f"resolutions.{body.key}": ""}}
            await db[COLL].update_one({"id": sid}, op)
        else:
            raise HTTPException(status_code=422, detail=f"Can't {body.action} a {it['state'].replace('_', ' ')} line")
        await db[COLL].update_one({"id": sid}, {"$push": {"log": {"key": body.key, "action": body.action, "note": body.note, "by": actor(user), "at": now()}}})
        return {"ok": True}

    @r.post("/{sid}/lock")
    async def lock(sid: str, user=Depends(get_user)):
        require_super(user, "lock a month to a statement")
        st = await _get(sid)
        if st["status"] != "ready":
            raise HTTPException(status_code=409, detail="This statement hasn't been read yet")
        left = (await compare(db, st))["counts"]
        if any(left.get(k) for k in ("diff", "pdf_only", "app_only")):
            raise HTTPException(status_code=409, detail="Finish every line in Needs action first")
        await db[COLL].update_many({"header.month": st["header"]["month"], "id": {"$ne": sid}}, {"$set": {"locked": False}})
        await db[COLL].update_one({"id": sid}, {"$set": {"locked": True, "locked_at": now(), "locked_by": actor(user)}})
        return {"ok": True}

    @r.post("/{sid}/unlock")
    async def unlock(sid: str, user=Depends(get_user)):
        require_super(user, "unlock a statement")
        await db[COLL].update_one({"id": sid}, {"$set": {"locked": False}, "$unset": {"locked_at": "", "locked_by": ""}})
        return {"ok": True}

    @r.post("/{sid}/reread")
    async def reread(sid: str, user=Depends(get_user)):
        require_super(user, "re-read a statement")
        st = await _get(sid)
        if st["status"] not in ("reading", "failed"):
            raise HTTPException(status_code=422, detail="This statement has already been read")
        await db[COLL].update_one({"id": sid}, {"$set": {"status": "reading", "error": None}})
        await resume_reading(db)
        return {"ok": True}

    @r.delete("/{sid}")
    async def remove(sid: str, user=Depends(get_user)):
        """Delete an uploaded statement. If it was locked, its month goes back to the ledger. Records already added stay."""
        require_super(user, "delete a statement")
        await _drop(await _get(sid), user, "deleted")
        return {"ok": True}

    return r
