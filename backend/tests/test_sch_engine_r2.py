"""Scheduler Round 2 — resident self-scheduling, partner scoping/booking, public booking + capacity, audit. Self-cleaning."""
import asyncio
import os
import uuid
from datetime import datetime, timedelta, timezone
from urllib.parse import parse_qs, urlparse

import pytest
import requests
from dotenv import load_dotenv
from motor.motor_asyncio import AsyncIOMotorClient

HERE = os.path.dirname(__file__)
load_dotenv(os.path.join(HERE, "..", ".env"))
load_dotenv(os.path.join(HERE, "..", "..", "frontend", ".env"))
API = f"{os.environ['REACT_APP_BACKEND_URL'].rstrip('/')}/api"
TAG = f"testsch2{uuid.uuid4().hex[:6]}"
PW = "Sch2Pass#2026"
DAY0 = datetime.now(timezone.utc).replace(minute=0, second=0, microsecond=0) + timedelta(days=40)


def _db(fn):
    async def run():
        return await fn(AsyncIOMotorClient(os.environ["MONGO_URL"])[os.environ["DB_NAME"]])
    return asyncio.run(run())


def T(day, hh):
    return (DAY0 + timedelta(days=day, hours=hh)).isoformat()


def call(method, path, who=None, body=None, **params):
    return getattr(requests, method)(f"{API}{path}", headers=who or {}, json=body, params=params, timeout=60)


def _partner(sa, kind, n):
    p = call("post", "/par/partners", sa, {"first_name": "P", "last_name": f"{TAG}{n}", "type": kind, "email": f"{TAG}_{n}@example.com"}).json()
    inv = call("post", f"/par/partners/{p['id']}/invite", sa).json()
    tok = requests.post(f"{API}/par/auth/set-password", json={"token": parse_qs(urlparse(inv["invite_url"]).query)["token"][0], "password": PW}, timeout=30).json()["token"]
    return p, {"Authorization": f"Bearer {tok}"}


@pytest.fixture(scope="module")
def c():
    sa = {"Authorization": "Bearer " + requests.post(f"{API}/auth/login", json={"email": "william@theexchangealliance.org", "password": os.environ["ADMIN_PASSWORD"]}, timeout=30).json()["token"]}
    res = [call("post", "/re/residents", sa, {"first_name": TAG, "last_name": f"R{i}"}).json()["id"] for i in range(3)]
    rtok = call("post", f"/re/residents/{res[0]}/portal-token", sa).json()["token"]
    cw, cwh = _partner(sa, "agency_caseworker", "cw")
    vm, vmh = _partner(sa, "volunteer_mentor", "vm")
    for p, rid in ((cw, res[1]), (vm, res[2])):
        assert call("post", "/par/assignments", sa, {"partner_id": p["id"], "resident_id": rid}).status_code in (200, 201)
    ctx = {"sa": sa, "res": res, "rtok": rtok, "cw": cw, "cwh": cwh, "vm": vm, "vmh": vmh}
    yield ctx

    async def cleanup(db):
        ids = [e["id"] async for e in db.sch_events.find({"title": {"$regex": f"^{TAG}"}}, {"id": 1})]
        await db.sch_public_bookings.delete_many({"event_id": {"$in": ids}})
        await db.sch_events.delete_many({"id": {"$in": ids}})
        await db.sch_audit_log.delete_many({"event_title": {"$regex": f"^{TAG}"}})
        pids = [cw["id"], vm["id"]]
        for coll in ("par_permissions", "par_invite_tokens", "par_assignments"):
            await db[coll].delete_many({"partner_id": {"$in": pids}})
        await db.par_partners.delete_many({"id": {"$in": pids}})
        for coll in ("re_phase_history", "re_participant_state", "re_intake", "re_portal_tokens"):
            await db[coll].delete_many({"resident_id": {"$in": res}})
        await db.re_residents.delete_many({"id": {"$in": res}})
    _db(cleanup)


