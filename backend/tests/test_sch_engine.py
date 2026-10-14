"""Central Scheduler — recurrence expansion, conflict detection, capacity, override flow, audit. Self-cleaning."""
import asyncio
import os
import uuid

import pytest
import requests
from dotenv import load_dotenv
from motor.motor_asyncio import AsyncIOMotorClient

HERE = os.path.dirname(__file__)
load_dotenv(os.path.join(HERE, "..", ".env"))
load_dotenv(os.path.join(HERE, "..", "..", "frontend", ".env"))
import sys  # noqa: E402
sys.path.insert(0, os.path.join(HERE, ".."))
from sch_engine.logic import evaluate, expand  # noqa: E402

API = f"{os.environ['REACT_APP_BACKEND_URL'].rstrip('/')}/api"
TAG = f"testsch{uuid.uuid4().hex[:6]}"
STAFF_EMAIL = f"{TAG}_staff@example.com"
PW = "SchPass#2026"


def _db(fn):
    async def run():
        return await fn(AsyncIOMotorClient(os.environ["MONGO_URL"])[os.environ["DB_NAME"]])
    return asyncio.run(run())


def _login(email, pw):
    r = requests.post(f"{API}/auth/login", json={"email": email, "password": pw}, timeout=30)
    assert r.status_code == 200, r.text
    return {"Authorization": f"Bearer {r.json()['token']}"}


def T(day, hh, mm=0):
    return f"2031-03-{day:02d}T{hh:02d}:{mm:02d}:00-04:00"


# ── Pure logic ──────────────────────────────────────────────────────────────

def test_expand_single_daily_weekly_custom():
    s, e = "2031-03-03T14:00:00+00:00", "2031-03-03T15:00:00+00:00"   # Monday
    assert expand(s, e, None) == [(s, e)]
    d = expand(s, e, {"enabled": True, "freq": "daily", "interval": 1, "until": "2031-03-07"})
    assert len(d) == 5 and d[-1][0].startswith("2031-03-07")
    w = expand(s, e, {"enabled": True, "freq": "weekly", "interval": 2, "until": "2031-04-14"})
    assert [x[0][:10] for x in w] == ["2031-03-03", "2031-03-17", "2031-03-31", "2031-04-14"]
    c = expand(s, e, {"enabled": True, "freq": "custom", "days": [0, 2, 4], "until": "2031-03-09"})
    assert [x[0][:10] for x in c] == ["2031-03-03", "2031-03-05", "2031-03-07"]


def test_expand_horizon_and_dst():
    s, e = "2031-01-06T15:00:00+00:00", "2031-01-06T16:00:00+00:00"   # 10:00 EST
    w = expand(s, e, {"enabled": True, "freq": "weekly"})
    assert len(w) == 27  # 26-week horizon inclusive
    summer = next(x for x in w if x[0].startswith("2031-04"))
    assert summer[0][11:16] == "14:00"  # still 10:00 local after DST (EDT = UTC-4)
    assert len(expand(s, e, {"enabled": True, "freq": "daily"})) <= 200


def test_evaluate_rules():
    base = {"id": "new", "title": "New", "start_time": "2031-01-01T10:00:00+00:00", "end_time": "2031-01-01T11:00:00+00:00",
            "location": "A", "assigned_resident_ids": ["r1"], "assigned_staff_ids": ["s1"], "event_type": "house_meeting"}
    other = {"id": "o", "title": "Court", "status": "active", "start_time": "2031-01-01T10:30:00+00:00",
             "end_time": "2031-01-01T12:00:00+00:00", "location": "B", "assigned_resident_ids": ["r1"], "assigned_staff_ids": ["s1"]}
    res = evaluate(base, [other], {"s1": "Sam"})
    assert [b["kind"] for b in res["blocks"]] == ["resident_double_booking"]
    assert res["warnings"][0]["message"] == "Manager Sam is already hosting Court at this time"
    ind = evaluate({**base, "event_type": "case_management"}, [other], {})
    assert {b["kind"] for b in ind["blocks"]} == {"resident_double_booking", "staff_double_booking"}
    assert evaluate(base, [{**other, "start_time": "2031-01-01T11:00:00+00:00"}], {}) == {"blocks": [], "warnings": []}
    assert evaluate(base, [{**other, "status": "cancelled"}], {}) == {"blocks": [], "warnings": []}
    cap = evaluate({**base, "assigned_resident_ids": ["a", "b", "c"], "max_capacity": 2}, [], {})
    assert cap["blocks"][0]["kind"] == "capacity"


