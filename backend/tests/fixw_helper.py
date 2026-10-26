"""Helper for Fix-this-week testing (iteration 231): login and print Amber's state."""
import os
import sys
import json
import requests

BASE = os.environ["REACT_APP_BACKEND_URL"].rstrip("/") + "/api"
RID = "1cfca123-2931-4e58-aa8c-b5077754e48f"


def tok():
    r = requests.post(f"{BASE}/auth/sign-in", json={"identifier": "qa.sa@theexchangealliance.org", "pin": "246810"})
    r.raise_for_status()
    d = r.json()
    return d.get("token") or d.get("access_token")


def H():
    return {"Authorization": f"Bearer {tok()}"}


def state(h):
    b = requests.get(f"{BASE}/fin/residents/{RID}/balances", headers=h).json()["balances"]
    d = requests.get(f"{BASE}/fin/flow/dues/{RID}", headers=h).json()
    rows = {w["week_ending"]: w for w in d["weeks_detail"]}
    return b, d, rows


if __name__ == "__main__":
    h = H()
    b, d, rows = state(h)
    print("balances", json.dumps(b))
    print("line_of_credit", d.get("line_of_credit"))
    for wk in sys.argv[1:] or ["2026-10-23", "2026-10-30", "2026-08-07"]:
        w = rows.get(wk)
        print(wk, {k: w.get(k) for k in ("due", "week_rent_owed", "week_cm_owed", "loc_owed", "paycheck_logged", "rent_deferred", "cm_deferred", "rent_paid", "cm_paid", "cash_in_hand")} if w else None)
