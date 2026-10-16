"""Work-week duplicate check for legacy paychecks. Each live paycheck gets a work week: invoice line (labor_invoice_slices) or
timecard dates when it was made from one; typed-in paychecks pay the 7 days ending the day before payday. Paychecks whose
work weeks overlap are likely duplicates (he worked one job). Usage: python legacy_paycheck_dupes.py → report for all residents."""
import json
import os
import sys
from datetime import date, timedelta

from dotenv import load_dotenv
from pymongo import MongoClient

load_dotenv("/app/backend/.env")
db = MongoClient(os.environ["MONGO_URL"])[os.environ["DB_NAME"]]
CACHE = "/app/backend/legacy_cache"
REPORT = "/app/memory/paycheck_duplicate_report.md"


def _load(name):
    return json.load(open(f"{CACHE}/{name}.json"))["documents"]


SLICES = {x["paycheck_id"]: x for x in _load("labor_invoice_slices") if x.get("paycheck_id")}
CARDS = {x["linked_paycheck_id"]: x for x in _load("life_timecards") if x.get("linked_paycheck_id")}


def work_week(p: dict):
    sid = p.get("sa_paycheck_id")
    if sid in SLICES:
        s = SLICES[sid]
        return "invoice", s["pay_period_start"], s["pay_period_end"], f"invoice {s['parent_short_id']} · {s.get('vendor_name') or '—'}"
    if sid in CARDS:
        c = CARDS[sid]
        return "timecard", c["period_start"], c["period_end"], "timecard"
    if sid:
        return "mirror", None, None, "old-platform record, no invoice"
    pay = date.fromisoformat(p["pay_period_friday"])
    return "typed", (pay - timedelta(days=7)).isoformat(), (pay - timedelta(days=1)).isoformat(), "typed in by staff"


def _vendor(p: dict):
    s = SLICES.get(p.get("sa_paycheck_id")) or {}
    c = CARDS.get(p.get("sa_paycheck_id")) or {}
    return (s.get("vendor_name") or c.get("client_name") or p.get("source_employer_name") or "").strip().lower()


def ledger_linked(rid: str) -> set:
    return set(db.financial_transactions.distinct("linked_paycheck_id", {"resident_id": rid, "deleted_at": None}))


def find_duplicates(rid: str, live: list) -> dict:
    """Returns {paycheck_id: note} for paychecks to flag."""
    posted = ledger_linked(rid)
    rows = [(p, *work_week(p)) for p in live]
    rows = [r for r in rows if r[2]]
    flags = {}
    for i, (a, ka, sa, ea, la) in enumerate(rows):
        for b, kb, sb, eb, lb in rows[i + 1:]:
            days = (min(date.fromisoformat(ea), date.fromisoformat(eb)) - max(date.fromisoformat(sa), date.fromisoformat(sb))).days + 1
            if days < min(4, (date.fromisoformat(ea) - date.fromisoformat(sa)).days + 1, (date.fromisoformat(eb) - date.fromisoformat(sb)).days + 1):
                continue
            if ka != "typed" and kb != "typed" and _vendor(a) != _vendor(b):
                continue
            pair = [(a, ka, sa, ea, la), (b, kb, sb, eb, lb)]
            typed = [x for x in pair if x[1] == "typed"]
            targets = [x for x in pair if x[1] != "typed"] if len(typed) == 1 else pair
            for t in targets:
                other = b if t[0] is a else a
                money = "Its money is in the ledger; post a correction before voiding." if t[0]["id"] in posted else "Never posted to the ledger: voiding changes no balance."
                flags[t[0]["id"]] = (f"Likely duplicate: overlaps work week {t[2]}→{t[3]} as the {other['pay_period_friday']} paycheck "
                                     f"({work_week(other)[3]}, ${other['gross_pay']:,.2f}). {money}")
    return flags


def report() -> None:
    residents = {r["id"]: f"{r.get('first_name', '')} {r.get('last_name', '')}".strip() for r in db.re_residents.find({}, {"id": 1, "first_name": 1, "last_name": 1})}
    lines, total, people = ["# Paycheck duplicate check (work weeks) · preview data", ""], 0, 0
    for lit in db.resident_financial_literacy.find({}, {"_id": 0, "resident_id": 1, "paychecks": 1}):
        live = [p for p in lit.get("paychecks") or [] if not p.get("deleted_at")]
        flags = find_duplicates(lit["resident_id"], live)
        if not flags:
            continue
        people += 1
        total += len(flags)
        lines.append(f"## {residents.get(lit['resident_id'], lit['resident_id'])} · {len(flags)} flagged of {len(live)} live")
        for p in sorted(live, key=lambda p: p["pay_period_friday"]):
            if p["id"] in flags:
                lines.append(f"- {p['pay_period_friday']} · ${p['gross_pay']:,.2f} · {work_week(p)[3]} — {flags[p['id']]}")
        lines.append("")
    lines.insert(2, f"**{total} likely duplicates across {people} residents.**\n")
    open(REPORT, "w").write("\n".join(lines))
    print(f"{total} flagged across {people} residents → {REPORT}")


if __name__ == "__main__":
    report() if len(sys.argv) == 1 else print(json.dumps(find_duplicates(sys.argv[1], [
        p for p in db.resident_financial_literacy.find_one({"resident_id": sys.argv[1]})["paychecks"] if not p.get("deleted_at")]), indent=1))