# ── API ────────────────────────────────────────────────────────────────────

@pytest.fixture(scope="module")
def c():
    sa = _login("william@theexchangealliance.org", os.environ["ADMIN_PASSWORD"])
    requests.post(f"{API}/admin/users", headers=sa, timeout=30, json={"email": STAFF_EMAIL, "password": PW, "name": f"{TAG} Case Mgr"})
    staff = _login(STAFF_EMAIL, PW)
    ctx = {"sa": sa, "staff": staff, "staff_id": requests.get(f"{API}/auth/me", headers=staff, timeout=30).json()["id"],
           "res": [requests.post(f"{API}/re/residents", headers=sa, timeout=30, json={"first_name": TAG, "last_name": f"R{i}"}).json()["id"] for i in range(4)]}
    yield ctx

    async def cleanup(db):
        ids = [e["id"] async for e in db.sch_events.find({"title": {"$regex": f"^{TAG}"}}, {"id": 1})]
        await db.sch_events.delete_many({"id": {"$in": ids}})
        await db.sch_audit_log.delete_many({"event_title": {"$regex": f"^{TAG}"}})
        rids = ctx["res"]
        for coll in ("re_phase_history", "re_participant_state", "re_intake"):
            await db[coll].delete_many({"resident_id": {"$in": rids}})
        await db.re_residents.delete_many({"id": {"$in": rids}})
        await db.users.delete_many({"email": STAFF_EMAIL})
    _db(cleanup)


def ev(title, day, h1, h2, **kw):
    return {"title": f"{TAG} {title}", "event_type": "house_meeting", "location": "Springside House",
            "start_time": T(day, h1), "end_time": T(day, h2), **kw}


def post(c, body, who="sa"):
    return requests.post(f"{API}/sch/events", headers=c[who], json=body, timeout=60)


def test_validation_and_create(c):
    assert post(c, ev("Bad", 3, 10, 9)).status_code == 400
    assert post(c, {**ev("Bad", 3, 9, 10), "start_time": "2031-03-03T09:00:00"}).status_code == 400
    assert post(c, {**ev("Bad", 3, 9, 10), "assigned_resident_ids": ["nope"]}).status_code == 400
    assert post(c, {**ev("Bad", 3, 9, 10), "event_type": "nope"}).status_code == 422
    r = post(c, ev("Base", 3, 9, 10, assigned_resident_ids=[c["res"][0]], assigned_staff_ids=[c["staff_id"]], max_capacity=2))
    assert r.status_code == 201, r.text
    e = r.json()["events"][0]
    assert e["category"] == "mandatory_group" and e["current_enrollment"] == 1 and e["status"] == "active"
    assert e["start_time"] == "2031-03-03T13:00:00+00:00" and e["has_conflicts"] is False
    c["base"] = e
    rows = requests.get(f"{API}/sch/audit?event_id={e['id']}", headers=c["sa"], timeout=30).json()["rows"]
    assert [x["action"] for x in rows] == ["create"] and rows[0]["after"]["title"] == e["title"] and rows[0]["before"] is None


