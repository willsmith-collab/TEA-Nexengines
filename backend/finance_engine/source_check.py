"""'Check against sources': read-only diagnostic for one Finance Report tab and period. Puts the headline (Rent & case
management board), the ledger detail list, the monthly statement PDF and the employer invoice report side by side,
gives a verdict and tests why they might differ. Writes nothing except one audit line."""
from collections import defaultdict
from datetime import date, timedelta
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException

from .common import C, actor, new_id, now, require_super
from .dues import CM, RENT, _paid, _residents, apply_moves
from .dues_check import _statement
from .flow import ALL_START, CATS, ET, FLOW, LIVE, _et, custom_period, friday, period
from .statements import BUCKET_OF, _norm, statement_paid

CAP = 200
CAT_LABEL = {c[0]: c[1] for c in CATS}
# tab → (category, ledger bucket, board/statement kind, label)
TABS = {"rent": ("accounts", "escrow", "rent", "Rent escrow"), "cm": ("fees", "program_fee", "cm", "Case management"),
        "cash": ("accounts", "checking", None, "Cash in hand"), "overhead": ("fees", "overhead", None, "Overhead")}
_MON = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]


def _r(v) -> float:
    return round(v or 0, 2)


def _mlabel(m: str) -> str:
    return f"{_MON[int(m[5:]) - 1]} {m[:4]}"


def _months(f: str, t: str) -> list:
    out, d, end = [], date.fromisoformat(f).replace(day=1), date.fromisoformat(t)
    while d <= end:
        out.append(d.strftime("%Y-%m"))
        d = (d + timedelta(days=32)).replace(day=1)
    return out


def _cap(rows: list) -> dict:
    return {"rows": rows[:CAP], "count": len(rows), "shown": min(len(rows), CAP), "total": _r(sum(x["amount"] for x in rows))}


def _na(label: str, source: str, reason: str) -> dict:
    return {"available": False, "label": label, "source": source, "reason": reason}


def _same(a: float, b: float) -> bool:
    return abs(round(a, 2) - round(b, 2)) < 0.005


async def headline(db, f: str, t: str, kind: Optional[str], names: dict) -> tuple:
    """The Rent & case management board's '<kind> collected' figure, rebuilt exactly as the board does (read-only)."""
    label = "Headline · Rent & case management board"
    if not kind:
        return _na(label, "Rent & case management board", "The board has no headline figure for this tab"), []
    paid = await _paid(db)
    await statement_paid(db, paid, placed={}, by_period=False)  # the PDF is by posting date, so compare without paycheck-week placement
    await apply_moves(db, paid)
    fd, td = date.fromisoformat(f), date.fromisoformat(t)
    rows, by = [], defaultdict(float)
    for rid, wk in paid.items():
        for w, v in wk.items():
            if fd <= w <= td and abs(v[kind]) > 0.004:
                refs = [x for x in v.get("refs") or [] if abs(x.get(kind) or 0) > 0.004]
                src = v.get("source") or "other"
                by[src] += v[kind]
                rows.append({"date": w.isoformat(), "resident_id": rid, "resident": names.get(rid, {}).get("name", "—"), "bucket": f"{kind} (board week)",
                             "amount": _r(v[kind]), "type": src, "source_id": ", ".join(x["id"] for x in refs) or ("statement line" if src == "statement" else "—"),
                             "note": " · ".join(x["label"] for x in refs)[:200], "week_start": (w - timedelta(days=6)).isoformat()})
    rows.sort(key=lambda x: (x["date"], x["resident"]))
    what = "rent" if kind == "rent" else "case management"
    return {"available": True, "label": label, "amount": _r(sum(x["amount"] for x in rows)),
            "source": f"Board '{what} collected': per resident-week (Friday-ending weeks in this period) from paid employer labor invoices "
                      f"(waterfall CM $125 then Rent $175), verified paychecks' split, old-site amounts and statement lines — not ledger postings",
            "by_source": {k: _r(v) for k, v in by.items()}, "entries": _cap(rows)}, rows


