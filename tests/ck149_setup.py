"""iteration_149 UI setup/cleanup: Z-Andrew draft with 10 saved answers, every to-do area noted except one."""
import os, sys, json, requests
from pymongo import MongoClient
API = os.environ["REACT_APP_BACKEND_URL"].rstrip("/") + "/api"
ANDREW = "deca1816-c1e9-46b7-8105-fec506831842"
env = dict(l.strip().split("=", 1) for l in open("/app/backend/.env") if "=" in l and not l.startswith("#"))
db = MongoClient(env["MONGO_URL"].strip('"'))[env["DB_NAME"].strip('"')]


def cleanup():
    ck = [c["id"] for c in db.re_checkins.find({"resident_id": ANDREW}, {"id": 1})]
    po = [p["id"] for p in db.fin_session_payouts.find({"$or": [{"checkin_id": {"$in": ck}}, {"resident_ids": ANDREW, "source": "weekly_checkin"}]}, {"id": 1})]
    db.fin_transactions.delete_many({"reference_id": {"$in": po}})
    db.fin_session_payouts.delete_many({"id": {"$in": po}})
    db.re_checkin_answers.delete_many({"checkin_id": {"$in": ck}})
    db.re_checkins.delete_many({"resident_id": ANDREW})
    print("cleaned", ck)


if sys.argv[1:] == ["cleanup"]:
    cleanup(); sys.exit()
cleanup()
tok = requests.post(f"{API}/auth/login", json={"email": "qa.sa@theexchangealliance.org", "password": "QaSuper2026!x"}).json()["token"]
s = requests.Session(); s.headers["Authorization"] = f"Bearer {tok}"
r = s.post(f"{API}/re/checkins", json={"resident_id": ANDREW, "checkin_date": "2026-10-14", "employment_status": "employed_full_time", "mood_rating": 4})
cid = r.json()["id"]
assert s.patch(f"{API}/re/checkins/{cid}", json={"answers": [{"no": n, "option": "a"} for n in range(1, 11)]}).status_code == 200
areas = s.get(f"{API}/re/checkins/{cid}/areas").json()["areas"]
todo = [a["key"] for a in areas if not a["ok"]]
left = todo[-1]
s.patch(f"{API}/re/checkins/{cid}/area-notes", json={"notes": {k: "TEST_ noted by QA" for k in todo[:-1]}})
print(json.dumps({"cid": cid, "todo": todo, "left": left}))
