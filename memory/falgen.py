import os, sys, time, json, requests
from dotenv import load_dotenv
load_dotenv('/app/backend/.env')
B = os.environ.get("INTEGRATION_PROXY_URL", "https://integrations.emergentagent.com").rstrip("/") + "/api/v1/fal"
H = {"Authorization": f"Bearer {os.environ['EMERGENT_LLM_KEY']}", "Content-Type": "application/json"}
EP, out, payload = sys.argv[1], sys.argv[2], json.loads(sys.argv[3])
r = requests.post(f"{B}/proxy", headers={**H, "X-Fal-Target-Url": f"https://queue.fal.run/{EP}"}, json=payload, timeout=60)
print("submit", r.status_code, r.text[:300]); r.raise_for_status()
sub = r.json()
for _ in range(400):
    s = requests.get(sub["status_url"], headers=H, timeout=30).json()
    st = (s.get("status") or "").upper()
    if st in ("COMPLETED", "OK"):
        break
    if st in ("FAILED", "ERROR", "CANCELLED"):
        sys.exit(f"failed {s}")
    time.sleep(3)
res = requests.get(sub["response_url"], headers=H, timeout=60).json()
print(json.dumps(res)[:500])
a = res.get("audio") or (res.get("audio_file") or {})
open(out, "wb").write(requests.get(a["url"], timeout=180).content)
print("saved", out)
