"""Scheduler multi-resident picker + grid + group booking payouts (/api/sch/residents-picker, /api/sch/resident-grid, /api/sch/events).
Seeds temporary test-sch-* residents directly in Mongo; self-cleaning (residents, events, payouts, audit, temp resident user)."""
import asyncio
import os
import time
import uuid
from datetime import datetime, timedelta, timezone

import jwt
import pytest
import requests
from dotenv import load_dotenv
from motor.motor_asyncio import AsyncIOMotorClient

HERE = os.path.dirname(__file__)
load_dotenv(os.path.join(HERE, "..", ".env"))
load_dotenv(os.path.join(HERE, "..", "..", "frontend", ".env"))
API = f"{os.environ['REACT_APP_BACKEND_URL'].rstrip('/')}/api"
P = "test-sch-"
A, B, C3, D, X = (f"{P}a", f"{P}b", f"{P}c", f"{P}d", f"{P}x")
E = f"{P}e"  # has case_manager_id → resolved to a users name
RESUSER = f"{P}resuser"
IMPORTED_EV = f"{P}ev-imported"
EV_IDS = []
OV = {"override": True, "confirm_warnings": True, "override_reason": "test"}


def _db(fn):
    async def run():
        return await fn(AsyncIOMotorClient(os.environ["MONGO_URL"])[os.environ["DB_NAME"]])
    return asyncio.run(run())


def sign(identifier, pin):
    r = requests.post(f"{API}/auth/sign-in", json={"identifier": identifier, "pin": pin}, timeout=30)
    assert r.status_code == 200, r.text
    return {"Authorization": f"Bearer {r.json()['token']}"}


async def _seed(db):
    prop = (await db.re_properties.find_one({}, {"_id": 0, "id": 1}))["id"]
    docs = []
    for rid, st, fn in ((A, "active", "TEST_Alpha"), (B, "active", "TEST_Bravo"), (C3, "active", "TEST_Charlie"), (D, "active", "TEST_Delta"), (X, "archived", "TEST_Xray")):
        docs.append({"id": rid, "first_name": fn, "last_name": "Grid", "status": st, "current_phase": "I", "housing": {"property_id": prop},
                     "case_manager": {"name": "TEST_CM Grid"}, "created_at": datetime.now(timezone.utc).isoformat()})
    sa_u = await db.users.find_one({"email": "qa.sa@theexchangealliance.org"}, {"_id": 0, "id": 1, "name": 1})
    docs.append({"id": E, "first_name": "TEST_Echo", "last_name": "Grid", "status": "active", "current_phase": "II", "housing": {"property_id": prop},
                 "case_manager_id": sa_u["id"], "created_at": datetime.now(timezone.utc).isoformat()})
    await db.re_residents.insert_many(docs)
    await db.resident_employment_schedules.insert_one({"id": f"{P}emp-a", "resident_id": A, "week_identifier": "2026-10-26",
        "weekly_template": {"mon": {"scheduled": True, "start_time": "09:00", "end_time": "17:00"}, "tue": {"scheduled": False}}})
    await db.resident_schedule_confirmations.insert_one({"id": f"{P}conf-a", "entity_kind": "esb_shift_day", "resident_id": A,
        "shift_start_at": "2026-10-26T09:00:00", "shift_end_at": "2026-10-26T17:00:00", "status": "pending"})
    await db.resident_calendar_events.insert_many([
        {"id": f"{P}cal-a1", "resident_id": A, "title": "TEST_cal overlap", "start_at": "2026-10-26T12:00", "end_at": "2026-10-26T13:00", "deleted_at": None},
        {"id": f"{P}cal-a2", "resident_id": A, "title": "TEST_cal imported", "start_at": "2026-10-28T10:00", "end_at": "2026-10-28T11:00", "deleted_at": None}])
    await db.sch_events.insert_one({"id": IMPORTED_EV, "title": "TEST_imported ev", "event_type": "case_management", "category": "mandatory_individual",
        "status": "active", "assigned_resident_ids": [A], "assigned_staff_ids": [], "legacy_import": True,
        "legacy": {"collection": "resident_calendar_events", "source_id": f"{P}cal-a2"},
        "start_time": "2026-10-28T14:00:00+00:00", "end_time": "2026-10-28T15:00:00+00:00"})
    await db.users.insert_one({"id": RESUSER, "email": f"{RESUSER}@example.com", "name": "TEST_ResUser", "role": "resident", "status": "active"})


