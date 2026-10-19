"""Export the preview DB to object storage so the live site can import it (SA button: Settings → Bring over preview data).
Usage: cd /app/backend && python -m scripts.export_snapshot"""
import gzip
import json
import os
import time
from datetime import datetime, timezone

import bson
from dotenv import load_dotenv
from pymongo import MongoClient

load_dotenv("/app/backend/.env")
from documents import put_object  # noqa: E402
from data_import import SKIP, SNAP_PREFIX  # noqa: E402

PART_BYTES = 2_000_000


def main():
    db = MongoClient(os.environ["MONGO_URL"])[os.environ["DB_NAME"]]
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    manifest = {"created_at": datetime.now(timezone.utc).isoformat(), "parts": [], "counts": {}}
    for name in sorted(db.list_collection_names()):
        if name in SKIP or name.startswith("system."):
            continue
        buf, n, i = bytearray(), 0, 0

        def flush():
            nonlocal buf, i
            if not buf:
                return
            path = f"{SNAP_PREFIX}/{stamp}/{name}.{i}.bson.gz"
            data = gzip.compress(bytes(buf))
            for attempt in range(4):
                try:
                    put_object(path, data, "application/gzip")
                    break
                except Exception:  # noqa: BLE001
                    if attempt == 3:
                        raise
                    time.sleep(3)
            manifest["parts"].append({"collection": name, "path": path})
            buf, i = bytearray(), i + 1

        for d in db[name].find({}):
            buf += bson.encode(d)
            n += 1
            if len(buf) >= PART_BYTES:
                flush()
        flush()
        manifest["counts"][name] = n
        print(name, n)
    put_object(f"{SNAP_PREFIX}/latest.json", json.dumps({**manifest, "stamp": stamp}).encode(), "application/json")
    print("parts", len(manifest["parts"]), "stamp", stamp)


if __name__ == "__main__":
    main()
