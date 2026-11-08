import os, requests, json
B = os.environ["REACT_APP_BACKEND_URL"].rstrip("/")
s = requests.Session()
r = s.post(f"{B}/api/auth/sign-in", json={"identifier": "qa.sa@theexchangealliance.org", "pin": "246810"})
tok = r.json().get("token") or r.json().get("access_token")
s.headers["Authorization"] = f"Bearer {tok}"
d = s.get(f"{B}/api/fin/flow/dues/83712329-d7ad-4e64-be95-c88ffc8380ee", timeout=180).json()
print([k for k in d])
for w in d.get("weeks_detail", []):
    if w["week_ending"] >= "2026-06-01":
        print(w["week_ending"], "pc", w.get("paycheck_logged"), "rent", w.get("rent_paid"), "cm", w.get("cm_paid"), "inv", [(i["number"], i["amount"]) for i in w.get("invoices", [])],
              "pcs", [(p["paycheck_id"][:8], p["gross"]) for p in w.get("paychecks_went", [])], "src", w.get("source"), "pend", w.get("rent_pending"), w.get("cm_pending"), "old", w.get("old_rent"), w.get("old_cm"), "hold", w.get("hold_rent"), w.get("gap_rent"), "nil", w.get("not_in_ledger"), "aw", w.get("awaiting"), "refs", [(r.get("kind"), r.get("label")) for r in w.get("refs", [])])
