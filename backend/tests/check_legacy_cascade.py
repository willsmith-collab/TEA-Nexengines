# Repro: creating a paycheck for one legacy line hides another legacy line of the same resident (matcher consumes the new paycheck)
import os, requests
B = os.environ["REACT_APP_BACKEND_URL"].rstrip("/") + "/api"
t = requests.post(f"{B}/auth/login", json={"email": "qa.sa@theexchangealliance.org", "password": "QaSuper2026!x"}).json()
H = {"Authorization": f"Bearer {t.get('token') or t.get('access_token')}"}
rows = requests.get(f"{B}/fin/paychecks-owed", headers=H).json()["owed"]
by = {}
for r in rows:
    if r["legacy"]:
        by.setdefault(r["resident_id"], []).append(r)
pair = next((v for v in by.values() if len(v) >= 2), None)
print("pair:", [(p["resident_name"], p["invoice_number"], p["line_pay"], p["period_start"]) for p in pair])
a, b = pair[0], pair[1]
pc = requests.post(f"{B}/fin/paychecks-owed/{a['line_id']}", headers=H)
print("create", pc.status_code)
after = {r["line_id"] for r in requests.get(f"{B}/fin/paychecks-owed", headers=H).json()["owed"]}
print("count before", len(rows), "after", len(after))
print("other line still owed:", b["line_id"] in after)
print("void", requests.patch(f"{B}/fin/paychecks/{pc.json()['id']}/void", headers=H, json={"notes": "qa test"}).status_code)
print("count restored", requests.get(f"{B}/fin/paychecks-owed", headers=H).json()["count"])
