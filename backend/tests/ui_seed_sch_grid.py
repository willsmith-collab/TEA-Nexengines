"""UI seed helper for scheduler grid tests: `python ui_seed_sch_grid.py seed|clean` (temp test-sch-* residents, self-cleaning)."""
import sys
import os
sys.path.insert(0, os.path.dirname(__file__))
from test_sch_resident_grid import _db, _seed, _clean  # noqa: E402


async def _clean_ui(db):
    ids = [e["id"] async for e in db.sch_events.find({"title": {"$regex": "^TEST_"}, "assigned_resident_ids": {"$elemMatch": {"$regex": "^test-sch-"}}}, {"id": 1})]
    await db.case_session_payouts.delete_many({"session_id": {"$in": ids}})
    await db.sch_audit_log.delete_many({"event_id": {"$in": ids}})
    await _clean(db)

if __name__ == "__main__":
    if sys.argv[1] == "seed":
        _db(_clean)
        _db(_seed)
    else:
        _db(_clean_ui)
    print("ok", sys.argv[1])
