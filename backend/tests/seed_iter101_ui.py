# Seed for iteration 101 UI tests: TEST_ resident with a verified $100 checking paycheck and a pending one (for Edit)
import os, uuid, json, requests
B = os.environ["REACT_APP_BACKEND_URL"].rstrip("/") + "/api"
t = requests.post(f"{B}/auth/login", json={"email": "qa.sa@theexchangealliance.org", "password": "QaSuper2026!x"}).json()
tok = t.get("token") or t.get("access_token")
H = {"Authorization": f"Bearer {tok}"}
ln = "Pc" + uuid.uuid4().hex[:5]
r = requests.post(f"{B}/re/residents", headers=H, json={"first_name": "TEST_FinTab", "last_name": ln}).json()
rid = r["id"]
v = requests.post(f"{B}/fin/paychecks", headers=H, json={"resident_id": rid, "pay_period_start": "2026-06-01", "pay_period_end": "2026-06-07", "employer": "TEST", "gross_amount": 100, "split": {"checking": 100}}).json()
requests.patch(f"{B}/fin/paychecks/{v['id']}/verify", headers=H)
p = requests.post(f"{B}/fin/paychecks", headers=H, json={"resident_id": rid, "pay_period_start": "2026-06-08", "pay_period_end": "2026-06-14", "employer": "TEST_Pending", "gross_amount": 20, "split": {"savings": 20}}).json()
out = {"token": tok, "rid": rid, "name": f"TEST_FinTab {ln}", "verified_pc": v["id"], "pending_pc": p["id"]}
json.dump(out, open("/tmp/iter101.json", "w"))
print({k: v for k, v in out.items() if k != "token"})
