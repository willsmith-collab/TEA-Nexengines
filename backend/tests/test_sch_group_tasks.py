"""Scheduler group availability, Life Pass group events, and day tasks (staff, Life Pass mirror, partner portal). Self-cleaning."""
import asyncio
import os
import uuid
from datetime import date, timedelta
from urllib.parse import parse_qs, urlparse

import pytest
import requests
from dotenv import load_dotenv
from motor.motor_asyncio import AsyncIOMotorClient

HERE = os.path.dirname(__file__)
load_dotenv(os.path.join(HERE, "..", ".env"))
load_dotenv(os.path.join(HERE, "..", "..", "frontend", ".env"))
API = f"{os.environ['REACT_APP_BACKEND_URL'].rstrip('/')}/api"
TAG = f"TEST_GT{uuid.uuid4().hex[:6]}"
PW = "PartnerPass#2026"
R1 = "11c36e04-c603-4f0b-81af-df5f81f1f002"  # TEST_LP Calendar
R2 = "8b6ca0ea-c41c-4139-ab1a-a43a6bbbc7d7"  # TEST_GRP Two (Doctor 15-16Z, Group 18-19Z on 2026-11-10)
DAY = "2026-11-10"


def _db(fn):
    async def run():
        return await fn(AsyncIOMotorClient(os.environ["MONGO_URL"])[os.environ["DB_NAME"]])
    return asyncio.run(run())


def H(tok):
    return {"Authorization": f"Bearer {tok}"}


@pytest.fixture(scope="module")
def c():
    r = requests.post(f"{API}/auth/login", json={"email": "qa.sa@theexchangealliance.org", "password": "QaSuper2026!x"}, timeout=30)
    assert r.status_code == 200, r.text
    ctx = {"h": H(r.json()["token"]), "uid": r.json()["user"]["id"] if "user" in r.json() else None, "events": [], "partners": []}
    if not ctx["uid"]:
        ctx["uid"] = requests.get(f"{API}/auth/me", headers=ctx["h"], timeout=30).json()["id"]
    for n in ("A", "B"):
        p = requests.post(f"{API}/par/partners", headers=ctx["h"], timeout=30, json={
            "first_name": "Test", "last_name": f"{TAG} {n}", "type": "volunteer_mentor", "email": f"{TAG.lower()}_{n}@example.com"})
        assert p.status_code == 201, p.text
        p = p.json()
        inv = requests.post(f"{API}/par/partners/{p['id']}/invite", headers=ctx["h"], timeout=30).json()
        tok = parse_qs(urlparse(inv["invite_url"]).query)["token"][0]
        s = requests.post(f"{API}/par/auth/set-password", json={"token": tok, "password": PW}, timeout=30)
        assert s.status_code == 200, s.text
        ctx["partners"].append({"id": p["id"], "tok": s.json()["token"]})
    yield ctx

    async def cleanup(db):
        await db.sch_tasks.delete_many({"title": {"$regex": f"^{TAG}"}})
        await db.sch_events.delete_many({"title": {"$regex": f"^{TAG}"}})
        ids = [p["id"] for p in ctx["partners"]]
        for coll in ("par_assignments", "par_permissions", "par_invite_tokens", "par_sponsorships"):
            await db[coll].delete_many({"partner_id": {"$in": ids}})
        await db.par_partners.delete_many({"id": {"$in": ids}})
    _db(cleanup)


# ── Availability ──
def test_sch_availability_slots(c):
    r = requests.get(f"{API}/sch/availability", headers=c["h"], params={"date": DAY, "resident_ids": f"{R1},{R2}", "staff_ids": c["uid"]}, timeout=30)
    assert r.status_code == 200, r.text
    d = r.json()
    assert len(d["slots"]) == 32
    assert d["slots"][0]["start_time"].startswith("2026-11-10T11:00")  # 6am EST
    ppl = {p["id"]: p for p in d["people"]}
    assert ppl[R2]["kind"] == "resident" and ppl[c["uid"]]["kind"] == "staff"
    assert {b["title"] for b in ppl[R2]["busy"]} >= {"Doctor", "Group"}
    slot15 = next(s for s in d["slots"] if s["start_time"].startswith("2026-11-10T15:00"))
    assert R2 in slot15["busy_ids"] and R1 not in slot15["busy_ids"] and slot15["free"] is False
    slot18 = next(s for s in d["slots"] if s["start_time"].startswith("2026-11-10T18:00"))
    assert set(slot18["busy_ids"]) >= {R1, R2}
    slot12 = next(s for s in d["slots"] if s["start_time"].startswith("2026-11-10T12:00"))
    assert slot12["free"] is True