async def ledger(f: str, t: str, cat: str, part: str, names: dict) -> tuple:
    rows = await FLOW["category_rows"](cat, f, t)
    vis = [x for x in rows if x.get("part") == part]
    live = [x for x in vis if not x.get("voided") and not x.get("void_of") and x.get("pay_status") != "waiting"]  # unpaid invoices aren't in the list total
    wait = sum(x["amount"] for x in vis if x.get("pay_status") == "waiting" and not x.get("voided") and not x.get("void_of") and x["direction"] == "credit")
    tin = sum(x["amount"] for x in live if x["direction"] == "credit")
    tout = sum(x["amount"] for x in live if x["direction"] == "debit")
    ent = [{"date": x["effective_date"], "resident_id": x.get("resident_id"), "resident": x.get("resident_name") or names.get(x.get("resident_id"), {}).get("name", "—"),
            "bucket": x.get("ledger_bucket") or x.get("bucket"), "amount": _r(x["amount"] if x["direction"] == "credit" else -x["amount"]), "type": x.get("type_label") or x.get("type"),
            "source_id": x["id"], "note": (x.get("description") or "")[:200]} for x in live]
    return {"available": True, "label": "Ledger detail · the list below", "amount": _r(tin), "in": _r(tin), "out": _r(tout), "net": _r(tin - tout), "count": len(live), "waiting": _r(wait),
            "source": "Same double-entry rows the tab lists (live ledger rows, or the statement's lines on days a statement covers), voided rows and reversals left out",
            "entries": _cap(ent)}, rows, vis


async def statement(db, f: str, t: str, kind: Optional[str], tab: str, first: str) -> tuple:
    label, src = "Monthly statement PDF check", "Monthly statement PDF lines"
    if tab == "overhead":
        return _na(label, src, "The statement has no overhead line type to compare"), [], []
    months = _months(first if f == ALL_START else f, t)
    stmts, missing = [], []
    for m in months:
        st = await _statement(db, m)
        (stmts.append(st) if st else missing.append(m))
    if missing:
        return _na(label, src, f"No monthly statement read yet for {', '.join(_mlabel(m) for m in missing[:6])}{' …' if len(missing) > 6 else ''}"), [], []
    rows, outside = [], []
    for st in stmts:
        for x in st["lines"]:
            if x.get("removed") or (kind and x["kind"] != kind):
                continue
            if not kind and not (x["kind"] in ("deposit", "withdrawal") and "savings" not in f"{x['from_to']} {x['category']}".lower()
                                 and BUCKET_OF.get(x["from_to"].lower().replace("bucket ·", "").strip(), "checking") == "checking"):
                continue
            d = x["date_moved"] or x["date_earned"]
            amt = x["amount"] if kind or x["kind"] == "deposit" else -x["amount"]
            row = {"date": d, "resident": x["resident"] or "—", "bucket": f"statement · {x['from_to']}", "amount": _r(amt), "type": x["category"],
                   "source_id": f"{st['id'][:8]} line {x['n']}{' · #' + x['reference'] if x.get('reference') else ''}", "note": (x.get("description") or "")[:200],
                   "earned": x.get("date_earned")}
            (rows if d and f <= d <= t else outside).append(row)
    unlocked = [st for st in stmts if not st.get("locked")]
    out = {"available": True, "label": label, "amount": _r(sum(x["amount"] for x in rows)), "source": f"{src} ({', '.join(_mlabel(st['header']['month']) for st in stmts)})",
           "locked": not unlocked, "entries": _cap(rows), "statements": [{"id": st["id"], "month": st["header"]["month"], "locked": bool(st.get("locked")), "filename": st.get("filename")} for st in stmts]}
    if unlocked:
        out["warning"] = f"Not locked: {', '.join(_mlabel(st['header']['month']) for st in unlocked)}. Shown, but not used to break ties"
    return out, rows, outside


