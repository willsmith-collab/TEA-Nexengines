"""Dry-run placement for Amber + other active residents (read-only)."""
import json
import os

import requests

BASE = os.environ["REACT_APP_BACKEND_URL"].rstrip("/") + "/api"
RID = "1cfca123-2931-4e58-aa8c-b5077754e48f"
s = requests.Session()
r = s.post(f"{BASE}/auth/sign-in", json={"identifier": "qa.sa@theexchangealliance.org", "pin": "246810"})
s.headers["Authorization"] = f"Bearer {r.json().get('token') or r.json().get('access_token')}"
d = s.get(f"{BASE}/fin/flow/placement/{RID}").json()
print("AMBER rows:")
for x in d["rows"]:
    print(" ", x["status"], x["kind"], x["amount"], x["reference"], x["from_week"], "->", x["to_week"], "placed" if x["placed"] else "")
print("weeks:", json.dumps(d["weeks"])[:1500])
print("totals equal:", d["totals"]["before"] == d["totals"]["after"], d["totals"])
dues = s.get(f"{BASE}/fin/flow/dues", params={"month": "2026-10"}).json()
res = dues["residents"]
print("n residents", len(res), "keys", list(res[0].keys())[:15])
n = 0
for x in res:
    rid = x.get("resident_id") or x.get("id")
    if rid == RID:
        continue
    y = s.get(f"{BASE}/fin/flow/placement/{rid}")
    if not y.ok:
        print(rid, y.status_code, y.text[:200]); continue
    y = y.json()
    st = {}
    for z in y["rows"]:
        st[z["status"]] = st.get(z["status"], 0) + 1
    eq = y["totals"]["before"] == y["totals"]["after"]
    print(x.get("name") or x.get("resident_name"), rid[:8], st, "weeks changed", len(y["weeks"]), "TOTALS EQUAL" if eq else f"!!! TOTALS DIFFER {y['totals']}")
    n += 1
    if n >= 12:
        break
