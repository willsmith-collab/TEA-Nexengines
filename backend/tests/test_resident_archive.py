# Resident archiving Phase 1: reasons, permission, archive cascade, PIN block, unarchive, SA status guard, view filters
import os
import uuid
from datetime import datetime, timedelta, timezone

import pytest
import requests
from pymongo import MongoClient

BASE_URL = os.environ.get("REACT_APP_BACKEND_URL").rstrip("/")
SA = {"email": "qa.sa@theexchangealliance.org", "password": "QaSuper2026!x"}
STAFF = {"email": "heather@theexchangealliance.org", "password": "TeaHeather#2026"}
PHONE = "8435550" + str(uuid.uuid4().int)[:3]
PIN = "736251"


def _login(creds):
    r = requests.post(f"{BASE_URL}/api/auth/login", json=creds)
    if r.status_code != 200:
        pytest.skip(f"login failed {creds['email']}: {r.status_code} {r.text[:200]}")
    return r.json().get("token") or r.json().get("access_token")


@pytest.fixture(scope="module")
def sa():
    s = requests.Session()
    s.headers.update({"Authorization": f"Bearer {_login(SA)}"})
    return s


@pytest.fixture(scope="module")
def staff():
    s = requests.Session()
    s.headers.update({"Authorization": f"Bearer {_login(STAFF)}"})
    return s


@pytest.fixture(scope="module")
def mdb():
    env = dict(l.strip().split("=", 1) for l in open("/app/backend/.env") if "=" in l and not l.startswith("#"))
    c = MongoClient(env["MONGO_URL"].strip('"'))
    return c[env["DB_NAME"].strip('"')]


def _free_bed(sa):
    props = sa.get(f"{BASE_URL}/api/re/properties").json()["properties"]
    for p in props:
        for rm in p.get("rooms", []):
            for b in rm.get("beds", []):
                if not b.get("occupant") and not b.get("staff_hold"):
                    return p["id"], rm["id"], b["id"]
    return None


def _bed_occupant(sa, bed_id):
    for p in sa.get(f"{BASE_URL}/api/re/properties").json()["properties"]:
        for rm in p.get("rooms", []):
            for b in rm.get("beds", []):
                if b["id"] == bed_id:
                    return b.get("occupant")
    return "NOT_FOUND"


@pytest.fixture(scope="module")
def ctx(sa, mdb):
    bed = _free_bed(sa)
    body = {"first_name": "TEST_ArchCascade", "last_name": uuid.uuid4().hex[:6]}
    if bed:
        body["housing"] = {"property_id": bed[0], "room_id": bed[1], "bed_id": bed[2]}
    r = sa.post(f"{BASE_URL}/api/re/residents", json=body)
    assert r.status_code in (200, 201), r.text
    rid = r.json()["id"]
    r2 = sa.post(f"{BASE_URL}/api/re/residents", json={"first_name": "TEST_ArchBuddy", "last_name": uuid.uuid4().hex[:6]})
    buddy = r2.json()["id"]
    start = datetime.now(timezone.utc) + timedelta(days=5, hours=3)
    st, en = start.isoformat(), (start + timedelta(hours=1)).isoformat()
    solo = sa.post(f"{BASE_URL}/api/sch/events", json={"title": "TEST_ArchSolo", "event_type": "case_management", "start_time": st,
                                                       "end_time": en, "assigned_resident_ids": [rid], "override": True, "confirm_warnings": True})
    st2, en2 = (start + timedelta(hours=3)).isoformat(), (start + timedelta(hours=4)).isoformat()
    grp = sa.post(f"{BASE_URL}/api/sch/events", json={"title": "TEST_ArchGroup", "event_type": "house_meeting", "start_time": st2,
                                                      "end_time": en2, "assigned_resident_ids": [rid, buddy], "override": True, "confirm_warnings": True})
    hw_id = "TEST_hw_" + uuid.uuid4().hex[:8]
    mdb.re_homework_tasks.insert_one({"id": hw_id, "resident_id": rid, "status": "assigned", "title": "TEST_ArchHW",
                                      "assigned_at": datetime.now(timezone.utc).isoformat()})
    out = {"rid": rid, "buddy": buddy, "bed": bed, "hw": hw_id,
           "solo": solo.json()["events"][0]["id"] if solo.status_code == 201 else None,
           "group": grp.json()["events"][0]["id"] if grp.status_code == 201 else None,
           "solo_err": solo.text[:300], "grp_err": grp.text[:300]}
    yield out
    for eid in (out["solo"], out["group"]):
        if eid:
            mdb.sch_events.delete_one({"id": eid})
    mdb.re_homework_tasks.delete_one({"id": hw_id})
    for x in (rid, buddy):  # leave test residents archived
        sa.post(f"{BASE_URL}/api/re/residents/{x}/archive", json={"reason": "lost_contact", "notes": "TEST cleanup"})


