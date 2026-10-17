# Seed for iteration 100 UI tests: TEST_ resident with a pending paycheck (and a verified one) + held archived funds resident
import os, uuid, json, requests
B = os.environ["REACT_APP_BACKEND_URL"].rstrip("/") + "/api"
t = requests.post(f"{B}/auth/login", json={"email": "qa.sa@theexchangealliance.org", "password": "QaSuper2026!x"}).json()
tok = t.get("token") or t.get("access_token")
H = {"Authorization": f"Bearer {tok}"}
out = {"token": tok}
r = requests.post(f"{B}/re/residents", headers=H, json={"first_name": "TEST_UIArch", "last_name": uuid.uuid4().hex[:5]}).json()
rid = r["id"]; out["rid"] = rid
pc = requests.post(f"{B}/fin/paychecks", headers=H, json={"resident_id": rid, "pay_period_start": "2026-01-01", "pay_period_end": "2026-01-14", "employer": "TEST_Pending", "gross_amount": 50, "split": {"savings": 20, "checking": 30}}).json()
out["pending_pc"] = pc["id"]
pc2 = requests.post(f"{B}/fin/paychecks", headers=H, json={"resident_id": rid, "pay_period_start": "2026-01-15", "pay_period_end": "2026-01-28", "employer": "TEST_Verified", "gross_amount": 100, "split": {"savings": 40, "checking": 60}}).json()
requests.patch(f"{B}/fin/paychecks/{pc2['id']}/verify", headers=H)
out["verified_pc"] = pc2["id"]
# funds resident
r2 = requests.post(f"{B}/re/residents", headers=H, json={"first_name": "TEST_UIFunds", "last_name": uuid.uuid4().hex[:5]}).json()
out["rid2"] = r2["id"]
p3 = requests.post(f"{B}/fin/paychecks", headers=H, json={"resident_id": r2["id"], "pay_period_start": "2026-01-01", "pay_period_end": "2026-01-14", "employer": "TEST", "gross_amount": 10, "split": {"savings": 4, "checking": 6}}).json()
requests.patch(f"{B}/fin/paychecks/{p3['id']}/verify", headers=H)
a = requests.post(f"{B}/re/residents/{r2['id']}/archive", headers=H, json={"reason": "lost_contact"}).json()
out["swept"] = a.get("closed", {}).get("moved_to_archived_funds")
f = requests.get(f"{B}/fin/archived-funds", headers=H).json()
out["fund_ids"] = [x["id"] for x in f["funds"] if x["resident_id"] == r2["id"]]
out["held_total"] = f["held_total"]
json.dump(out, open("/tmp/iter100.json", "w"))
print({k: v for k, v in out.items() if k != "token"})
