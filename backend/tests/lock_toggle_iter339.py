"""Iter339 helper: lock/unlock staff doc as SA, print tokens. Usage: lock|unlock|status|tokens"""
import os
import sys

import pymongo
import requests
from dotenv import load_dotenv

load_dotenv("/app/backend/.env")
load_dotenv("/app/frontend/.env")
BASE = os.environ["REACT_APP_BACKEND_URL"].rstrip("/")
LID = "5f521e6b-641c-47bc-a3c9-51b191dcfa03"
db = pymongo.MongoClient(os.environ["MONGO_URL"])[os.environ["DB_NAME"]]


def tok(ident, pin):
    r = requests.post(f"{BASE}/api/auth/sign-in", json={"identifier": ident, "pin": pin}, timeout=30)
    r.raise_for_status()
    d = r.json()
    return d.get("token") or d.get("access_token")


cmd = sys.argv[1]
sa = tok("qa.sa@theexchangealliance.org", "246810")
H = {"Authorization": f"Bearer {sa}"}
if cmd in ("lock", "unlock"):
    r = requests.patch(f"{BASE}/api/docs/library/{LID}", json={"lock_access": cmd == "lock"}, headers=H, timeout=30)
    print(cmd, r.status_code, r.text[:200])
elif cmd == "unlockall":
    for d in db.doc_library.find({"lock_access": True}, {"id": 1}):
        r = requests.patch(f"{BASE}/api/docs/library/{d['id']}", json={"lock_access": False}, headers=H, timeout=30)
        print("unlock", d["id"], r.status_code)
elif cmd == "tokens":
    st = tok("test.iter338.staff@theexchangealliance.org", "975310")
    open("/tmp/iter339_tokens", "w").write(f"{sa}\n{st}\n")
    print("ok")
print("locked count", db.doc_library.count_documents({"lock_access": True}))
if cmd == "status":
    st = tok("test.iter338.staff@theexchangealliance.org", "975310")
    me = requests.get(f"{BASE}/api/docs/me", headers={"Authorization": f"Bearer {st}"}, timeout=30).json()
    print("staff locked", me.get("locked"), [(x["title"], x["status"], x.get("locks_access")) for x in me.get("documents", [])])
    me2 = requests.get(f"{BASE}/api/docs/me", headers=H, timeout=30).json()
    print("SA locked", me2.get("locked"))
