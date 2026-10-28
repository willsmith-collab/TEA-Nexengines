import os, sys, json, time
import dotenv, httpx
dotenv.load_dotenv("/app/frontend/.env")
API = os.environ["REACT_APP_BACKEND_URL"]
c = httpx.Client(timeout=180)
tok = c.post(f"{API}/api/auth/sign-in", json={"identifier": "qa.sa@theexchangealliance.org", "pin": "246810"}).json()["token"]
H = {"Authorization": f"Bearer {tok}"}
t = time.time()
r = c.get(f"{API}/api/fin/ledger-diff", headers=H)
print(r.status_code, round(time.time() - t, 1), "s")
d = r.json()
print({k: d[k] for k in ("cutover", "open", "open_rent_gap", "open_cm_gap")}, len(d["rows"]))
for x in d["rows"][: int(sys.argv[1]) if len(sys.argv) > 1 else 10]:
    print(x["resident"], x["week"], x["old_rent"], "->", x["new_rent"], x["old_cm"], "->", x["new_cm"], x["old_source"])
t = time.time()
b = c.get(f"{API}/api/fin/flow/dues", params={"month": "2026-10"}, headers=H)
print("board", b.status_code, round(time.time() - t, 1), "s", b.json().get("line_of_credit"), b.json().get("period", {}).get("rent_collected"))