def test_resident_double_booking_block_and_override(c):
    rid = c["res"][0]
    for loc in ("Court House", "Springside House"):  # different AND same location both block
        r = post(c, ev("Court", 3, 9, 11, event_type="court_date", location=loc, assigned_resident_ids=[rid]))
        assert r.status_code == 409, r.text
        d = r.json()["detail"]
        assert d["code"] == "hard_block" and d["blocks"][0]["kind"] == "resident_double_booking" and d["can_override"] is True
        assert "already booked" in d["message"]
    body = ev("Court", 3, 9, 11, event_type="court_date", location="Court House", assigned_resident_ids=[rid])
    assert post(c, body, who="staff").json()["detail"]["can_override"] is False
    assert post(c, {**body, "override": True}, who="staff").status_code == 403
    ok = post(c, {**body, "override": True, "override_reason": "Judge set date"})
    assert ok.status_code == 201, ok.text
    e = ok.json()["events"][0]
    assert e["has_conflicts"] and e["conflicts"][0]["resolution"] == "overridden" and e["conflicts"][0]["reason"] == "Judge set date"
    rows = requests.get(f"{API}/sch/audit?event_id={e['id']}", headers=c["sa"], timeout=30).json()["rows"]
    assert {"create", "override"} <= {x["action"] for x in rows}
    conf = requests.get(f"{API}/sch/events?conflicts_only=true&start=2031-03-01T00:00:00Z&end=2031-03-31T00:00:00Z", headers=c["sa"], timeout=30).json()["events"]
    assert e["id"] in [x["id"] for x in conf]
    # editing the overridden event without new conflicts does not re-block
    upd = requests.put(f"{API}/sch/events/{e['id']}", headers=c["sa"], timeout=30, json={**body, "notes": "bring docs"})
    assert upd.status_code == 200, upd.text
    c["court"] = e


def test_staff_warning_group_vs_block_individual(c):
    sid = c["staff_id"]
    grp = ev("Life Skills", 3, 9, 10, event_type="life_skills", assigned_staff_ids=[sid])
    r = post(c, grp)
    assert r.status_code == 409 and r.json()["detail"]["code"] == "warning"
    assert r.json()["detail"]["warnings"][0]["message"].startswith("Manager ") and f"{TAG} Base" in r.json()["detail"]["message"]
    ok = post(c, {**grp, "confirm_warnings": True}, who="staff")
    assert ok.status_code == 201 and ok.json()["events"][0]["conflicts"][0]["severity"] == "hard_warning"
    ind = ev("CM Session", 3, 9, 10, event_type="case_management", assigned_staff_ids=[sid])
    r = post(c, {**ind, "confirm_warnings": True}, who="staff")
    assert r.status_code == 409 and r.json()["detail"]["code"] == "hard_block" and r.json()["detail"]["can_override"] is False
    assert post(c, {**ind, "override": True}, who="staff").status_code == 403
    assert post(c, {**ind, "override": True}).status_code == 201


def test_capacity_enforcement(c):
    r1, r2, r3 = c["res"][1:4]
    body = ev("Fitness", 10, 9, 10, event_type="fitness", max_capacity=2, assigned_resident_ids=[r1, r2])
    e = post(c, body).json()["events"][0]
    full = {**body, "assigned_resident_ids": [r1, r2, r3]}
    r = requests.put(f"{API}/sch/events/{e['id']}", headers=c["staff"], json=full, timeout=30)
    assert r.status_code == 409 and r.json()["detail"]["blocks"][0]["kind"] == "capacity"
    assert requests.put(f"{API}/sch/events/{e['id']}", headers=c["staff"], json={**full, "override": True}, timeout=30).status_code == 403
    ok = requests.put(f"{API}/sch/events/{e['id']}", headers=c["sa"], json={**full, "override": True}, timeout=30).json()
    assert ok["events"][0]["current_enrollment"] == 3 and ok["events"][0]["has_conflicts"]
    # removing a resident from an over-capacity event is never blocked
    assert requests.put(f"{API}/sch/events/{e['id']}", headers=c["staff"], json={**body, "max_capacity": 2}, timeout=30).status_code == 200