async def _clean(db):
    ids = EV_IDS + [IMPORTED_EV]
    ev_extra = [e["id"] async for e in db.sch_events.find({"assigned_resident_ids": {"$elemMatch": {"$regex": f"^{P}"}}}, {"id": 1})]
    ids = list(set(ids + ev_extra))
    await db.case_session_payouts.delete_many({"$or": [{"session_id": {"$in": ids}}, {"resident_id": {"$regex": f"^{P}"}}]})
    await db.sch_audit_log.delete_many({"event_id": {"$in": ids}})
    await db.sch_events.delete_many({"id": {"$in": ids}})
    await db.re_residents.delete_many({"id": {"$regex": f"^{P}"}})
    await db.resident_employment_schedules.delete_many({"id": {"$regex": f"^{P}"}})
    await db.resident_schedule_confirmations.delete_many({"id": {"$regex": f"^{P}"}})
    await db.resident_calendar_events.delete_many({"id": {"$regex": f"^{P}"}})
    await db.users.delete_many({"id": RESUSER})


@pytest.fixture(scope="module")
def ctx():
    _db(_clean)
    _db(_seed)
    sa = sign("qa.sa@theexchangealliance.org", "246810")
    par = sign("qa.partner@theexchangealliance.org", "123456")
    tok = jwt.encode({"sub": RESUSER, "email": "x", "type": "access", "iat": int(time.time()),
                      "exp": datetime.now(timezone.utc) + timedelta(hours=1)}, os.environ["JWT_SECRET"], algorithm="HS256")
    yield {"sa": sa, "par": par, "res": {"Authorization": f"Bearer {tok}"}}
    _db(_clean)


def payouts(eid):
    return _db(lambda db: db.case_session_payouts.find({"session_id": eid}, {"_id": 0}).to_list(100))


def ev_body(rids, et="case_management", day="2026-11-03", h=15, **kw):
    return {"title": "TEST_grid booking", "event_type": et, "start_time": f"{day}T{h:02d}:00:00Z", "end_time": f"{day}T{h + 1:02d}:00:00Z",
            "assigned_resident_ids": rids, **OV, **kw}


# ── Picker ─────────────────────────────────────────────
class TestPicker:
    def test_sa_only_active(self, ctx):
        r = requests.get(f"{API}/sch/residents-picker", headers=ctx["sa"], timeout=30)
        assert r.status_code == 200, r.text
        d = r.json()
        ids = {x["id"] for x in d["residents"]}
        assert {A, B, C3, D} <= ids and X not in ids
        active = set(_db(lambda db: db.re_residents.distinct("id", {"status": "active", "is_test": {"$ne": True}})))
        assert ids == active
        row = next(x for x in d["residents"] if x["id"] == A)
        assert set(row) >= {"id", "name", "house", "phase", "case_manager"} and row["name"] == "TEST_Alpha Grid" and row["phase"] == "I"
        assert row["case_manager"] == "TEST_CM Grid"
        kinds = {g["kind"] for g in d["groups"]}
        assert kinds == {"house", "case_manager", "phase"}
        for g in d["groups"]:
            assert set(g["ids"]) <= active and g["key"].startswith(g["kind"] + ":")
        cm = next(g for g in d["groups"] if g["key"] == "case_manager:TEST_CM Grid")
        assert sorted(cm["ids"]) == sorted([A, B, C3, D])
        # case_manager_id resolved to the user's name, no lumped 'Assigned' chip
        sa_name = _db(lambda db: db.users.find_one({"email": "qa.sa@theexchangealliance.org"}, {"_id": 0, "name": 1, "email": 1}))
        erow = next(x for x in d["residents"] if x["id"] == E)
        assert erow["case_manager"] == (sa_name.get("name") or sa_name.get("email")), erow
        assert not any(g["label"] == "Assigned" for g in d["groups"] if g["kind"] == "case_manager")
        assert any(g["kind"] == "case_manager" and E in g["ids"] and g["label"] == erow["case_manager"] for g in d["groups"])

    def test_partner_scoped(self, ctx):
        r = requests.get(f"{API}/sch/residents-picker", headers=ctx["par"], timeout=30)
        assert r.status_code == 200, r.text
        assert r.json()["residents"] == []  # qa.partner has no assignments

    def test_resident_forbidden(self, ctx):
        assert requests.get(f"{API}/sch/residents-picker", headers=ctx["res"], timeout=30).status_code == 403