def mk(c, title, day, h1, h2, **kw):
    body = {"title": f"{TAG} {title}", "event_type": "fitness", "location": "Gym", "start_time": T(day, h1), "end_time": T(day, h2), **kw}
    r = call("post", "/sch/events", c["sa"], body)
    assert r.status_code == 201, r.text
    return r.json()["events"][0]


def audit_actions(c, eid):
    return [x["action"] for x in call("get", "/sch/audit", c["sa"], event_id=eid).json()["rows"]]


# ── Resident self-scheduling ─────────────────────────────────

def test_resident_mandatory_read_only_and_available_filter(c):
    rid, tok = c["res"][0], c["rtok"]
    mand = mk(c, "Court", 1, 9, 10, event_type="court_date", is_mandatory=True, assigned_resident_ids=[rid])
    openg = mk(c, "Open Fitness", 2, 9, 10, max_capacity=2)
    mk(c, "Individual", 2, 11, 12, event_type="case_management")
    mk(c, "Mandatory Group", 2, 13, 14, event_type="house_meeting", is_mandatory=True)
    mk(c, "Partner Only", 2, 15, 16, visibility="partner")
    mk(c, "Public Only", 2, 17, 18, event_type="public_workshop", visibility="public")
    sched = call("get", "/sch/portal/resident/schedule", token=tok).json()["events"]
    m = next(e for e in sched if e["id"] == mand["id"])
    assert m["is_mandatory"] and not m["can_cancel"] and "assigned_resident_ids" not in m
    avail = [e["title"] for e in call("get", "/sch/portal/resident/available", token=tok).json()["events"] if e["title"].startswith(TAG)]
    assert avail == [f"{TAG} Open Fitness"]
    assert call("post", f"/sch/portal/resident/cancel/{mand['id']}", token=tok).status_code == 403
    assert call("post", f"/sch/portal/resident/book/{mand['id']}", token=tok).status_code == 400  # already in it
    for title in ("Individual", "Mandatory Group", "Partner Only", "Public Only"):
        eid = _db(lambda db: db.sch_events.find_one({"title": f"{TAG} {title}"}))["id"]
        assert call("post", f"/sch/portal/resident/book/{eid}", token=tok).status_code == 403
    assert call("get", "/sch/portal/resident/available", token="bad").status_code == 401
    c["open"], c["mand"] = openg, mand


def test_resident_book_conflict_capacity_cancel(c):
    tok, rid = c["rtok"], c["res"][0]
    clash = mk(c, "Clash Rec", 1, 9, 10, event_type="recreation")
    r = call("post", f"/sch/portal/resident/book/{clash['id']}", token=tok)
    assert r.status_code == 409 and r.json()["detail"]["code"] == "hard_block" and r.json()["detail"]["can_override"] is False
    b = call("post", f"/sch/portal/resident/book/{c['open']['id']}", token=tok)
    assert b.status_code == 200 and b.json()["current_enrollment"] == 1
    ev = call("get", f"/sch/events/{c['open']['id']}", c["sa"]).json()
    assert rid in ev["assigned_resident_ids"] and rid in ev["self_booked_resident_ids"]
    mine = next(e for e in call("get", "/sch/portal/resident/schedule", token=tok).json()["events"] if e["id"] == c["open"]["id"])
    assert mine["self_booked"] and mine["can_cancel"]
    full = mk(c, "Full Class", 3, 9, 10, event_type="optional_class", max_capacity=1, assigned_resident_ids=[c["res"][1]])
    r = call("post", f"/sch/portal/resident/book/{full['id']}", token=tok)
    assert r.status_code == 409 and r.json()["detail"]["code"] == "full"
    assert call("post", f"/sch/portal/resident/cancel/{c['open']['id']}", token=tok).json()["current_enrollment"] == 0
    assert call("post", f"/sch/portal/resident/cancel/{c['open']['id']}", token=tok).status_code == 403
    acts = audit_actions(c, c["open"]["id"])
    assert "self_book" in acts and "self_cancel" in acts
    row = next(x for x in call("get", "/sch/audit", c["sa"], event_id=c["open"]["id"]).json()["rows"] if x["action"] == "self_book")
    assert row["actor"]["kind"] == "resident" and row["at"] and row["event_id"] == c["open"]["id"]


