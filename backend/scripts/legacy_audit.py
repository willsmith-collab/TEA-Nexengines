"""Read-only audit of the legacy TEA MongoDB. Performs only find/count/list operations."""
import os, sys, json
from pymongo import MongoClient
from dotenv import load_dotenv

load_dotenv("/app/backend/.env")
legacy = MongoClient(os.environ["LEGACY_MONGO_URL"], serverSelectionTimeoutMS=15000)
target = MongoClient(os.environ["MONGO_URL"])[os.environ["DB_NAME"]]

mode = sys.argv[1] if len(sys.argv) > 1 else "dbs"
if mode == "dbs":
    try:
        print(legacy.list_database_names())
    except Exception as e:
        print("list_database_names failed:", e)
    db = legacy[os.environ["LEGACY_DB_NAME"]]
    print("collections in", db.name, ":", sorted(db.list_collection_names()))
else:
    db = legacy[mode]
    out = []
    for name in sorted(db.list_collection_names()):
        c = db[name]
        n = c.estimated_document_count()
        keys = {}
        for d in c.find({}, limit=20):
            for k in d.keys():
                keys[k] = keys.get(k, 0) + 1
        tgt = target[name].estimated_document_count() if name in target.list_collection_names() else None
        out.append({"collection": name, "count": n, "fields": list(keys)[:25], "target_count": tgt})
    print(json.dumps(out, indent=1, default=str))