def test_sch_availability_exclude_and_bad_date(c):
    r = requests.get(f"{API}/sch/availability", headers=c["h"], params={"date": DAY, "resident_ids": R2,
                                                                         "exclude_event_id": "a491f4dd-ac22-4f31-a355-d17c4ad40b21"}, timeout=30)
    slot15 = next(s for s in r.json()["slots"] if s["start_time"].startswith("2026-11-10T15:00"))
    assert slot15["free"] is True
    assert requests.get(f"{API}/sch/availability", headers=c["h"], params={"date": "bad"}, timeout=30).status_code == 422
    assert requests.get(f"{API}/sch/availability", params={"date": DAY}, timeout=30).status_code in (401, 403)


def test_lp_people_and_availability(c):
    r = requests.get(f"{API}/lp/calendar/people", headers=c["h"], timeout=30)
    assert r.status_code == 200, r.text
    d = r.json()
    assert isinstance(d["residents"], list) and isinstance(d["staff"], list) and isinstance(d["event_types"], dict)
    assert any(x.get("id") == R1 for x in d["residents"])
    a = requests.get(f"{API}/lp/calendar/availability", headers=c["h"], params={"date": DAY, "resident_ids": f"{R1},{R2}"}, timeout=30)
    assert a.status_code == 200 and len(a.json()["slots"]) == 32


# ── Life Pass group events ──
def test_lp_group_event_conflict_blocks(c):
    r = requests.post(f"{API}/lp/calendar/group-events", headers=c["h"], timeout=30, json={
        "title": f"{TAG} clash", "start_time": "2026-11-10T15:30:00Z", "end_time": "2026-11-10T16:30:00Z", "resident_ids": [R1, R2]})
    assert r.status_code == 409, r.text
    d = r.json()["detail"]
    assert d["code"] == "conflict" and d["can_override"] is False
    names = [x.get("subject_name") for x in d["conflicts"]]
    assert any("Two" in (n or "") for n in names), names


def test_lp_group_event_create_and_empty(c):
    r = requests.post(f"{API}/lp/calendar/group-events", headers=c["h"], timeout=30, json={
        "title": f"{TAG} ok", "start_time": "2026-11-10T13:00:00Z", "end_time": "2026-11-10T14:00:00Z",
        "resident_ids": [R1, R2], "staff_ids": [c["uid"]], "location": "Hall", "max_capacity": 5})
    assert r.status_code == 201, r.text
    ev = r.json()["event"]
    assert set(ev["assigned_resident_ids"]) == {R1, R2} and ev["assigned_staff_ids"] == [c["uid"]]
    a = requests.get(f"{API}/sch/availability", headers=c["h"], params={"date": DAY, "resident_ids": R1}, timeout=30).json()
    s13 = next(s for s in a["slots"] if s["start_time"].startswith("2026-11-10T13:00"))
    assert R1 in s13["busy_ids"]
    e = requests.post(f"{API}/lp/calendar/group-events", headers=c["h"], timeout=30, json={
        "title": f"{TAG} empty", "start_time": "2026-11-10T20:00:00Z", "end_time": "2026-11-10T21:00:00Z"})
    assert e.status_code == 422


# ── Staff day tasks ──
def _mk(c, title, d, **kw):
    r = requests.post(f"{API}/sch/tasks", headers=c["h"], timeout=30, json={"title": f"{TAG} {title}", "date": d, **kw})
    assert r.status_code == 201, r.text
    return r.json()


def test_task_crud_move_done(c):
    today = date.today().isoformat()
    t = _mk(c, "crud", today, notes="n1", staff_ids=[c["uid"]])
    assert t["status"] == "open" and t["moves"] == 0
    p = requests.patch(f"{API}/sch/tasks/{t['id']}", headers=c["h"], json={"title": f"{TAG} crud2"}, timeout=30)
    assert p.status_code == 200 and p.json()["title"] == f"{TAG} crud2"
    nd = (date.today() + timedelta(days=2)).isoformat()
    m = requests.post(f"{API}/sch/tasks/{t['id']}/move", headers=c["h"], json={"date": nd}, timeout=30).json()
    assert m["date"] == nd and m["moves"] == 1 and m["history"][-1]["action"] == "moved"
    lst = requests.get(f"{API}/sch/tasks", headers=c["h"], params={"start": nd, "end": nd, "staff_id": c["uid"]}, timeout=30).json()
    assert any(x["id"] == t["id"] for x in lst["tasks"]) and "today" in lst
    dn = requests.post(f"{API}/sch/tasks/{t['id']}/done", headers=c["h"], timeout=30).json()
    assert dn["status"] == "done" and dn["done_at"]
    assert requests.post(f"{API}/sch/tasks/{t['id']}/move", headers=c["h"], json={"date": today}, timeout=30).status_code == 409
    ro = requests.post(f"{API}/sch/tasks/{t['id']}/reopen", headers=c["h"], timeout=30).json()
    assert ro["status"] == "open"
    ms = requests.post(f"{API}/sch/tasks/{t['id']}/missed", headers=c["h"], json={"note": "sick"}, timeout=30).json()
    assert ms["status"] == "missed" and ms["status_note"] == "sick"
    m2 = requests.post(f"{API}/sch/tasks/{t['id']}/move", headers=c["h"], json={"date": today}, timeout=30).json()
    assert m2["status"] == "open" and m2["moves"] == 2
    assert requests.delete(f"{API}/sch/tasks/{t['id']}", headers=c["h"], timeout=30).status_code == 200
    assert requests.post(f"{API}/sch/tasks/{t['id']}/done", headers=c["h"], timeout=30).status_code == 404
    lst = requests.get(f"{API}/sch/tasks", headers=c["h"], params={"start": today, "end": today}, timeout=30).json()
    assert all(x["id"] != t["id"] for x in lst["tasks"])


