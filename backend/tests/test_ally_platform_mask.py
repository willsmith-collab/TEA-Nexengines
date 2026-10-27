# Ally OS · Platform mode: resident digest PII masking (direct DB-level check)
import asyncio
import os
import sys

sys.path.insert(0, "/app/backend")
from dotenv import load_dotenv  # noqa: E402

load_dotenv("/app/backend/.env")
from motor.motor_asyncio import AsyncIOMotorClient  # noqa: E402


def test_resident_digest_masked():
    from ally_platform import platform_context

    async def run():
        db = AsyncIOMotorClient(os.environ["MONGO_URL"])[os.environ["DB_NAME"]]
        r = await db.re_residents.find_one({"id": "test-video-qa-0001"}, {"_id": 0})
        out = await platform_context(db, "test-video-qa-0001")
        return r, out

    r, out = asyncio.run(run())
    assert r, "test resident missing"
    assert "RESIDENT ON SCREEN" in out
    print(out[-1500:])
    for k in ("first_name", "last_name", "preferred_name", "phone", "email", "mobile", "dob", "date_of_birth", "ssn"):
        v = r.get(k)
        if isinstance(v, str) and len(v) >= 3:
            assert v not in out.split("RESIDENT ON SCREEN")[1], f"{k} leaked: {v}"
