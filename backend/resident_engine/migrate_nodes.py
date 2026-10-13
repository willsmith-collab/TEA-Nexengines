"""One-time import of hoh2life's generated DACE question nodes into re_question_nodes (warm cache).
Usage: python resident_engine/migrate_nodes.py  — re-running replaces previously imported nodes only."""
import asyncio
import os
import sys
from pathlib import Path

from dotenv import load_dotenv

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
load_dotenv(Path(__file__).resolve().parents[1] / ".env")

from motor.motor_asyncio import AsyncIOMotorClient  # noqa: E402

from resident_engine.common import C, now  # noqa: E402
from resident_engine.pillar_llm import cache_key  # noqa: E402

FIELDS = ("id", "pillar_id", "program_week", "queue_tier", "educational_prompt", "question_text", "options",
          "generated_by", "generated_at", "usage_count", "status")


async def main() -> None:
    client = AsyncIOMotorClient(os.environ["MONGO_URL"])
    src, dst = client[os.environ.get("HOH2_LOCAL_DB") or "hoh2life"], client[os.environ["DB_NAME"]]
    await dst[C["question_nodes"]].delete_many({"source": "hoh2life"})
    docs = []
    for n in await src.sts_question_nodes.find({"deleted_at": None}).to_list(10000):
        doc = {k: n.get(k) for k in FIELDS}
        slice_ = {"pace_status": "ON_TRACK"}
        doc.update(template_id="TEMPLATE_v1", profile_slice=slice_, source="hoh2life", imported_at=now(),
                   usage_count=int(n.get("usage_count") or 0), status=n.get("status") or "draft",
                   cache_key=cache_key("TEMPLATE_v1", n["pillar_id"], int(n["program_week"]), slice_))
        docs.append(doc)
    if docs:
        await dst[C["question_nodes"]].insert_many(docs)
    weeks = sorted({d["program_week"] for d in docs})
    print(f"imported {len(docs)} nodes · weeks {weeks[0] if weeks else '-'}–{weeks[-1] if weeks else '-'} · "
          f"{len({d['cache_key'] for d in docs})} distinct cache keys")


if __name__ == "__main__":
    asyncio.run(main())