def test_task_overdue_and_validation(c):
    past = (date.today() - timedelta(days=3)).isoformat()
    t = _mk(c, "overdue", past)
    today = date.today().isoformat()
    lst = requests.get(f"{API}/sch/tasks", headers=c["h"], params={"start": today, "end": today}, timeout=30).json()
    od = next(x for x in lst["overdue"] if x["id"] == t["id"])
    assert od["overdue"] is True
    assert requests.post(f"{API}/sch/tasks", headers=c["h"], json={"title": "", "date": today}, timeout=30).status_code == 422
    assert requests.post(f"{API}/sch/tasks", headers=c["h"], json={"title": f"{TAG} x", "date": "nope"}, timeout=30).status_code == 422
    assert requests.get(f"{API}/sch/tasks", params={"start": today, "end": today}, timeout=30).status_code in (401, 403)


def test_lp_tasks_mirror(c):
    today = date.today().isoformat()
    r = requests.post(f"{API}/lp/calendar/tasks", headers=c["h"], json={"title": f"{TAG} lp", "date": today, "staff_ids": [c["uid"]]}, timeout=30)
    assert r.status_code == 201, r.text
    tid = r.json()["id"]
    lst = requests.get(f"{API}/lp/calendar/tasks", headers=c["h"], params={"start": today, "mine": "true"}, timeout=30).json()
    assert any(x["id"] == tid for x in lst["tasks"])
    nd = (date.today() + timedelta(days=1)).isoformat()
    assert requests.post(f"{API}/lp/calendar/tasks/{tid}/move", headers=c["h"], json={"date": nd}, timeout=30).json()["date"] == nd
    assert requests.post(f"{API}/lp/calendar/tasks/{tid}/done", headers=c["h"], timeout=30).json()["status"] == "done"
    assert requests.post(f"{API}/lp/calendar/tasks/{tid}/reopen", headers=c["h"], timeout=30).json()["status"] == "open"
    assert requests.post(f"{API}/lp/calendar/tasks/{tid}/missed", headers=c["h"], json={"note": "x"}, timeout=30).json()["status"] == "missed"


# ── Partner portal tasks ──
def test_partner_tasks_scoped(c):
    pa, pb = c["partners"]
    today = date.today().isoformat()
    ta = _mk(c, "parA", today, partner_ids=[pa["id"]])
    tb = _mk(c, "parB", today, partner_ids=[pb["id"]])
    r = requests.get(f"{API}/sch/portal/partner/tasks", headers=H(pa["tok"]), params={"start": today, "end": today}, timeout=30)
    assert r.status_code == 200, r.text
    ids = [x["id"] for x in r.json()["tasks"] + r.json()["overdue"]]
    assert ta["id"] in ids and tb["id"] not in ids
    d = requests.post(f"{API}/sch/portal/partner/tasks/{ta['id']}/done", headers=H(pa["tok"]), timeout=30)
    assert d.status_code == 200 and d.json()["status"] == "done" and d.json()["done_by"]["kind"] == "partner"
    assert requests.post(f"{API}/sch/portal/partner/tasks/{ta['id']}/reopen", headers=H(pa["tok"]), timeout=30).json()["status"] == "open"
    nd = (date.today() + timedelta(days=1)).isoformat()
    mv = requests.post(f"{API}/sch/portal/partner/tasks/{ta['id']}/move", headers=H(pa["tok"]), json={"date": nd}, timeout=30)
    assert mv.status_code == 200 and mv.json()["date"] == nd
    assert requests.post(f"{API}/sch/portal/partner/tasks/{tb['id']}/done", headers=H(pa["tok"]), timeout=30).status_code == 404
    assert requests.post(f"{API}/sch/portal/partner/tasks/{tb['id']}/move", headers=H(pa["tok"]), json={"date": nd}, timeout=30).status_code == 404
    # staff token can't use partner portal
    assert requests.get(f"{API}/sch/portal/partner/tasks", headers=c["h"], params={"start": today, "end": today}, timeout=30).status_code in (401, 403)