async def invoice_report(db, f: str, t: str, kind: Optional[str], tab: str, res_by_norm: dict) -> tuple:
    label, src = "Landlord / Employer invoice report check", "Employer invoice report (portal Full Ledger PDF)"
    if tab == "cash":
        return _na(label, src, "The invoice report has no cash-in-hand figures"), []
    rp = await db["fin_portal_reports"].find_one({"status": "ready", "archived": {"$ne": True}}, {"_id": 0},
                                                 sort=[("header.range_end", -1), ("created_at", -1)])
    if not rp:
        return _na(label, src, "No employer invoice report has been uploaded"), []
    lo, hi = rp["header"].get("range_start") or "0000-01-01", rp["header"].get("range_end") or "9999-12-31"
    if hi < f or lo > t:
        return _na(label, src, f"The latest report covers {lo} to {hi}, which doesn't overlap this period"), []
    fd, td = date.fromisoformat(f), date.fromisoformat(t)
    groups = defaultdict(list)
    for x in rp.get("invoices") or []:
        if not str(x.get("portal_status") or "").startswith("PAID") or x.get("status") == "voided":
            continue
        end = x.get("period_end") or x.get("issued")
        if not end:
            continue
        w = friday(date.fromisoformat(end[:10]) + timedelta(days=7))  # same week the board uses: the Friday after the work week
        for ln in x["lines"]:
            if not ln.get("archived"):
                groups[(_norm(ln["resident"]), w)].append((ln, x))
    rows = []
    for (rn, w), items in groups.items():
        if not fd <= w <= td:
            continue
        need = {"cm": CM, "rent": RENT}
        for ln, x in sorted(items, key=lambda z: -((z[0].get("wages") or 0) or (z[0].get("billed") or 0))):
            if kind:
                left = (ln.get("wages") or 0) or (ln.get("billed") or 0)
                got = {}
                for k in ("cm", "rent"):
                    got[k] = min(left, need[k])
                    need[k] -= got[k]
                    left -= got[k]
                amt = got[kind]
            else:
                amt = ln.get("overhead") or 0
            if amt > 0.004:
                rows.append({"date": w.isoformat(), "resident_id": (res_by_norm.get(rn) or {}).get("id"), "resident": ln["resident"], "bucket": f"invoice report · {kind or 'overhead'}",
                             "amount": _r(amt), "type": f"Paid invoice · {x.get('vendor') or ''}".strip(" ·"), "source_id": f"#{x['invoice_number']}",
                             "note": f"Work {x.get('period_start') or '?'} → {x.get('period_end') or '?'} · paid {x.get('paid_on') or '?'}"})
    rows.sort(key=lambda x: (x["date"], x["resident"]))
    how = "paid invoices, each resident's wages split CM $125 then Rent $175 per week (week = Friday after the work week)" if kind else "paid invoices' agency overhead"
    out = {"available": True, "label": label, "amount": _r(sum(x["amount"] for x in rows)), "source": f"{src} · {how}", "entries": _cap(rows),
           "report": {"id": rp["id"], "range_start": lo, "range_end": hi, "filename": rp.get("filename")}, "complete": lo <= f and hi >= t}
    if not out["complete"]:
        out["warning"] = f"The report only covers {max(lo, f)} to {min(hi, t)} of this period. Shown, but not used to break ties"
    if kind == "rent":
        out["landlord_paid"] = _r(sum(x["amount"] for x in rp.get("landlord_payments") or [] if f <= x["date"] <= t))
    return out, rows