# ── Partner scoping + booking ─────────────────────────────────

def test_partner_scope(c):
    mine = mk(c, "CW Session", 4, 9, 10, visibility="partner", partner_id=c["cw"]["id"], max_capacity=1)
    shared = mk(c, "Shared Program", 4, 11, 12, visibility="partner", shared_program=True)
    other = mk(c, "VM Only", 4, 13, 14, visibility="partner", partner_id=c["vm"]["id"])
    hidden_ind = mk(c, "Partner CM", 4, 15, 16, event_type="case_management", visibility="partner", partner_id=c["cw"]["id"])
    internal = mk(c, "Internal", 4, 17, 18, partner_id=c["cw"]["id"])
    start, end = T(3, 0), T(6, 0)
    cw_ids = {e["id"] for e in call("get", "/sch/portal/partner/events", c["cwh"], start=start, end=end).json()["events"]}
    vm_ids = {e["id"] for e in call("get", "/sch/portal/partner/events", c["vmh"], start=start, end=end).json()["events"]}
    assert cw_ids == {mine["id"], shared["id"]} and vm_ids == {shared["id"], other["id"]}
    assert hidden_ind["id"] not in cw_ids and internal["id"] not in cw_ids
    assert call("get", "/sch/portal/partner/events", c["sa"]).status_code == 401
    ev = call("get", "/sch/portal/partner/events", c["cwh"], start=start, end=end).json()["events"][0]
    assert "assigned_resident_ids" not in ev and "notes" not in ev
    c["cw_ev"], c["shared"], c["other"] = mine, shared, other


def test_partner_booking_rules(c):
    cwh, vmh, r1, r2 = c["cwh"], c["vmh"], c["res"][1], c["res"][2]
    meta = call("get", "/sch/portal/partner/events", vmh).json()
    assert meta["can_book"] is False
    assert call("post", f"/sch/portal/partner/book/{c['shared']['id']}", vmh, {"resident_id": r2}).status_code == 403
    assert call("get", "/sch/portal/partner/events", cwh).json()["can_book"] is True
    assert call("post", f"/sch/portal/partner/book/{c['cw_ev']['id']}", cwh, {"resident_id": r2}).status_code == 403  # not my resident
    assert call("post", f"/sch/portal/partner/book/{c['other']['id']}", cwh, {"resident_id": r1}).status_code == 404  # not my scope
    ok = call("post", f"/sch/portal/partner/book/{c['cw_ev']['id']}", cwh, {"resident_id": r1})
    assert ok.status_code == 200 and ok.json()["my_residents"][0]["booked_by_me"] and ok.json()["current_enrollment"] == 1
    r = call("post", f"/sch/portal/partner/book/{c['shared']['id']}", cwh, {"resident_id": r1})
    assert r.status_code == 200
    clash = mk(c, "Shared Clash", 4, 11, 12, visibility="partner", shared_program=True)
    r = call("post", f"/sch/portal/partner/book/{clash['id']}", cwh, {"resident_id": r1})
    assert r.status_code == 409 and r.json()["detail"]["code"] == "hard_block"
    # volunteer mentor granted the new permission can book
    call("put", f"/par/partners/{c['vm']['id']}/permissions/book_resident_sessions", c["sa"], {"granted": True})
    assert call("post", f"/sch/portal/partner/book/{c['shared']['id']}", vmh, {"resident_id": r2}).status_code == 200
    assert call("post", f"/sch/portal/partner/cancel/{c['shared']['id']}", cwh, {"resident_id": r2}).status_code == 403
    assert call("post", f"/sch/portal/partner/cancel/{c['shared']['id']}", cwh, {"resident_id": r1}).json()["current_enrollment"] == 1
    acts = audit_actions(c, c["shared"]["id"])
    assert acts.count("partner_book") == 2 and "partner_cancel" in acts


