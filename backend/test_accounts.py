"""Test accounts: ONE flag (re_residents.is_test) hides test residents and everything that belongs to them from every total, list and
report — applied once, at the database layer, so no report does its own check. Rows are never edited or deleted, only filtered on read.

Reads that target one record (an `id`, `resident_id` or `person_id` equality) are never filtered, so staff can still open and test with a
test account. A request can opt in to see test residents with `include_tests()` (super admin 'Show test accounts')."""
import asyncio
import contextvars
import logging

logger = logging.getLogger(__name__)

_IDS: set = set()
_INCLUDE = contextvars.ContextVar("tea_include_tests", default=False)
RESIDENT_KEY = {  # collection → field holding the resident id
    "fin_transactions": "resident_id", "fin_paychecks": "resident_id", "fin_invoice_lines": "resident_id", "fin_penalties": "resident_id",
    "fin_fund_requests": "resident_id", "fin_savings_requests": "resident_id", "fin_dues_deferrals": "resident_id", "fin_dues_week_fixes": "resident_id",
    "fin_pc_placement": "resident_id", "fin_expected_paychecks": "resident_id", "fin_loans": "resident_id", "fin_session_payouts": "resident_id",
    "fin_pay_source_pins": "resident_id", "case_session_payouts": "resident_id", "re_pillar_assignments": "resident_id",
    "re_conduct_ledger": "resident_id", "conduct_demerit_ledger": "resident_id", "re_check_ins": "resident_id", "re_weekly_checkins": "resident_id",
    "re_incidents": "resident_id", "par_assignments": "resident_id", "document_signatures": "resident_id", "doc_requests": "person_id",
    "resident_pdf_vault": "resident_id", "re_homework_tasks": "resident_id", "re_touchpoint_sessions": "resident_id",
    "re_room_assignments": "resident_id", "re_case_notes": "resident_id", "re_phase_history": "resident_id",
}


FILTERED = {*RESIDENT_KEY, "re_residents", "sch_events"}


def test_ids() -> set:
    return set(_IDS)


def is_test_resident(rid: str) -> bool:
    return rid in _IDS


def include_tests(on: bool = True):
    return _INCLUDE.set(on)


def real_residents_filter(field: str = "resident_id") -> dict:
    """The one shared helper: a Mongo filter that drops test residents' rows."""
    if field == "re_residents":
        return {"is_test": {"$ne": True}}
    return {field: {"$nin": list(_IDS)}} if _IDS else {}


async def refresh(db) -> None:
    global _IDS
    raw = db._raw if isinstance(db, FilteredDB) else db
    _IDS = set(await raw.re_residents.distinct("id", {"is_test": True}))


async def refresher(db) -> None:
    while True:
        try:
            await refresh(db)
        except Exception as e:  # noqa: BLE001
            logger.warning(f"test account refresh failed: {e}")
        await asyncio.sleep(60)


def _targets_one(q: dict, field: str) -> bool:
    for k in ("id", field):
        v = q.get(k)
        if isinstance(v, str):
            return True
    return False


def _flt(name: str, q):
    if _INCLUDE.get() or not isinstance(q, dict):
        return q
    if name == "sch_events":  # events stay; ones assigned ONLY to test residents drop out of lists and counts
        if not _IDS or _targets_one(q, "assigned_resident_ids"):
            return q
        ids = list(_IDS)
        extra = {"$or": [{"assigned_resident_ids": {"$exists": False}}, {"assigned_resident_ids": {"$size": 0}}, {"assigned_resident_ids": {"$elemMatch": {"$nin": ids}}}]}
        return {"$and": [q, extra]} if q else extra
    if name == "re_residents":
        return q if _targets_one(q, "id") else ({"$and": [q, {"is_test": {"$ne": True}}]} if q else {"is_test": {"$ne": True}})
    field = RESIDENT_KEY.get(name)
    if not field or not _IDS or _targets_one(q, field):
        return q
    extra = {field: {"$nin": list(_IDS)}}
    return {"$and": [q, extra]} if q else extra


class FilteredCollection:
    def __init__(self, coll):
        self._c = coll

    def __getattr__(self, a):
        return getattr(self._c, a)

    def __getitem__(self, k):
        return FilteredCollection(self._c[k])

    def find(self, filter=None, *a, **k):  # noqa: A002
        return self._c.find(_flt(self._c.name, filter or {}), *a, **k)

    def find_one(self, filter=None, *a, **k):  # noqa: A002
        return self._c.find_one(_flt(self._c.name, filter or {}), *a, **k)

    def count_documents(self, filter, *a, **k):  # noqa: A002
        return self._c.count_documents(_flt(self._c.name, filter), *a, **k)

    def distinct(self, key, filter=None, *a, **k):  # noqa: A002
        return self._c.distinct(key, _flt(self._c.name, filter or {}), *a, **k)

    def aggregate(self, pipeline, *a, **k):
        first = pipeline[0].get("$match") if pipeline and isinstance(pipeline[0], dict) else None
        f = _flt(self._c.name, first if first is not None else {})
        if f is not (first if first is not None else {}) and f != (first or {}):
            pipeline = [{"$match": f}, *(pipeline[1:] if first is not None else pipeline)]
        return self._c.aggregate(pipeline, *a, **k)


class FilteredDB:
    def __init__(self, raw):
        object.__setattr__(self, "_raw", raw)

    def __getattr__(self, a):
        v = getattr(self._raw, a)
        return FilteredCollection(v) if a in FILTERED else v

    def __getitem__(self, k):
        v = self._raw[k]
        return FilteredCollection(v) if k in FILTERED else v
