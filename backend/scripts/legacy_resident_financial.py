"""Legacy Financial import for one resident (records only, NO ledger rows: the ledger already holds the money).
paychecks → fin_paychecks (verified/locked; duplicates and future-dated ones are flagged for review),
savings_withdrawal_requests → fin_savings_requests (approved history), case_session_payouts → fin_legacy_session_payouts
(history only), plus a gross-pay comparison in fin_legacy_summaries. Re-running adds nothing. Usage: python ... <rid>"""
import json
import os
import sys
import uuid
from datetime import date, datetime, timedelta, timezone

from dotenv import load_dotenv
from pymongo import MongoClient

load_dotenv("/app/backend/.env")
db = MongoClient(os.environ["MONGO_URL"])[os.environ["DB_NAME"]]
PORTAL = json.load(open("/app/backend/legacy_cache/old_portal_balances.json"))
USERS = {u["id"]: u for u in json.load(open("/app/backend/legacy_cache/users_export.json"))["documents"]}
SYS = {"id": None, "name": "legacy migration", "email": None}
SRC = "legacy exchange-landing"


def staff(uid):
    u = USERS.get(uid) or {}
    return {"id": None, "name": u.get("name") or uid, "email": u.get("email")}


def entry(to, note):
    return {"at": datetime.now(timezone.utc).isoformat(), "actor": SYS, "from_status": None, "to_status": to, "note": note}


def flags(live: list, today: str) -> dict:
    out, by_date = {}, {}
    for p in live:
        by_date.setdefault(p["pay_period_friday"], []).append(p)
    for d, rows in by_date.items():
        for p in sorted(rows, key=lambda x: x["created_at"])[:-1]:
            out[p["id"]] = f"Duplicate pay period {d}: a later paycheck exists for the same Friday. Review before approving."
    for p in live:
        if p["pay_period_friday"] > today:
            out[p["id"]] = f"Pay period {p['pay_period_friday']} is in the future. Review before approving."
    return out


def paycheck(p: dict, rid: str, flag: str, now: str) -> dict:
    end = p["pay_period_friday"]
    split = {"tithe": p.get("tithe") or 0.0, "rent": p.get("rent_paid") or 0.0, "case_management": p.get("cm_paid") or 0.0,
             "savings": p.get("allocated_to_savings") or 0.0, "checking": p.get("allocated_to_checking") or 0.0}
    status = "flagged" if flag else "verified"
    return {
        "id": str(uuid.uuid4()), "resident_id": rid, "pay_period_start": (date.fromisoformat(end) - timedelta(days=6)).isoformat(),
        "pay_period_end": end, "employer": p.get("source_employer_name") or "", "gross_amount": round(p["gross_pay"], 2),
        "source": "employer_paycheck", "split": split, "notes": flag or "Imported from the old platform · already reflected in the ledger",
        "self_reported_at": p.get("created_at"), "self_reported_by": SYS, "status": status,
        "verified_by": None if flag else SYS, "verified_at": None if flag else now, "ledger_txn_ids": [],
        "ledger_already_posted": not flag, "engine_recommendation": None, "created_at": p.get("created_at"),
        **({"flagged_by": SYS, "flagged_at": now} if flag else {}),
        "history": [entry(status, flag or "Imported · locked (money already in the ledger)")],
        "legacy_import": True,
        "legacy": {"source": SRC, "collection": "resident_financial_literacy.paychecks", "source_id": p["id"],
                   "breakdown": {k: p.get(k) for k in ("rent", "case_mgmt", "rent_paid", "cm_paid", "rent_arrears", "cm_arrears",
                                                       "paid_to_loan", "net_after_deductions", "allocated_to_checking",
                                                       "allocated_to_savings", "negotiable", "non_negotiable", "savings", "tithe")},
                   "staff_validated": p.get("staff_validated"), "staff_validated_at": p.get("staff_validated_at")},
    }


def savings_request(w: dict, now: str) -> dict:
    return {"id": str(uuid.uuid4()), "resident_id": w["resident_id"], "request_type": "withdrawal", "amount": round(w["amount"], 2),
            "reason": w.get("reason") or "", "status": "approved", "requested_at": w.get("requested_at"), "requested_by": SYS,
            "reviewed_by": staff(w.get("decided_by")), "reviewed_at": w.get("decided_at"), "review_notes": "Imported · approved on the old platform",
            "ledger_txn_ids": [], "ledger_already_posted": True, "engine_recommendation": None, "created_at": w.get("requested_at"),
            "legacy_import": True, "legacy": {"source": SRC, "collection": "savings_withdrawal_requests", "source_id": w["id"], "imported_at": now}}


def payout(p: dict, now: str) -> dict:
    return {**{k: p.get(k) for k in ("resident_id", "source", "sts_pillar_id", "sts_program_week", "session_date", "week_key",
                                     "case_manager_name", "agency_id", "amount", "amount_resident", "amount_tea", "status", "created_at")},
            "id": str(uuid.uuid4()), "legacy_status": p.get("status"), "payable": False, "legacy_import": True,
            "legacy": {"source": SRC, "collection": "case_session_payouts", "source_id": p["id"], "imported_at": now}}


def copy(dst: str, rid: str, rows: list, build) -> int:
    done = set(db[dst].distinct("legacy.source_id", {"legacy_import": True, "resident_id": rid}))
    docs = [build(x) for x in rows if x["id"] not in done]
    if docs:
        db[dst].insert_many([dict(d) for d in docs])
    return len(docs)