# ── Grid ───────────────────────────────────────────────
class TestGrid:
    def _grid(self, h, ids, s="2026-10-26", e="2026-11-01"):
        return requests.get(f"{API}/sch/resident-grid", params={"resident_ids": ",".join(ids), "start": s, "end": e}, headers=h, timeout=30)

    def test_merge_sources(self, ctx):
        r = self._grid(ctx["sa"], [A, B, X])
        assert r.status_code == 200, r.text
        d = r.json()
        assert d["tz"] == "America/New_York" and d["dropped"] == [X]
        rows = {x["resident_id"]: x for x in d["residents"]}
        assert set(rows) == {A, B} and rows[B]["items"] == []
        it = rows[A]["items"]
        work = [x for x in it if x["source"] == "work"]
        cal = [x for x in it if x["source"] == "calendar"]
        evs = [x for x in it if x["source"] == "event"]
        assert len(work) == 1 and work[0]["start"] == "2026-10-26T09:00:00-04:00" and work[0]["unconfirmed"] is True and work[0]["conflict"] is True
        assert [c["id"] for c in cal] == [f"{P}cal-a1"] and cal[0]["conflict"] is True and cal[0]["start"].endswith("-04:00")
        assert [e["id"] for e in evs] == [IMPORTED_EV] and evs[0]["start"] == "2026-10-28T10:00:00-04:00" and evs[0]["conflict"] is False

    def test_range_too_long(self, ctx):
        assert self._grid(ctx["sa"], [A], "2026-10-01", "2026-11-15").status_code == 422

    def test_bad_date_422(self, ctx):
        for s0, e0 in (("26-10-2026", "2026-11-01"), ("2026-10-26", "nope"), ("2026-13-01", "2026-13-02")):
            r = self._grid(ctx["sa"], [A], s0, e0)
            assert r.status_code == 422, (s0, e0, r.status_code, r.text)

    def test_partner_unassigned_403(self, ctx):
        assert self._grid(ctx["par"], [A]).status_code == 403

    def test_partner_unassigned_real_uuid(self, ctx):
        rid = _db(lambda db: db.re_residents.find_one({"status": "active", "id": {"$not": {"$regex": f"^{P}"}}}, {"_id": 0, "id": 1}))["id"]
        r = self._grid(ctx["par"], [rid])
        assert r.status_code in (403, 404), r.text
        print("partner real uuid grid status:", r.status_code, r.text[:120])

    def test_resident_403(self, ctx):
        assert self._grid(ctx["res"], [A]).status_code == 403

    def test_all_active_fast(self, ctx):
        ids = _db(lambda db: db.re_residents.distinct("id", {"status": "active", "is_test": {"$ne": True}}))
        t = time.time()
        r = self._grid(ctx["sa"], ids)
        dt = time.time() - t
        assert r.status_code == 200, r.text
        assert len(r.json()["residents"]) == len(ids)
        print(f"grid {len(ids)} residents: {dt:.3f}s")
        assert dt < 1.5


