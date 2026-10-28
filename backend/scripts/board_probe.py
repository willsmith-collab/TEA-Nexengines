import os, sys, json
import dotenv, httpx
dotenv.load_dotenv("/app/frontend/.env")
API = os.environ["REACT_APP_BACKEND_URL"]
c = httpx.Client(timeout=120)
tok = c.post(f"{API}/api/auth/sign-in", json={"identifier": "qa.sa@theexchangealliance.org", "pin": "246810"}).json()["token"]
b = c.get(f"{API}/api/fin/flow/dues/{sys.argv[1]}", headers={"Authorization": f"Bearer {tok}"}).json()
if "detail" in b:
    print(b); sys.exit()
print(b["name"], {k: b.get(k) for k in ("rent_behind", "cm_behind", "line_of_credit", "undecided_hold")})
n = int(sys.argv[2]) if len(sys.argv) > 2 else 8
for w in b["weeks_detail"][:n]:
    print(w["week_ending"], "L" if w.get("ledger") else "-", w["source"], "rent", w["rent_paid"], "+", w["rent_pending"], "cm", w["cm_paid"], "+", w["cm_pending"], "beh", w["rent_balance"], w["cm_balance"],
          "log", w["paycheck_logged"], "cash", w["cash_in_hand"], "sav", w["savings_to_date"], "went", [(p["gross"], p["parts"], p.get("unplaced")) for p in w["paychecks_went"]],
          "old", w.get("old_rent"), w.get("old_cm"), "hold", w.get("hold_rent"), w.get("hold_cm"), "aw", w.get("awaiting"), "inv", [(i["number"], i["settled"]) for i in w["invoices"]])