def log(now, rid, src, dst, read, written, skipped_deleted):
    db.sys_migration_log.insert_one({"run_id": f"financial_{src}_{rid[:8]}_{now[:19]}", "collection": src, "target_collection": dst,
                                     "records_read": read, "records_written": written, "unmatched_count": 0,
                                     "skipped_count": read - written, "skipped_deleted": skipped_deleted, "timestamp": now})


def L(name):
    return json.load(open(f"/app/backend/legacy_cache/{name}.json"))["documents"]


def sources(rid: str, live: list) -> None:
    slices = {x["paycheck_id"]: x for x in L("labor_invoice_slices") if x.get("resident_id") == rid}
    invoices = {x["id"]: x for x in L("landlord_labor_invoices")}
    cards = {x["linked_paycheck_id"]: x for x in L("life_timecards") if x.get("linked_paycheck_id")}
    linked = {t["linked_paycheck_id"] for t in db.financial_transactions.find(
        {"resident_id": rid, "deleted_at": None, "linked_paycheck_id": {"$ne": None}}, {"linked_paycheck_id": 1})}
    for p in live:
        sid, sl, tc = p.get("sa_paycheck_id"), slices.get(p.get("sa_paycheck_id")), cards.get(p.get("sa_paycheck_id"))
        if sl:
            inv = invoices.get(sl["parent_invoice_id"]) or {}
            info = {"kind": "invoice", "label": f"Labor invoice {sl['parent_short_id']} ({inv.get('status')}) · work {sl['pay_period_start']}→{sl['pay_period_end']} · {sl['hours']:g} hrs · invoice paid him ${sl['line_pay']:,.2f}",
                    "invoice_short_id": sl["parent_short_id"], "invoice_status": inv.get("status"), "work_start": sl["pay_period_start"],
                    "work_end": sl["pay_period_end"], "hours": sl["hours"], "line_pay": sl["line_pay"], "vendor": sl.get("vendor_name")}
        elif tc:
            info = {"kind": "timecard", "label": f"Timecard · work {tc['period_start']}→{tc['period_end']} · {tc['total_hours']:g} hrs · {tc.get('client_name')}",
                    "work_start": tc["period_start"], "work_end": tc["period_end"], "hours": tc["total_hours"], "vendor": tc.get("client_name")}
        elif sid:
            info = {"kind": "mirror_no_invoice", "label": f"Old-platform paycheck record · {p.get('source_employer_name') or '—'} · no matching invoice found"}
        else:
            info = {"kind": "staff_typed", "label": "Typed in by staff · no invoice or timecard behind it"}
        info["ledger_linked"] = p["id"] in linked
        db.fin_paychecks.update_one({"legacy.source_id": p["id"], "resident_id": rid}, {"$set": {"source_info": info}})


def main(rid: str) -> None:
    now, today = datetime.now(timezone.utc).isoformat(), datetime.now(timezone.utc).date().isoformat()
    lit = db.resident_financial_literacy.find_one({"resident_id": rid}, {"_id": 0}) or {"paychecks": []}
    live = [p for p in lit["paychecks"] if not p.get("deleted_at")]
    fl = flags(live, today)
    n = copy("fin_paychecks", rid, live, lambda p: paycheck(p, rid, fl.get(p["id"]), now))
    log(now, rid, "resident_financial_literacy.paychecks", "fin_paychecks", len(lit["paychecks"]), n, len(lit["paychecks"]) - len(live))
    sources(rid, live)
    print(f"paychecks: {len(lit['paychecks'])} read · {len(live)} live · {n} written · flagged {len(fl)}")
    for pid, why in fl.items():
        print("   FLAG", next(p for p in live if p["id"] == pid)["pay_period_friday"], "·", why)

    sw = [w for w in db.savings_withdrawal_requests.find({"resident_id": rid}, {"_id": 0}) if not w.get("deleted_at")]
    n = copy("fin_savings_requests", rid, sw, lambda w: savings_request(w, now))
    log(now, rid, "savings_withdrawal_requests", "fin_savings_requests", len(sw), n, 0)
    print(f"savings requests: {len(sw)} read · {n} written")

    allp = list(db.case_session_payouts.find({"resident_id": rid}, {"_id": 0}))
    sp = [p for p in allp if not p.get("deleted_at")]
    n = copy("fin_legacy_session_payouts", rid, sp, lambda p: payout(p, now))
    log(now, rid, "case_session_payouts", "fin_legacy_session_payouts", len(allp), n, len(allp) - len(sp))
    print(f"session payouts: {len(allp)} read · {n} written (history only)")

    old = PORTAL["balances"].get(rid) or {}
    gross = round(sum(p["gross_pay"] for p in live), 2)
    db.fin_legacy_summaries.update_one({"resident_id": rid}, {"$set": {
        "resident_id": rid, "source": SRC, "updated_at": now, "portal_fetched_at": PORTAL.get("fetched_at"),
        "old_portal": {k: old.get(k) for k in ("gross_earnings_all_time", "rent_paid_all_time", "case_mgt_paid_all_time",
                                               "loan_balance_current", "savings_bucket_balance", "savings_bucket_swept")},
        "live_paychecks": {"count": len(live), "gross": gross, "rent": round(sum(p.get("rent_paid") or 0 for p in live), 2),
                           "case_management": round(sum(p.get("cm_paid") or 0 for p in live), 2)},
        "gross_gap": round(gross - (old.get("gross_earnings_all_time") or 0), 2)}}, upsert=True)
    print(f"gross gap: paychecks ${gross:,.2f} vs old portal ${old.get('gross_earnings_all_time') or 0:,.2f}")


if __name__ == "__main__":
    main(sys.argv[1])
