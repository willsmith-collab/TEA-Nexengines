# Extra probes: problems no_pin shape, lp_pin_attempts clearing, delegated set_login_pin vs SA target, unknown kind/id
import os, uuid, requests, json
from dotenv import load_dotenv
from pymongo import MongoClient
load_dotenv("/app/frontend/.env"); load_dotenv("/app/backend/.env")
API = os.environ["REACT_APP_BACKEND_URL"].rstrip("/") + "/api"
db = MongoClient(os.environ["MONGO_URL"])[os.environ["DB_NAME"]]
H = lambda t: {"Authorization": f"Bearer {t}"}
sa = requests.post(f"{API}/auth/sign-in", json={"identifier": "qa.sa@theexchangealliance.org", "pin": "246810"}).json()["token"]

# new resident, check no_pin listed, then set, check gone
r = requests.post(f"{API}/re/residents", headers=H(sa), json={"first_name": "TEST_LoginPin3", "last_name": "Res"}).json()
rid = r.get("id") or r["resident"]["id"]
p = requests.get(f"{API}/problems", headers=H(sa)).json()
items = p.get("problems") if isinstance(p, dict) else p
print("problems keys", list(p.keys()) if isinstance(p, dict) else type(p))
mine = [x for x in (items or []) if rid in json.dumps(x)]
print("before:", [x.get("code") or x.get("kind") or x.get("id") for x in mine])
from resident_engine.lifepass_pin import phone_hash  # noqa
import sys; sys.path.insert(0, "/app/backend")
ph = "+18435550177"
db.lp_pin_attempts.update_one({"key": f"phone:{phone_hash(ph)}"}, {"$set": {"count": 3, "locked_until": "2099-01-01T00:00:00+00:00"}}, upsert=True)
s = requests.post(f"{API}/accounts/login-pin", headers=H(sa), json={"kind": "resident", "id": rid, "login": "843-555-0177", "pin": "112233", "pin_confirm": "112233", "source": "probe"})
print("set", s.status_code, s.json())
print("lp attempts after", db.lp_pin_attempts.find_one({"key": f"phone:{phone_hash(ph)}"}, {"_id": 0, "count": 1, "locked_until": 1}))
p = requests.get(f"{API}/problems", headers=H(sa)).json()
items = p.get("problems") if isinstance(p, dict) else p
print("after:", [x.get("code") or x.get("kind") or x.get("id") for x in items if rid in json.dumps(x)])
print("pin_enc kept:", bool(db.re_residents.find_one({"id": rid}).get("pin_enc")))

# delegated staff with set_login_pin
email = f"test.loginpin.deleg+{uuid.uuid4().hex[:5]}@example.org"
u = requests.post(f"{API}/console/users", headers=H(sa), json={"name": "TEST Deleg", "email": email, "role": "staff", "staff_permissions": ["set_login_pin"], "send_email": False})
print("create deleg", u.status_code, u.json().get("user", {}).get("staff_permissions"))
uid = u.json()["user"]["id"]
print("set deleg pin", requests.post(f"{API}/accounts/login-pin", headers=H(sa), json={"kind": "staff", "id": uid, "login": email, "pin": "445566", "pin_confirm": "445566"}).status_code)
dt = requests.post(f"{API}/auth/sign-in", json={"identifier": email, "pin": "445566"}).json()["token"]
qa = db.users.find_one({"email": "qa.sa@theexchangealliance.org"})
print("deleg -> SA target (expect 403):", requests.post(f"{API}/accounts/login-pin", headers=H(dt), json={"kind": "staff", "id": qa["id"], "login": qa["email"], "pin": "999999", "pin_confirm": "999999"}).status_code)
print("deleg -> resident (expect 200):", requests.post(f"{API}/accounts/login-pin", headers=H(dt), json={"kind": "resident", "id": rid, "login": ph, "pin": "778899", "pin_confirm": "778899"}).status_code)
print("deleg GET console/users (SA-only):", requests.get(f"{API}/console/users", headers=H(dt)).status_code)
print("unknown kind:", requests.post(f"{API}/accounts/login-pin", headers=H(sa), json={"kind": "x", "id": rid, "login": ph, "pin": "778899", "pin_confirm": "778899"}).status_code)
print("unknown id:", requests.post(f"{API}/accounts/login-pin", headers=H(sa), json={"kind": "staff", "id": "nope", "login": "a@b.co", "pin": "778899", "pin_confirm": "778899"}).status_code)
print("bad phone:", requests.post(f"{API}/accounts/login-pin", headers=H(sa), json={"kind": "resident", "id": rid, "login": "123", "pin": "778899", "pin_confirm": "778899"}).status_code)
print("bad email:", requests.post(f"{API}/accounts/login-pin", headers=H(sa), json={"kind": "staff", "id": uid, "login": "nope", "pin": "778899", "pin_confirm": "778899"}).status_code)
# staff email change to an existing partner email
pe = db.par_partners.find_one({"status": "active"})["email"]
print("staff->partner email (expect 409):", requests.post(f"{API}/accounts/login-pin", headers=H(sa), json={"kind": "staff", "id": uid, "login": pe.upper(), "pin": "778899", "pin_confirm": "778899"}).status_code)
print("audit refusals count for uid:", db.sys_console_audit.count_documents({"target_id": uid, "action": "login_pin_refused"}))
print("any PIN in audit:", db.sys_console_audit.count_documents({"action": {"$in": ["login_pin_set", "login_pin_refused"]}, "$or": [{"changes.pin": {"$regex": "\\d{6}"}}]}))
requests.delete(f"{API}/console/users/{uid}", headers=H(sa))
print("RID", rid, "DELEG", uid)
