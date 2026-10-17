# Cleanup helper: void TEST_T1 paychecks created during UI testing (iteration 96)
import os, sys, requests
BASE = os.environ["REACT_APP_BACKEND_URL"].rstrip("/")
s = requests.Session()
r = s.post(f"{BASE}/api/auth/login", json={"email": "qa.sa@theexchangealliance.org", "password": "QaSuper2026!x"})
tok = r.json().get("access_token") or r.json().get("token")
s.headers["Authorization"] = f"Bearer {tok}"
for pid in sys.argv[1:]:
    v = s.patch(f"{BASE}/api/fin/paychecks/{pid}/void", json={"notes": "TEST_T1 cleanup - test paycheck"})
    print(pid, v.status_code, v.text[:150])
