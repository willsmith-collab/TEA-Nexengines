"""Import a hoh2life export zip into the separate `hoh2life` database, unchanged.
Usage: python import_hoh2life.py <zip path or URL> [target_db]
Supports mongodump (.bson / .bson.gz) and JSON exports (array or one doc per line)."""
import gzip
import os
import subprocess
import sys
import tempfile
import urllib.request
import zipfile
from pathlib import Path

from bson import decode_file_iter, json_util
from dotenv import load_dotenv
from pymongo import MongoClient

load_dotenv(Path(__file__).resolve().parents[1] / ".env")
MONGO_URL = os.environ["MONGO_URL"]


def fetch(src: str, work: Path) -> Path:
    if src.startswith("http"):
        dest = work / "export.zip"
        urllib.request.urlretrieve(src, dest)
        return dest
    return Path(src)


def json_docs(path: Path):
    raw = (gzip.open(path, "rt") if path.suffix == ".gz" else open(path)).read().strip()
    if not raw:
        return []
    try:
        data = json_util.loads(raw)
        return data if isinstance(data, list) else [data]
    except ValueError:
        return [json_util.loads(line) for line in raw.splitlines() if line.strip()]


def coll_name(path: Path) -> str:
    name = path.name
    for ext in (".gz", ".bson", ".json", ".metadata"):
        name = name.removesuffix(ext)
    return name


def main(src: str, target: str) -> None:
    work = Path(tempfile.mkdtemp(prefix="hoh2_"))
    with zipfile.ZipFile(fetch(src, work)) as z:
        z.extractall(work / "x")
    files = [p for p in (work / "x").rglob("*") if p.is_file() and "__MACOSX" not in p.parts]
    bson_files = [p for p in files if p.name.endswith((".bson", ".bson.gz"))]
    json_files = [p for p in files if p.name.endswith((".json", ".json.gz"))
                  and ".metadata." not in p.name and p.name != "MANIFEST.json"]
    db = MongoClient(MONGO_URL)[target]

    if bson_files:
        for p in bson_files:
            gz = p.name.endswith(".gz")
            cmd = ["mongorestore", f"--uri={MONGO_URL}", f"--db={target}", f"--collection={coll_name(p)}", "--drop", str(p)]
            if gz:
                cmd.insert(1, "--gzip")
            subprocess.run(cmd, check=True, capture_output=True)
    for p in json_files:
        name = coll_name(p)
        db.drop_collection(name)
        docs = json_docs(p)
        if docs:
            db[name].insert_many(docs, ordered=False)
        else:
            db.create_collection(name)

    names = sorted(db.list_collection_names())
    total = 0
    for n in names:
        c = db[n].estimated_document_count()
        total += c
        print(f"{n}\t{c}")
    print(f"TOTAL_COLLECTIONS={len(names)} TOTAL_DOCUMENTS={total}")


if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2] if len(sys.argv) > 2 else "hoh2life")
