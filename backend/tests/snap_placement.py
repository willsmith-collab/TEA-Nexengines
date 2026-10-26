"""Snapshot helper for paycheck placement QA: python snap_placement.py <label> — writes /tmp/snap_<label>.json"""
import json
import os
import sys

import requests

BASE = os.environ["REACT_APP_BACKEND_URL"].rstrip("/") + "/api"
RID = "1cfca123-2931-4e58-aa8c-b5077754e48f"
s = requests.Session()
r = s.post(f"{BASE}/auth/sign-in", json={"identifier": "qa.sa@theexchangealliance.org", "pin": "246810"})
s.headers["Authorization"] = f"Bearer {r.json().get('token') or r.json().get('access_token')}"
out = {}
for tab in ("rent", "cm", "cash"):
    for m in ("2026-08", "2026-09", "2026-10"):
        x = s.get(f"{BASE}/fin/flow/source-check", params={"tab": tab, "month": m})
        out[f"sc_{tab}_{m}"] = x.json() if x.ok else {"status": x.status_code, "text": x.text[:300]}
for p in ({"month": "2026-08"}, {"month": "2026-10"}, {"week": "2026-10-30"}):
    x = s.get(f"{BASE}/fin/flow/dues", params=p)
    out["dues_" + "_".join(p.values())] = x.json() if x.ok else {"status": x.status_code, "text": x.text[:300]}
b = s.get(f"{BASE}/fin/flow/dues/{RID}").json()
out["board"] = {k: b.get(k) for k in ("line_of_credit", "rent_behind", "cm_behind", "rent_deferred", "cm_deferred")}
out["weeks"] = {w["week_ending"]: {k: w.get(k) for k in ("cm_paid", "rent_paid", "loc_paid", "week_cm_owed", "week_rent_owed", "loc_balance", "savings_to_date", "paychecks_went")} for w in b["weeks_detail"]}
json.dump(out, open(f"/tmp/snap_{sys.argv[1]}.json", "w"), indent=1, default=str)
print("saved", sys.argv[1], out["board"])