# ── Booking + payouts ──────────────────────────────────
class TestBooking:
    def test_group_case_management_flow(self, ctx):
        h = ctx["sa"]
        r = requests.post(f"{API}/sch/events", json=ev_body([A, B, C3]), headers=h, timeout=30)
        assert r.status_code == 201, r.text
        ev = r.json()["events"][0]
        EV_IDS.append(ev["id"])
        assert r.json()["count"] == 1 and ev["assigned_resident_ids"] == [A, B, C3]
        aud = _db(lambda db: db.sch_audit_log.find_one({"event_id": ev["id"], "action": "create"}, {"_id": 0}))
        assert aud and aud["note"] == "group booking · 3 residents"
        p = payouts(ev["id"])
        assert len(p) == 3 and {x["resident_id"] for x in p} == {A, B, C3}
        for x in p:
            assert x["source"] == "sch_case_session" and x["amount"] == 75.0 and x["amount_resident"] == 31.25 and x["amount_tea"] == 43.75
            assert x["status"] == "pending" and x["payout_key"] == f"{ev['id']}:{x['resident_id']}"
        # reschedule → no new rows
        r = requests.put(f"{API}/sch/events/{ev['id']}", json=ev_body([A, B, C3], h=17), headers=h, timeout=30)
        assert r.status_code == 200, r.text
        assert len(payouts(ev["id"])) == 3
        r = requests.put(f"{API}/sch/events/{ev['id']}", json=ev_body([A, B, C3], h=17), headers=h, timeout=30)
        assert r.status_code == 200 and len(payouts(ev["id"])) == 3
        # remove C3 → 1 reversal
        r = requests.put(f"{API}/sch/events/{ev['id']}", json=ev_body([A, B], h=17), headers=h, timeout=30)
        assert r.status_code == 200, r.text
        p = payouts(ev["id"])
        rev = [x for x in p if x["source"] == "sch_case_session_reversal"]
        assert len(p) == 4 and len(rev) == 1 and rev[0]["resident_id"] == C3 and rev[0]["amount"] == -75.0
        # cancel → reversals for A, B
        r = requests.post(f"{API}/sch/events/{ev['id']}/cancel", json={"reason": "test"}, headers=h, timeout=30)
        assert r.status_code == 200, r.text
        p = payouts(ev["id"])
        rev = [x for x in p if x["source"] == "sch_case_session_reversal"]
        assert len(p) == 6 and {x["resident_id"] for x in rev} == {A, B, C3}
        assert round(sum(x["amount"] for x in p), 2) == 0

    def test_readd_after_removal(self, ctx):
        """Remove a resident then add back → net payout for that resident should be +75 (reported if not)."""
        h = ctx["sa"]
        r = requests.post(f"{API}/sch/events", json=ev_body([A, B], day="2026-11-04"), headers=h, timeout=30)
        assert r.status_code == 201, r.text
        eid = r.json()["events"][0]["id"]
        EV_IDS.append(eid)
        assert requests.put(f"{API}/sch/events/{eid}", json=ev_body([A], day="2026-11-04"), headers=h, timeout=30).status_code == 200
        assert requests.put(f"{API}/sch/events/{eid}", json=ev_body([A, B], day="2026-11-04"), headers=h, timeout=30).status_code == 200
        p = payouts(eid)
        net_b = sum(x["amount"] for x in p if x["resident_id"] == B)
        print("net payout for re-added resident:", net_b)
        assert net_b == 75.0, f"re-added resident net payout {net_b}"
        keys = sorted(x["payout_key"] for x in p if x["resident_id"] == B and x["source"] == "sch_case_session")
        assert keys == [f"{eid}:{B}", f"{eid}:{B}:1"], keys
        assert len([x for x in p if x["resident_id"] == B and x["source"] == "sch_case_session_reversal"]) == 1
        assert len(p) == 4
        # week_key from session date (2026-11-04 ET → 2026-W45), not now()
        assert {x["week_key"] for x in p} == {"2026-W45"}, {x["week_key"] for x in p}
        # re-save without change → nothing new
        assert requests.put(f"{API}/sch/events/{eid}", json=ev_body([A, B], day="2026-11-04"), headers=h, timeout=30).status_code == 200
        assert len(payouts(eid)) == 4
        # remove + re-add again → :2, net still +75
        assert requests.put(f"{API}/sch/events/{eid}", json=ev_body([A], day="2026-11-04"), headers=h, timeout=30).status_code == 200
        assert requests.put(f"{API}/sch/events/{eid}", json=ev_body([A, B], day="2026-11-04"), headers=h, timeout=30).status_code == 200
        p = payouts(eid)
        assert len(p) == 6 and sum(x["amount"] for x in p if x["resident_id"] == B) == 75.0
        assert f"{eid}:{B}:2" in {x["payout_key"] for x in p}
        assert sum(x["amount"] for x in p if x["resident_id"] == A) == 75.0
        # cancel → net 0 overall
        assert requests.post(f"{API}/sch/events/{eid}/cancel", json={"reason": "test"}, headers=h, timeout=30).status_code == 200
        assert round(sum(x["amount"] for x in payouts(eid)), 2) == 0

    def test_non_case_management_no_payouts(self, ctx):
        r = requests.post(f"{API}/sch/events", json=ev_body([A, B], et=next_non_cm(ctx), day="2026-11-05"), headers=ctx["sa"], timeout=30)
        assert r.status_code == 201, r.text
        eid = r.json()["events"][0]["id"]
        EV_IDS.append(eid)
        assert payouts(eid) == []

    def test_cap_25(self, ctx):
        ids = [f"{P}fake-{i}" for i in range(26)]
        r = requests.post(f"{API}/sch/events", json=ev_body(ids, day="2026-11-06"), headers=ctx["sa"], timeout=30)
        assert r.status_code == 422, r.text

    def test_partner_booking_unassigned_403(self, ctx):
        r = requests.post(f"{API}/sch/events", json=ev_body([A], day="2026-11-07"), headers=ctx["par"], timeout=30)
        assert r.status_code == 403, r.text

    def test_partner_booking_real_uuid(self, ctx):
        rid = _db(lambda db: db.re_residents.find_one({"status": "active", "id": {"$not": {"$regex": f"^{P}"}}}, {"_id": 0, "id": 1}))["id"]
        r = requests.post(f"{API}/sch/events", json={**ev_body([rid], day="2026-11-07"), "title": "TEST_partner_real"}, headers=ctx["par"], timeout=30)
        print("partner real uuid booking:", r.status_code, r.text[:120])
        if r.status_code == 201:
            EV_IDS.append(r.json()["events"][0]["id"])
        assert r.status_code in (403, 404)

    def test_single_resident(self, ctx):
        h = ctx["sa"]
        r = requests.post(f"{API}/sch/events", json=ev_body([D], day="2026-11-08"), headers=h, timeout=30)
        assert r.status_code == 201, r.text
        ev = r.json()["events"][0]
        EV_IDS.append(ev["id"])
        aud = _db(lambda db: db.sch_audit_log.find_one({"event_id": ev["id"], "action": "create"}, {"_id": 0}))
        assert aud["note"] == ""
        assert len(payouts(ev["id"])) == 1
        lst = requests.get(f"{API}/sch/events", params={"start": "2026-11-01T00:00:00Z", "end": "2026-11-30T00:00:00Z", "resident_id": D}, headers=h, timeout=30)
        assert lst.status_code == 200 and [e["id"] for e in lst.json()["events"]] == [ev["id"]]


def next_non_cm(ctx):
    meta = requests.get(f"{API}/sch/meta", headers=ctx["sa"], timeout=30).json()
    return next(k for k in meta["event_types"] if k != "case_management")
