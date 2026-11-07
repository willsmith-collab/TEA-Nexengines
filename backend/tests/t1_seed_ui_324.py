# Creates 2 TEST_T1 paychecks (1 pending, 1 verified no_cash) on TEST_Fin resident for UI test (iteration 324)
import os, random, uuid, requests
B = os.environ["REACT_APP_BACKEND_URL"].rstrip("/")
RID = "2cf21d2a-cc4a-4ff2-938f-9eeb471d7637"
s = requests.Session()
s.headers["Authorization"] = "Bearer " + s.post(f"{B}/api/auth/sign-in", json={"identifier": "qa.sa@theexchangealliance.org", "pin": "246810"}).json()["token"]
out = []
for i, amt in enumerate((31.11, 42.22)):
    d = f"2026-08-{10 + i:02d}"
    r = s.post(f"{B}/api/fin/paychecks", json={"entry": "paycheck_intake", "source": "outside_income", "resident_id": RID, "employer": f"TEST_T1 UI {i}",
               "pay_period_start": d, "pay_period_end": d, "gross_amount": amt, "split": {"checking": amt}, "client_token": f"TEST_T1-{uuid.uuid4()}"})
    out.append(r.json()["id"])
print(s.patch(f"{B}/api/fin/paychecks/{out[1]}/verify", json={"no_cash": True}).json()["status"])
print("PENDING", out[0]); print("VERIFIED", out[1])
