# Independent hand computation of the 5 paycheck-only boxes (for box_truth verification)
import os
import sys
from datetime import date, timedelta
from collections import defaultdict
from pymongo import MongoClient

db = MongoClient(os.environ.get("MONGO_URL", "mongodb://localhost:27017"))[os.environ.get("DB_NAME", "test_database")]


def fri(d):
    return d + timedelta(days=(4 - d.weekday()) % 7)


def hand(rid):
    r = db.re_residents.find_one({"id": rid}, {"_id": 0})
    pcs = list(db.fin_paychecks.find({"resident_id": rid, "status": "verified", "archived": {"$ne": True}}, {"_id": 0}))
    rent = sum((p.get("split") or {}).get("rent") or 0 for p in pcs)
    cm = sum((p.get("split") or {}).get("case_management") or 0 for p in pcs)
    sav = sum((p.get("split") or {}).get("savings") or 0 for p in pcs)
    chk = sum((p.get("split") or {}).get("checking") or 0 for p in pcs)
    pl = sum((p.get("split") or {}).get("loan") or 0 for p in pcs)
    pw = defaultdict(float)
    for p in pcs:
        w = p.get("for_week") or p.get("pay_period_end")
        if w:
            pw[fri(date.fromisoformat(w[:10]))] += ((p.get("split") or {}).get("rent") or 0) + ((p.get("split") or {}).get("case_management") or 0)
    tx = list(db.fin_transactions.find({"resident_id": rid, "voided": {"$ne": True}, "archived": {"$ne": True}}, {"_id": 0}))
    sw = sum(t["amount"] * (1 if t["direction"] == "debit" else -1) for t in tx if t["type"] == "savings_withdrawal" and t["bucket"] == "savings")
    cw = sum(t["amount"] * (1 if t["direction"] == "debit" else -1) for t in tx if t["type"] == "withdrawal" and t["bucket"] == "checking")
    loanrows = [t for t in tx if t["bucket"] == "loan" and t["type"] in ("loan_taken", "loan_repaid")]
    refs = defaultdict(int)
    for t in loanrows:
        refs[(t["type"], t.get("reference_type"), t["direction"])] += 1
    intake = r.get("intake_date") or r.get("created_at")
    start = fri(date.fromisoformat(str(intake)[:10]))
    today = date.today()
    until = min(today, date.fromisoformat(r['archived_at'][:10])) if r.get('status') == 'archived' and r.get('archived_at') else today
    end = fri(until)
    stay, f = [], start
    while f <= end:
        stay.append(f)
        f += timedelta(days=7)
    short = sum(max(0, 300 - pw.get(w, 0)) for w in stay)
    return {"name": f"{r.get('first_name')} {r.get('last_name')}", "intake": intake, "created": r.get("created_at"), "status": r.get("status"),
            "checking": round(chk - cw, 2), "savings": round(sav - sw, 2), "escrow": round(rent, 2), "program_fee": round(cm, 2),
            "paychecks": len(pcs), "stay_weeks": len(stay), "short": short, "paycheck_loan": pl, "loan_refs": dict(refs),
            "pc_weeks_outside_stay": [str(w) for w in pw if w not in stay]}


if __name__ == "__main__":
    for rid in sys.argv[1:]:
        print(hand(rid))