def test_recurring_series_edit_and_cancel(c):
    body = ev("Weekly Meeting", 4, 18, 19, assigned_resident_ids=[c["res"][3]],
              recurring={"enabled": True, "freq": "weekly", "until": "2031-04-01"})
    r = post(c, body).json()
    assert r["count"] == 5 and r["series_id"] and len({e["series_id"] for e in r["events"]}) == 1
    evs = r["events"]
    one = requests.put(f"{API}/sch/events/{evs[1]['id']}", headers=c["sa"], timeout=30,
                       json={**body, "start_time": T(11, 19), "end_time": T(11, 20), "location": "Gym"}).json()
    assert one["count"] == 1 and one["events"][0]["location"] == "Gym" and one["events"][0]["start_time"].startswith("2031-03-11T23")
    fut = requests.put(f"{API}/sch/events/{evs[2]['id']}", headers=c["sa"], timeout=30,
                       json={**body, "start_time": T(18, 17), "end_time": T(18, 18), "notes": "moved", "apply_to": "future"}).json()
    assert fut["count"] == 3 and all(x["notes"] == "moved" and x["start_time"][11:13] == "21" for x in fut["events"])
    can = requests.post(f"{API}/sch/events/{evs[3]['id']}/cancel", headers=c["sa"], json={"reason": "Holiday", "apply_to": "future"}, timeout=30).json()
    assert can["count"] == 2
    left = requests.get(f"{API}/sch/events?start=2031-03-01T00:00:00Z&end=2031-04-30T00:00:00Z", headers=c["sa"], timeout=30).json()["events"]
    assert sum(1 for x in left if x.get("series_id") == r["series_id"]) == 3
    assert requests.post(f"{API}/sch/events/{evs[4]['id']}/cancel", headers=c["sa"], json={}, timeout=30).status_code == 400
    assert requests.put(f"{API}/sch/events/{evs[4]['id']}", headers=c["sa"], json=body, timeout=30).status_code == 400
    # a cancelled occurrence no longer conflicts
    clash = ev("After Cancel", 25, 18, 19, assigned_resident_ids=[c["res"][3]])
    assert post(c, clash).status_code == 201
    acts = [x["action"] for x in requests.get(f"{API}/sch/audit?event_id={r['series_id']}", headers=c["sa"], timeout=30).json()["rows"]]
    assert acts.count("create") == 5 and acts.count("update") == 4 and acts.count("cancel") == 2


def test_recurring_conflict_reports_occurrence(c):
    body = ev("Daily Duty", 3, 9, 10, event_type="facility_duty", assigned_resident_ids=[c["res"][0]],
              recurring={"enabled": True, "freq": "daily", "until": "2031-03-05"})
    r = post(c, body)
    assert r.status_code == 409 and r.json()["detail"]["blocks"][0]["occurrence_start"].startswith("2031-03-03")


def test_complete_filters_audit_immutable(c):
    e = c["base"]
    assert requests.post(f"{API}/sch/events/{e['id']}/complete", headers=c["staff"], timeout=30).json()["status"] == "completed"
    assert requests.post(f"{API}/sch/events/{e['id']}/complete", headers=c["staff"], timeout=30).status_code == 400
    q = f"{API}/sch/events?start=2031-03-01T00:00:00Z&end=2031-03-31T00:00:00Z"
    by_type = requests.get(f"{q}&event_type=court_date", headers=c["sa"], timeout=30).json()["events"]
    assert by_type and all(x["event_type"] == "court_date" for x in by_type)
    by_res = requests.get(f"{q}&resident_id={c['res'][0]}", headers=c["sa"], timeout=30).json()["events"]
    assert all(c["res"][0] in x["assigned_resident_ids"] for x in by_res)
    by_staff = requests.get(f"{q}&staff_id={c['staff_id']}&status=active,completed", headers=c["sa"], timeout=30).json()["events"]
    assert e["id"] in [x["id"] for x in by_staff]
    assert all(x["location"] == "Court House" for x in requests.get(f"{q}&location=Court%20House", headers=c["sa"], timeout=30).json()["events"])
    detail = requests.get(f"{API}/sch/events/{c['court']['id']}", headers=c["sa"], timeout=30).json()
    assert detail["names"][c["res"][0]] == f"{TAG} R0"
    meta = requests.get(f"{API}/sch/meta", headers=c["sa"], timeout=30).json()
    assert len(meta["event_types"]) == 17 and meta["event_types"]["case_management"]["group"] is False
    row = requests.get(f"{API}/sch/audit?event_id={e['id']}", headers=c["sa"], timeout=30).json()["rows"][0]
    for m in ("put", "delete", "patch"):
        assert getattr(requests, m)(f"{API}/sch/audit/{row['id']}", headers=c["sa"], timeout=30).status_code in (404, 405)
    assert requests.get(f"{API}/sch/events", timeout=30).status_code == 401
    st = requests.get(f"{API}/sch/stats", headers=c["sa"], timeout=30).json()
    assert set(st) == {"upcoming_7d", "with_conflicts", "today", "audit_rows"}