# ── Public booking ─────────────────────────────────────────────

def test_public_booking_capacity_duplicate_cancel(c):
    pub = mk(c, "Orientation", 5, 9, 10, event_type="volunteer_orientation", visibility="public", max_capacity=2)
    mk(c, "Internal Hidden", 5, 11, 12)
    titles = [e["title"] for e in call("get", "/sch/public/events").json()["events"] if e["title"].startswith(TAG)]
    assert f"{TAG} Orientation" in titles and f"{TAG} Internal Hidden" not in titles
    body = {"name": "Pat Public", "email": f"{TAG}@Example.com", "phone": "843-555-0100"}
    b1 = call("post", f"/sch/public/book/{pub['id']}", body=body)
    assert b1.status_code == 201 and b1.json()["email"] == f"{TAG}@example.com" and "cancel_token" not in b1.json()
    d = call("post", f"/sch/public/book/{pub['id']}", body=body)
    assert d.status_code == 409 and d.json()["detail"]["code"] == "duplicate_warning"
    b2 = call("post", f"/sch/public/book/{pub['id']}", body={**body, "confirm_duplicate": True})
    assert b2.status_code == 201 and b2.json()["duplicate_flag"] is True and b2.json()["event"]["is_full"] is True
    full = call("post", f"/sch/public/book/{pub['id']}", body={**body, "email": f"{TAG}2@example.com"})
    assert full.status_code == 409 and full.json()["detail"]["code"] == "full"
    ev = next(e for e in call("get", "/sch/public/events").json()["events"] if e["id"] == pub["id"])
    assert ev["is_full"] and ev["current_enrollment"] == 2
    rows = _db(lambda db: db.sch_public_bookings.find({"event_id": pub["id"]}, {"_id": 0}).to_list(10))
    assert {"booking_id", "event_id", "name", "email", "phone", "booked_at"} <= set(rows[0])
    token = rows[0]["cancel_token"]
    assert call("get", "/sch/public/booking", token=token).json()["event"]["title"] == pub["title"]
    assert call("post", "/sch/public/cancel", body={"token": token}).json()["success"]
    assert call("post", "/sch/public/cancel", body={"token": token}).status_code == 400
    assert next(e for e in call("get", "/sch/public/events").json()["events"] if e["id"] == pub["id"])["is_full"] is False
    internal = _db(lambda db: db.sch_events.find_one({"title": f"{TAG} Internal Hidden"}))["id"]
    assert call("post", f"/sch/public/book/{internal}", body={**body, "email": "x@y.co"}).status_code == 404
    assert call("post", f"/sch/public/book/{pub['id']}", body={**body, "email": "bad@nodot"}).status_code == 400
    staff_view = call("get", f"/sch/events/{pub['id']}/public-bookings", c["sa"]).json()["bookings"]
    assert len(staff_view) == 2 and "cancel_token" not in staff_view[0]
    acts = audit_actions(c, pub["id"])
    assert acts.count("public_book") == 2 and "public_cancel" in acts


def test_staff_capacity_counts_public_and_edit_preserves(c):
    pub = mk(c, "Workshop", 6, 9, 10, event_type="public_workshop", visibility="public", max_capacity=1)
    call("post", f"/sch/public/book/{pub['id']}", body={"name": "Al", "email": f"{TAG}w@example.com", "phone": "8435550101"})
    body = {"title": pub["title"], "event_type": "public_workshop", "visibility": "public", "location": "Gym", "max_capacity": 1,
            "start_time": pub["start_time"], "end_time": pub["end_time"], "assigned_resident_ids": [c["res"][2]]}
    r = call("put", f"/sch/events/{pub['id']}", c["sa"], body)
    assert r.status_code == 409 and r.json()["detail"]["blocks"][0]["kind"] == "capacity"
    ok = call("put", f"/sch/events/{pub['id']}", c["sa"], {**body, "assigned_resident_ids": [], "notes": "x"}).json()["events"][0]
    assert ok["current_enrollment"] == 1 and ok["public_count"] == 1
