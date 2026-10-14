"""Read-only audit via the legacy export endpoint. Caches pages to /tmp/legacy_cache; no DB writes."""
import os, json, sys, collections
import requests
from bson import json_util
from pymongo import MongoClient
from dotenv import load_dotenv

load_dotenv("/app/backend/.env")
BASE = os.environ["LEGACY_EXPORT_URL"]
HDR = {"X-Export-Token": os.environ["LEGACY_EXPORT_TOKEN"]}
CACHE = "/tmp/legacy_cache"
os.makedirs(CACHE, exist_ok=True)
target = MongoClient(os.environ["MONGO_URL"])[os.environ["DB_NAME"]]
new_ids = set(target.re_residents.distinct("id"))

CANDIDATES = sys.argv[1].split(",")
RID_KEYS = ["resident_id", "participant_id", "residentId", "user_id"]


def fetch(name):
    path = f"{CACHE}/{name}.json"
    if os.path.exists(path):
        return json_util.loads(open(path).read())
    docs, page_no = [], 1
    while True:
        for attempt in range(4):
            try:
                r = requests.get(f"{BASE}/api/legacy-export/{name}", headers=HDR, params={"page": page_no, "limit": 100}, timeout=120)
                r.raise_for_status()
                break
            except requests.RequestException as e:
                if attempt == 3:
                    raise
                print(f"retry {name} p{page_no}: {e}", file=sys.stderr)
        page = json_util.loads(r.text)
        docs += page["documents"]
        page_no += 1
        if not page["has_more"] or not page["documents"]:
            break
    assert len(docs) == page["total"], f"{name}: got {len(docs)} of {page['total']}"
    open(path, "w").write(json_util.dumps(docs))
    return docs


legacy_res = fetch("residents")
legacy_res_ids = {d.get("id") for d in legacy_res} | {str(d.get("_id")) for d in legacy_res}
report = []
for name in CANDIDATES:
    docs = fetch(name)
    fields = collections.Counter(k for d in docs for k in d)
    rkey = next((k for k in RID_KEYS if fields.get(k)), None)
    if name == "residents":
        rkey = "id"
    rids = [d.get(rkey) for d in docs if rkey and d.get(rkey)]
    matched = sum(1 for x in rids if x in new_ids)
    report.append({
        "collection": name, "count": len(docs),
        "fields": [k for k, _ in fields.most_common(14)],
        "resident_key": rkey, "with_rid": len(rids), "matched_rid": matched,
        "distinct_rids": len(set(rids)), "distinct_matched": len({x for x in rids if x in new_ids}),
        "new_has_same_name": target[name].estimated_document_count() if name in target.list_collection_names() else None,
    })
print("legacy residents:", len(legacy_res), "new re_residents:", len(new_ids),
      "overlap:", len(legacy_res_ids & new_ids))
print(json.dumps(report, indent=0, default=str))