def verdict(h: dict, led: dict, st: dict, ir: dict) -> dict:
    srcs = [(n, s) for n, s in (("statement", st), ("invoice report", ir)) if s.get("available")]
    refs = [(n, s) for n, s in srcs if not s.get("warning")]
    soft = not refs
    refs = refs or srcs  # nothing locked / complete: still compare, but say the result is unconfirmed
    hv, lv = h.get("amount") if h.get("available") else None, led["amount"]
    tail = " Not confirmed: the source used isn't locked or doesn't cover the whole period." if soft else ""
    if not refs:
        return {"state": "no_source", "text": "Neither the statement nor the invoice report is available for this period, so there is no tie-breaker."
                + ("" if hv is None else f" Headline and detail list {'agree' if _same(hv, lv) else 'disagree by $' + format(abs(hv - lv), ',.2f')}.")}
    if len(refs) == 2 and not _same(refs[0][1]["amount"], refs[1][1]["amount"]):
        refs = [x for x in refs if x[0] == "statement"]  # the invoice report only covers employer labor invoices, so the statement wins
        tail += f" The invoice report (${ir['amount']:,.2f}) differs from the statement (${st['amount']:,.2f}); it only covers employer labor invoices, so the statement is used."
    names = " and ".join(n for n, _ in refs)
    ref = refs[0][1]["amount"]
    hm, lm = hv is not None and _same(hv, ref), _same(lv, ref)
    state = lambda x: f"{x}_unconfirmed" if soft else x  # noqa: E731
    if hm and lm:
        return {"state": state("all_match"), "text": f"Headline and detail list both match the {names} (${ref:,.2f}).{tail}"}
    if hm:
        d = lv - ref
        return {"state": state("detail_wrong"), "text": f"Headline matches the {names}. The detail list is {'missing entries' if d < 0 else 'showing extra entries'} (${abs(d):,.2f}).{tail}"}
    if lm:
        if hv is None:
            return {"state": state("detail_match"), "text": f"Detail list matches the {names}.{tail}"}
        d = hv - ref
        return {"state": state("headline_wrong"), "text": f"Detail list matches the {names}. The headline is {'overstated' if d > 0 else 'understated'} by ${abs(d):,.2f}.{tail}"}
    return {"state": state("none_match"), "text": f"None of the four agree. See differences below.{tail}"}


def _yes(ok: bool, text: str, amount: Optional[float] = None, **kw) -> dict:
    return {"answer": "Yes" if ok else "No", "text": text, **({"amount": _r(amount)} if amount is not None else {}), **kw}


def _not(key: str, label: str, why: str) -> dict:
    return {"key": key, "label": label, "answer": "Not checked", "text": why}


