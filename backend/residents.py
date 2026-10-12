"""
residents.py — Read-only Resident Engine data pipeline.

Primary DB: whatever MongoDB `HOH2_MONGO_URL` + `HOH2_DB_NAME` env vars point at
(the hoh2life production database once that URI is wired in).

Fallback: the preview pod's local MongoDB (seeded with sample residents for
development). This way the Resident Engine always has data to render.

READ ONLY — this module never writes to the Hoh2life source. The only writes
happen against the preview fallback collection used for seeding.
"""
import os
from datetime import datetime, timezone
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException
from motor.motor_asyncio import AsyncIOMotorClient


# ------- source resolution --------------------------------------------------
_HOH2_URI = os.environ.get("HOH2_MONGO_URL", "").strip()
_HOH2_DB = os.environ.get("HOH2_DB_NAME", "").strip()
_HOH2_COLL = os.environ.get("HOH2_RESIDENTS_COLLECTION", "residents").strip() or "residents"

_hoh2_client: Optional[AsyncIOMotorClient] = None
_hoh2_db = None


def _hoh2_source(local_db):
    """Return (db, collection_name, source_label). Prefers the external hoh2life
    URI; falls back to the preview-pod local DB when the env var is empty."""
    global _hoh2_client, _hoh2_db
    if _HOH2_URI:
        if _hoh2_client is None:
            _hoh2_client = AsyncIOMotorClient(_HOH2_URI)
            _hoh2_db = _hoh2_client[_HOH2_DB] if _HOH2_DB else _hoh2_client.get_default_database()
        return _hoh2_db, _HOH2_COLL, "hoh2life"
    return local_db, _HOH2_COLL, "preview"


def _project(doc: dict) -> dict:
    """Flatten each hoh2life resident doc into the minimal shape the Resident
    Engine table needs. Tolerates several schema variants (name/full_name,
    status/current_status, id/resident_id/_id)."""
    name = (doc.get("name") or doc.get("full_name")
            or " ".join(filter(None, [doc.get("first_name"), doc.get("last_name")]))
            or doc.get("display_name") or "—")
    rid = (doc.get("resident_id") or doc.get("id") or doc.get("ucms_id")
           or str(doc.get("_id") or "")[-8:])
    status = (doc.get("status") or doc.get("current_status") or doc.get("phase")
              or doc.get("stage") or "—")
    phase = doc.get("phase") or doc.get("stage")
    bed = doc.get("bed") or doc.get("bed_assignment") or doc.get("room")
    intake = doc.get("intake_date") or doc.get("admitted_at") or doc.get("created_at")
    return {"name": name, "resident_id": str(rid), "status": status,
            "phase": phase, "bed": bed, "intake_date": intake}


def build_residents_router(local_db, get_current_user):
    router = APIRouter(prefix="/admin/residents", tags=["residents"])

    @router.get("")
    async def list_residents(limit: int = 200, user=Depends(get_current_user)):  # noqa: ARG001
        if limit < 1 or limit > 1000:
            raise HTTPException(status_code=400, detail="limit must be 1-1000")
        db, coll, source = _hoh2_source(local_db)
        docs = await db[coll].find({}).limit(limit).to_list(limit)
        return {
            "source": source,
            "count": len(docs),
            "residents": [_project(d) for d in docs],
            "connection": {
                "env_set": bool(_HOH2_URI),
                "db_name": _HOH2_DB or "(default)" if _HOH2_URI else "preview-local",
                "collection": coll,
            },
        }

    return router


async def seed_sample_residents(local_db):
    """Idempotently seed a handful of sample residents into the PREVIEW DB so the
    Resident Engine renders real data in development. Never seeds when
    HOH2_MONGO_URL is set (we don't want to write to the production source)."""
    if _HOH2_URI:
        return
    coll = local_db[_HOH2_COLL]
    if await coll.count_documents({}) > 0:
        return
    now = datetime.now(timezone.utc).isoformat()
    SAMPLE = [
        ("Marcus Hale",     "TEA-00142", "Phase 02 · Sanctuary",   "Pillar",   "B-14", "2025-11-02"),
        ("Darnell Pierce",  "TEA-00188", "Phase 03 · Career",      "Career",   "C-07", "2025-07-18"),
        ("Jamal Reyes",     "TEA-00205", "Phase 01 · Triage",      "Triage",   "A-02", "2026-02-10"),
        ("Victor Osei",     "TEA-00176", "Phase 02 · Sanctuary",   "Pillar",   "B-21", "2025-09-25"),
        ("Terrance Boyd",   "TEA-00219", "Phase 01 · Triage",      "Triage",   "A-05", "2026-02-14"),
        ("Elijah Carter",   "TEA-00163", "Phase 02 · Sanctuary",   "Pillar",   "B-09", "2025-10-14"),
        ("Deon Washington", "TEA-00128", "Phase 03 · Career",      "Career",   "C-02", "2025-05-30"),
        ("Isaiah Monroe",   "TEA-00231", "Phase 01 · Triage",      "Triage",   "A-11", "2026-02-16"),
        ("Carl Brantley",   "TEA-00151", "Phase 02 · Sanctuary",   "Pillar",   "B-04", "2025-12-01"),
        ("Luther Grimes",   "TEA-00197", "Phase 03 · Career",      "Career",   "C-10", "2025-08-05"),
        ("Antonio Blake",   "TEA-00210", "Phase 02 · Sanctuary",   "Pillar",   "B-18", "2026-01-07"),
        ("Reginald Owens",  "TEA-00118", "Graduated · Independent","Alumni",   None,   "2024-11-12"),
    ]
    await coll.insert_many([
        {
            "resident_id": rid, "name": name, "status": status, "phase": phase,
            "bed": bed, "intake_date": intake, "created_at": now,
        }
        for name, rid, status, phase, bed, intake in SAMPLE
    ])
