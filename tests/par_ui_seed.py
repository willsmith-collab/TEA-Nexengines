"""Seed partners+invite_urls+assignments via SA token. Writes /tmp/par_ui_ctx.json for playwright."""
import json, os, requests, time, random

BASE = os.environ.get("REACT_APP_BACKEND_URL") or open("/app/frontend/.env").read().split("REACT_APP_BACKEND_URL=")[1].split("\n")[0].strip()
SA = requests.post(f"{BASE}/api/auth/login", json={"email": "william@theexchangealliance.org", "password": "6847Wdcaj!"}).json()["token"]
H = {"Authorization": f"Bearer {SA}"}
TAG = f"TESTPARUI{random.randint(1000,9999)}"
print("TAG", TAG)

def make(ptype, suffix):
    body = {"first_name": "QA", "last_name": f"{TAG}{suffix}", "email": f"testparui_{ptype}_{suffix.lower()}_{int(time.time()*1000)%100000}@example.com", "type": ptype, "organization": f"Org {TAG}"}
    r = requests.post(f"{BASE}/api/par/partners", headers=H, json=body)
    assert r.status_code in (200,201), r.text
    rec = r.json()
    inv = requests.post(f"{BASE}/api/par/partners/{rec['id']}/invite", headers=H).json()
    return {"id": rec["id"], "email": body["email"], "type": ptype, "invite_url": inv["invite_url"]}

mentor = make("volunteer_mentor", "Mentor")
amb = make("org_ambassador", "Amb")
print("mentor", mentor)
print("amb", amb)

# fetch a resident id
res = requests.get(f"{BASE}/api/residents?status=active", headers=H).json()
resident_id = res["residents"][0]["id"] if res.get("residents") else None
print("resident_id", resident_id)

ctx = {"base": BASE, "sa_token": SA, "tag": TAG, "mentor": mentor, "amb": amb, "resident_id": resident_id}
with open("/tmp/par_ui_ctx.json", "w") as f:
    json.dump(ctx, f)
print("WROTE /tmp/par_ui_ctx.json")