class TestReasons:
    def test_reasons_sa(self, sa):
        d = sa.get(f"{BASE_URL}/api/re/residents/archive/reasons").json()
        assert [x["key"] for x in d["reasons"]] == ["program_graduation", "left_voluntarily", "non_compliance", "relapse_transfer", "lost_contact"]
        assert d["can_archive"] is True

    def test_reasons_staff(self, staff):
        r = staff.get(f"{BASE_URL}/api/re/residents/archive/reasons")
        assert r.status_code == 200
        assert r.json()["can_archive"] is False


class TestArchiveFlow:
    def test_setup(self, ctx):
        assert ctx["bed"], "no free bed available"
        assert ctx["solo"], ctx["solo_err"]
        assert ctx["group"], ctx["grp_err"]

    def test_staff_forbidden(self, staff, ctx):
        r = staff.post(f"{BASE_URL}/api/re/residents/{ctx['rid']}/archive", json={"reason": "lost_contact"})
        assert r.status_code == 403

    def test_reason_required(self, sa, ctx):
        assert sa.post(f"{BASE_URL}/api/re/residents/{ctx['rid']}/archive", json={"reason": "bogus"}).status_code == 422
        assert sa.post(f"{BASE_URL}/api/re/residents/{ctx['rid']}/archive", json={}).status_code == 422

    def test_set_pin_and_login_active(self, sa, ctx):
        r = sa.post(f"{BASE_URL}/api/re/residents/{ctx['rid']}/lifepass-pin", json={"pin": PIN, "phone": PHONE})
        assert r.status_code == 200, r.text
        r = requests.post(f"{BASE_URL}/api/lp/auth/login-pin", json={"identifier": PHONE, "pin": PIN})
        assert r.status_code == 200, r.text
        assert r.json()["kind"] == "resident"

    def test_archive_cascade(self, sa, ctx, mdb):
        rid = ctx["rid"]
        before = {x["id"]: x for x in sa.get(f"{BASE_URL}/api/fin/residents?status=all").json().get("residents", [])}.get(rid)
        assert _bed_occupant(sa, ctx["bed"][2]) and _bed_occupant(sa, ctx["bed"][2])["id"] == rid
        r = sa.post(f"{BASE_URL}/api/re/residents/{rid}/archive", json={"reason": "program_graduation", "notes": "TEST notes"})
        assert r.status_code == 200, r.text
        d = r.json()
        assert d["status"] == "archived" and d["archive_reason"] == "program_graduation"
        assert d["archived_at"] and d["archived_by"]["email"] == SA["email"]
        assert d["housing"] is None and d["previous_housing"]["bed_id"] == ctx["bed"][2]
        c = d["closed"]
        assert c["appointments_cancelled"] == 1 and c["group_sessions_left"] == 1 and c["homework_closed"] == 1, c
        assert _bed_occupant(sa, ctx["bed"][2]) is None
        solo = sa.get(f"{BASE_URL}/api/sch/events/{ctx['solo']}").json()
        solo = solo.get("event", solo)
        assert solo["status"] == "cancelled"
        grp = sa.get(f"{BASE_URL}/api/sch/events/{ctx['group']}").json()
        grp = grp.get("event", grp)
        assert grp["status"] == "active" and rid not in grp["assigned_resident_ids"] and ctx["buddy"] in grp["assigned_resident_ids"]
        assert mdb.re_homework_tasks.find_one({"id": ctx["hw"]})["status"] == "closed"
        hist = mdb.re_residents.find_one({"id": rid})["history"]
        assert any(h.get("to_status") == "archived" and "Program graduation" in (h.get("reason") or "") for h in hist)
        after = {x["id"]: x for x in sa.get(f"{BASE_URL}/api/fin/residents?status=all").json().get("residents", [])}.get(rid)
        if before is not None:
            assert after is not None
            for k in before:
                if "balance" in k or k in ("savings", "penalties", "owed"):
                    assert before[k] == after[k], k

    def test_already_archived(self, sa, ctx):
        assert sa.post(f"{BASE_URL}/api/re/residents/{ctx['rid']}/archive", json={"reason": "lost_contact"}).status_code == 409

    def test_pin_blocked_while_archived(self, ctx):
        r = requests.post(f"{BASE_URL}/api/lp/auth/login-pin", json={"identifier": PHONE, "pin": PIN})
        assert r.status_code in (401, 403), r.text

    def test_sa_status_to_archived_blocked(self, sa, ctx):
        r = sa.post(f"{BASE_URL}/api/re/sa/residents/{ctx['buddy']}/status", json={"to": "archived"})
        assert r.status_code == 422, r.text
        r = sa.post(f"{BASE_URL}/api/re/sa/residents/{ctx['rid']}/status", json={"to": "active"})
        assert r.status_code == 422, r.text

    def test_sa_statuses_exclude_archived(self, sa):
        d = sa.get(f"{BASE_URL}/api/re/sa/residents").json()
        assert "archived" not in d["statuses"]

    def test_views(self, sa, ctx):
        counts = {}
        for v in ("active", "archived", "inactive", "all"):
            r = sa.get(f"{BASE_URL}/api/fin/residents?status={v}")
            assert r.status_code == 200, r.text
            rows = r.json().get("residents", [])
            counts[v] = len(rows)
            ids = {x["id"] for x in rows}
            if v in ("archived", "inactive", "all"):
                assert ctx["rid"] in ids
            else:
                assert ctx["rid"] not in ids
        assert counts["archived"] == counts["inactive"]
        assert counts["all"] == counts["active"] + counts["archived"]
        pb = sa.get(f"{BASE_URL}/api/re/pillar-board?view=archived").json()
        vc = pb["view_counts"]
        assert vc["all"] == vc["active"] + vc["archived"]
        assert len(pb["rows"]) == vc["archived"]
        print("fin counts", counts, "pillar view_counts", vc)

    def test_unarchive_restores_login(self, sa, staff, ctx, mdb):
        rid = ctx["rid"]
        assert staff.post(f"{BASE_URL}/api/re/residents/{rid}/unarchive").status_code == 403
        r = sa.post(f"{BASE_URL}/api/re/residents/{rid}/unarchive")
        assert r.status_code == 200, r.text
        assert r.json()["status"] == "active" and r.json()["housing"] is None
        assert sa.post(f"{BASE_URL}/api/re/residents/{rid}/unarchive").status_code == 409
        r = requests.post(f"{BASE_URL}/api/lp/auth/login-pin", json={"identifier": PHONE, "pin": PIN})
        assert r.status_code == 200, r.text
        assert mdb.re_homework_tasks.find_one({"id": ctx["hw"]})["status"] == "closed"
        solo = sa.get(f"{BASE_URL}/api/sch/events/{ctx['solo']}").json()
        assert solo.get("event", solo)["status"] == "cancelled"
