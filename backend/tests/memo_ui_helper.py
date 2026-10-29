# Helper for UI tests: `create N` makes N SA memos for Rebecca; `staffsession` prints portal-session token; `cleanup` archives open TEST_ memos
import os, sys, requests
BASE = os.environ["REACT_APP_BACKEND_URL"].rstrip("/")
API = f"{BASE}/api/re"
RID = "066620f1-3c8d-435b-8efa-9fed19867fa9"
r = requests.post(f"{BASE}/api/auth/sign-in", json={"identifier": "qa.sa@theexchangealliance.org", "pin": "246810"})
s = requests.Session(); d = r.json(); t = d.get("token") or d.get("access_token")
if t: s.headers["Authorization"] = f"Bearer {t}"
else: s.cookies.update(r.cookies)
cmd = sys.argv[1]
if cmd == "create":
    for i in range(int(sys.argv[2])):
        m = s.post(f"{API}/memos", json={"resident_id": RID, "subject": f"TEST_UI memo {i+1}", "body": f"TEST body number {i+1}", "send_text": False}).json()
        print(m["id"])
elif cmd == "staffsession":
    print(s.post(f"{API}/residents/{RID}/portal-session").json())
elif cmd == "uid":
    print(s.get(f"{BASE}/api/auth/me").json())
elif cmd == "cleanup":
    for m in s.get(f"{API}/memos", params={"resident_id": RID}).json()["memos"]:
        if m["subject"].startswith("TEST_"):
            print(m["id"], s.patch(f"{API}/memos/{m['id']}/archive", json={"reason": "test cleanup"}).status_code)
elif cmd == "unread":
    print(s.get(f"{API}/memos/unread-count").json())
    print(requests.get(f"{API}/portal/memos/unread", params={"token": "rp_s9xbad1CVnlM9nCKdwtrgV6TnJdEVey1QRS2Bw3yCjk"}).json()["memos"].__len__())