async def reasons(db, f, t, bucket, kind, cat, part, all_rows, vis, hrows, names, st_outside) -> list:
    out = []
    vis_ids = {x["id"] for x in vis}
    # 1 · timezone / date edge
    lo, hi = (date.fromisoformat(f) - timedelta(days=1)).isoformat(), (date.fromisoformat(t) + timedelta(days=2)).isoformat()
    edge = []
    if f != ALL_START:
        async for x in db[C["transactions"]].find({**LIVE, "bucket": bucket, "created_at": {"$gte": lo, "$lte": hi}, "type": {"$not": {"$regex": "^archive_"}}},
                                                  {"_id": 0, "id": 1, "created_at": 1, "amount": 1, "direction": 1}):
            u, e = x["created_at"][:10], _et(x["created_at"]).isoformat()
            if (f <= u <= t) != (f <= e <= t):
                edge.append(x)
    amt = sum(x["amount"] if x["direction"] == "credit" else -x["amount"] for x in edge)
    out.append({"key": "timezone", "label": "Date range or timezone edge", **_yes(bool(edge), f"{len(edge)} {bucket} ledger row(s) fall on the other side of {f} 12:00 AM – {t} 11:59 PM "
               f"Eastern time than their UTC date" if edge else f"No {bucket} ledger rows sit on the edge of the period in Eastern time", amt if edge else None,
               ids=[x["id"] for x in edge[:20]])})
    # 2 · bucket filter
    if kind:
        word = "rent" if kind == "rent" else "case management"
        other = defaultdict(lambda: {"in": 0.0, "out": 0.0})
        for x in all_rows:
            if x["id"] in vis_ids or x.get("voided") or x.get("void_of"):
                continue
            lb = x.get("ledger_bucket") or x.get("bucket")
            if x.get("type") == kind or lb == bucket or f"· {word} ·" in (x.get("description") or ""):
                other[f"{CAT_LABEL.get(x.get('category'), x.get('category'))} step · {lb} bucket"]["in" if x["direction"] == "credit" else "out"] += x["amount"]
        tot = sum(v["in"] for v in other.values())
        out.append({"key": "bucket", "label": f"Money posted outside the {TABS[part][3]} tab", **_yes(bool(other), "Found " + "; ".join(
                    f"{k}: in ${v['in']:,.2f}" + (f", out ${v['out']:,.2f}" if v["out"] else "") for k, v in sorted(other.items(), key=lambda z: -z[1]["in"]))
                    if other else f"No {word} money sits in another bucket or category for this period", tot if other else None,
                    parts={k: {a: _r(b) for a, b in v.items()} for k, v in other.items()})})
    else:
        out.append(_not("bucket", "Money posted outside this tab", "Only checked for the Rent escrow and Case management tabs"))
    # 3 · flags vs postings
    if hrows:
        by = defaultdict(float)
        for x in hrows:
            by[x["type"]] += x["amount"]
        lbl = {"invoice": "paid-invoice flags", "paycheck": "paycheck splits", "statement": "statement lines", "override": "old-site amounts", "moved": "staff week moves"}
        out.append({"key": "flags", "label": "Headline counts paid / charged flags, not ledger postings", **_yes(True, "The headline is built from " + "; ".join(f"{lbl.get(k, k)} ${v:,.2f}" for k, v in by.items())
                    + ". It never reads the ledger rows the list shows", sum(by.values()), parts={k: _r(v) for k, v in by.items()})})
    else:
        out.append(_not("flags", "Headline counts paid / charged flags, not ledger postings", "No headline amount for this tab and period"))
    # 4 · voided / reversed / internal
    hid = [x for x in vis if x.get("voided") or x.get("void_of")]
    internal = [x for x in vis if not x.get("voided") and not x.get("void_of") and str(x.get("type") or "").startswith("dues_week_")]
    hv = sum(x["amount"] if x["direction"] == "credit" else -x["amount"] for x in hid)
    iv = sum(x["amount"] if x["direction"] == "credit" else -x["amount"] for x in internal)
    txt = []
    if hid:
        txt.append(f"{len(hid)} voided / reversal row(s) hidden from the list (net ${hv:,.2f})")
    if internal:
        txt.append(f"{len(internal)} internal week move / waive / re-open row(s) counted in the list (net ${iv:,.2f})")
    out.append({"key": "voided", "label": "Voided, reversed or internal-transfer entries", **_yes(bool(hid or internal), "; ".join(txt) if txt else
                "No voided, reversed or internal-transfer rows in this tab for the period", (hv + iv) if txt else None,
                note="The headline leaves out voided invoices and archived paychecks")})
    # 5 · resident / archived filters
    arch = lambda rid: names.get(rid, {}).get("status") == "archived"  # noqa: E731
    ha = sum(x["amount"] for x in hrows if arch(x.get("resident_id")))
    la = sum(x["amount"] if x["direction"] == "credit" else -x["amount"] for x in vis if not x.get("voided") and not x.get("void_of") and arch(x.get("resident_id")))
    nores = sum(x["amount"] if x["direction"] == "credit" else -x["amount"] for x in vis if not x.get("voided") and not x.get("void_of") and not x.get("resident_id"))
    diff = not _same(ha, la) or abs(nores) > 0.004
    out.append({"key": "residents", "label": "Resident, partner or archived-resident filters", **_yes(diff, f"Neither number filters by resident or partner. Archived residents add ${ha:,.2f} to the headline and "
                f"${la:,.2f} to the list; rows with no resident add ${nores:,.2f} to the list", (ha - la - nores) if diff else None)})
    # 6 · other month's dates
    td = date.fromisoformat(t)
    roll = sum(x["amount"] for x in hrows if x["week_start"] < f)
    after = 0.0
    if kind and f != ALL_START:
        nxt = (await headline(db, (td + timedelta(days=1)).isoformat(), (td + timedelta(days=6)).isoformat(), kind, names))[1]
        after = sum(x["amount"] for x in nxt if x["week_start"] <= t)
    back = [x for x in vis if not x.get("voided") and not x.get("void_of") and not x.get("from_statement") and x.get("created_at")
            and _et(x["created_at"]).strftime("%Y-%m") != x["effective_date"][:7]]
    bv = sum(x["amount"] if x["direction"] == "credit" else -x["amount"] for x in back)
    sv = sum(x["amount"] for x in st_outside)
    txt = []
    if roll:
        txt.append(f"headline weeks that start before {f} (Friday-ending weeks rolled into this period) ${roll:,.2f}")
    if after:
        txt.append(f"weeks that start inside the period but end after {t} (counted next period) ${after:,.2f}")
    if back:
        txt.append(f"{len(back)} list row(s) dated by pay/receipt date into another month than they were posted (net ${bv:,.2f})")
    if st_outside:
        txt.append(f"{len(st_outside)} statement line(s) in this month's statement dated outside the period (${sv:,.2f})")
    out.append({"key": "other_month", "label": "Entries dated in a different month (back-dated or rolled over)", **_yes(bool(txt), "; ".join(txt).capitalize() if txt else
                "Nothing rolled over or back-dated across the period edge", (roll - after + bv) if txt else None)})
    return out


