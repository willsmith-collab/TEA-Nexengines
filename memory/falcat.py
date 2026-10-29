import os, sys, json, requests
from dotenv import load_dotenv
load_dotenv('/app/backend/.env')
H = {"Authorization": f"Bearer {os.environ['EMERGENT_LLM_KEY']}"}
B = os.environ.get("INTEGRATION_PROXY_URL", "https://integrations.emergentagent.com").rstrip("/") + "/api/v1/fal"
q = sys.argv[1]
r = requests.get(f"{B}/catalog/models", headers=H, params={"q": q, "status": "active", "limit": 10}, timeout=30)
for m in r.json().get("models", []):
    print(m.get("endpoint_id"), m.get("priceable"), m.get("denied"))
    if len(sys.argv) > 2 and m.get("endpoint_id") == sys.argv[2] and m.get("openapi"):
        comp = m["openapi"].get("components", {}).get("schemas", {})
        for k, v in comp.items():
            if "Input" in k:
                print(k, json.dumps(v.get("properties", {}))[:2500])
