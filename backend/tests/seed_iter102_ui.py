# Seed for iteration 102 UI tests: TEST_ resident with 2 flagged paychecks (one 'Likely duplicate', one normal). Writes /tmp/iter102.json
import os, uuid, json, requests
B = os.environ["REACT_APP_BACKEND_URL"].rstrip("/") + "/api"
t = requests.post(f"{B}/auth/login", json={"email": "qa.sa@theexchangealliance.org", "password": "QaSuper2026!x"}).json()
tok = t.get("token") or t.get("access_token")
H = {"Authorization": f"Bearer {tok}"}
ln = "Fx" + uuid.uuid4().hex[:5]
rid = requests.post(f"{B}/re/residents", headers=H, json={"first_name": "TEST_FixHelp", "last_name": ln}).json()["id"]
a = requests.post(f"{B}/fin/paychecks", headers=H, json={"resident_id": rid, "pay_period_start": "2026-05-01", "pay_period_end": "2026-05-07", "employer": "TEST_Dup", "gross_amount": 30, "split": {"savings": 30}}).json()
print(requests.patch(f"{B}/fin/paychecks/{a['id']}/flag", headers=H, json={"notes": "Likely duplicate of 2026-05-01 paycheck"}).status_code)
b = requests.post(f"{B}/fin/paychecks", headers=H, json={"resident_id": rid, "pay_period_start": "2026-05-08", "pay_period_end": "2026-05-14", "employer": "TEST_Wrong", "gross_amount": 40, "split": {"savings": 40}}).json()
print(requests.patch(f"{B}/fin/paychecks/{b['id']}/flag", headers=H, json={"notes": "TEST gross looks wrong"}).status_code)
out = {"token": tok, "rid": rid, "name": f"TEST_FixHelp {ln}", "dup_pc": a["id"], "flag_pc": b["id"]}
json.dump(out, open("/tmp/iter102.json", "w"))
print({k: v for k, v in out.items() if k != "token"})