def build(db, get_user) -> APIRouter:
    r = APIRouter(prefix="/fin/flow/source-check", tags=["finance-flow"])

    @r.get("")
    async def source_check(tab: str = "rent", month: Optional[str] = None, week: Optional[str] = None, start: Optional[str] = None, end: Optional[str] = None,
                           user=Depends(get_user)):
        require_super(user, "check the Finance Report against its sources")
        if tab not in TABS:
            raise HTTPException(status_code=422, detail="tab must be rent, cm, cash or overhead")
        f, t, *_ = custom_period(start, end) if start and end else period(month, week)
        cat, bucket, kind, tlabel = TABS[tab]
        res = await _residents(db)
        names = {x["id"]: x for x in res}
        by_norm = {_norm(x["name"]): x for x in res}
        first = await db[C["transactions"]].find_one(LIVE, {"_id": 0, "created_at": 1}, sort=[("created_at", 1)])
        first_d = max(f, _et(first["created_at"]).isoformat()) if first else f
        h, hrows = await headline(db, f, t, kind, names)
        led, _, vis = await ledger(f, t, cat, tab, names)
        st, _, st_out = await statement(db, f, t, kind, tab, first_d)
        ir, _ = await invoice_report(db, f, t, kind, tab, by_norm)
        all_cat = await FLOW["card_rows"](f, t, {"type": {"$not": {"$regex": "^(archive_|assessment)"}}}) if kind else []
        why = await reasons(db, f, t, bucket, kind, cat, tab, all_cat, vis, hrows, names, st_out)
        await db.fin_audit_log.insert_one({"id": new_id(), "action": "finance_report_source_check", "by": actor(user), "at": now(),
                                           "params": {"tab": tab, "month": month, "week": week, "start": start, "end": end, "from": f, "to": t}})
        return {"tab": tab, "tab_label": tlabel, "date_from": f, "date_to": t, "timezone": str(ET), "ran_at": now(),
                "numbers": {"headline": h, "ledger": led, "statement": st, "invoice_report": ir}, "verdict": verdict(h, led, st, ir), "reasons": why}

    return r
