# Snapshot of totals/endpoints for test-accounts (is_test) before/after comparison. Usage: python snapshot_test_accounts.py <outfile>
import json
import os
import sys

import requests

BASE = open("/app/frontend/.env").read().split("REACT_APP_BACKEND_URL=")[1].split()[0].rstrip("/")
ZIDS = ["a142a15d-3913-4c9c-820c-ed389613c8d9", "deca1816-c1e9-46b7-8105-fec506831842",
        "988b98c4-307f-495f-bda3-7bdfd2fc0680", "74490b99-3db6-46ea-b815-2989fe133349"]


def login(ident, pin):
    s = requests.Session()
    r = s.post(f"{BASE}/api/auth/sign-in", json={"identifier": ident, "pin": pin}, timeout=60)
    r.raise_for_status()
    tok = r.json().get("token") or r.json().get("access_token")
    if tok:
        s.headers["Authorization"] = f"Bearer {tok}"
    return s


def zcount(obj):
    t = json.dumps(obj)
    return sum(t.count(z) for z in ZIDS)


def main(out):
    sa = login("qa.sa@theexchangealliance.org", "246810")
    snap = {}

    def g(name, path, **params):
        r = sa.get(f"{BASE}{path}", params=params, timeout=120)
        try:
            body = r.json()
        except Exception:  # noqa: BLE001
            body = r.text[:300]
        snap[name] = {"status": r.status_code, "z_refs": zcount(body), "body": body}
        return body

    g("residents", "/api/re/residents")
    g("residents_incl", "/api/re/residents", include_tests="true")
    g("cap", "/api/nex-os/capability-metrics")
    for t in ("program", "money", "cash", "partners"):
        g(f"pulse_{t}", f"/api/desk/pulse/{t}")
    g("problems", "/api/problems")
    g("pay_source", "/api/fin/pay-source")
    g("picker", "/api/sch/residents-picker")
    g("recap", "/api/fin/recap")
    g("fin_residents", "/api/fin/residents")
    g("preview", "/api/re/test-accounts/preview")
    g("counts", "/api/re/test-accounts/counts")
    real = next((x for x in snap["residents"]["body"].get("residents", []) if x["id"] not in ZIDS and x.get("status") == "active"), None)
    snap["real_id"] = real["id"] if real else None
    if real:
        g("real_bal", f"/api/fin/residents/{real['id']}/balances")
        g("real_ledger", f"/api/fin/residents/{real['id']}/ledger")
    g("z_profile", f"/api/re/residents/{ZIDS[0]}")
    g("z_bal", f"/api/fin/residents/{ZIDS[0]}/balances")
    g("z_ledger", f"/api/fin/residents/{ZIDS[0]}/ledger")
    json.dump(snap, open(out, "w"), default=str)
    for k, v in snap.items():
        if isinstance(v, dict):
            b = v["body"]
            size = len(b) if isinstance(b, (list, dict)) else 0
            print(k, v["status"], "zrefs", v["z_refs"], "keys/len", size, (list(b.keys())[:8] if isinstance(b, dict) else ""))


if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) > 1 else "/tmp/snap.json")
