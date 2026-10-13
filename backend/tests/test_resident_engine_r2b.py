"""Resident Engine Round 2 Part B — properties, room assignments, incidents + SMS fan-out. Self-cleaning."""
import asyncio
import os
import sys
import uuid

import pytest
import requests
from dotenv import load_dotenv
from motor.motor_asyncio import AsyncIOMotorClient

HERE = os.path.dirname(__file__)
sys.path.insert(0, os.path.join(HERE, ".."))
load_dotenv(os.path.join(HERE, "..", ".env"))
load_dotenv(os.path.join(HERE, "..", "..", "frontend", ".env"))
API = f"{os.environ['REACT_APP_BACKEND_URL'].rstrip('/')}/api/re"
TAG = f"testsan{uuid.uuid4().hex[:6]}"
PW = "SanTest#2026"


def _db(fn):
    async def run():
        return await fn(AsyncIOMotorClient(os.environ["MONGO_URL"])[os.environ["DB_NAME"]])
    return asyncio.run(run())


def _login(email):
    r = requests.post(f"{API[:-3]}/auth/login", json={"email": email, "password": PW if "example" in email else os.environ["ADMIN_PASSWORD"]}, timeout=30)
    assert r.status_code == 200, r.text
    return {"Authorization": f"Bearer {r.json()['token']}"}


def call(c, who, method, path, body=None, **kw):
    return getattr(requests, method)(f"{API}{path}", headers=c[who], json=body, timeout=60, **kw)


@pytest.fixture(scope="module")
def c():
    ctx = {"sa": _login("william@theexchangealliance.org")}
    for who, perms in (("cao", ["cao"]), ("hm", ["house_manager"]), ("cm", ["case_manager"]), ("plain", [])):
        email = f"{TAG}_{who}@example.com"
        u = requests.post(f"{API[:-3]}/admin/users", headers=ctx["sa"], timeout=30,
                          json={"email": email, "password": PW, "name": f"TEST_SAN {who}"}).json()["user"]
        for k in perms:
            call(ctx, "sa", "put", f"/sa/staff/{u['id']}/permissions", {"key": k, "granted": True})
        ctx[who], ctx[f"{who}_id"] = _login(email), u["id"]
    _db(lambda db: db.users.update_one({"id": ctx["cao_id"]}, {"$set": {"mobile_phone_number": "+15555550123"}}))
    ctx["p1"] = call(ctx, "sa", "post", "/sanctuary/properties", {"property_name": f"{TAG} House", "total_beds": 2,
                                                                  "city": "Conway", "state": "SC", "zip": "29526",
                                                                  "house_manager_id": ctx["hm_id"]}).json()
    ctx["p2"] = call(ctx, "sa", "post", "/sanctuary/properties", {"property_name": f"{TAG} Annex", "total_beds": 1}).json()
    for n in ("A", "B", "C"):
        ctx[f"r{n}"] = call(ctx, "sa", "post", "/residents", {"first_name": TAG, "last_name": n}).json()["id"]
    yield ctx

    async def cleanup(db):
        pids = await db.re_properties.distinct("id", {"name": {"$regex": f"^{TAG}"}})
        rids = await db.re_residents.distinct("id", {"first_name": TAG})
        uids = await db.users.distinct("id", {"email": {"$regex": f"^{TAG}"}})
        await db.re_room_assignments.delete_many({"$or": [{"property_id": {"$in": pids}}, {"resident_id": {"$in": rids}}]})
        await db.re_incidents.delete_many({"property_id": {"$in": pids}})
        await db.sms_message_logs.delete_many({"category": "incident", "message_preview": {"$regex": TAG}})
        for coll in ("re_phase_history", "re_intake", "re_participant_state"):
            await db[coll].delete_many({"resident_id": {"$in": rids}})
        await db.re_residents.delete_many({"id": {"$in": rids}})
        await db.re_properties.delete_many({"id": {"$in": pids}})
        await db.users.delete_many({"id": {"$in": uids}})
    _db(cleanup)


def test_property_create_rules(c):
    assert c["p1"]["status"] == "active" and c["p1"]["house_manager"]["email"].startswith(TAG)
    assert (c["p1"]["total_beds"], c["p1"]["active_beds"], c["p1"]["vacant_beds"]) == (2, 0, 2)
    assert call(c, "cao", "post", "/sanctuary/properties", {"property_name": "x", "total_beds": 1}).status_code == 403
    assert call(c, "sa", "post", "/sanctuary/properties", {"property_name": " ", "total_beds": 1}).status_code == 422
    assert call(c, "sa", "post", "/sanctuary/properties", {"property_name": "x", "total_beds": -1}).status_code == 422
    assert call(c, "sa", "patch", f"/sanctuary/properties/{c['p2']['id']}", {"house_manager_id": c["cm_id"]}).status_code == 422
    e = call(c, "sa", "patch", f"/sanctuary/properties/{c['p2']['id']}", {"notes": f"{TAG} n", "zip": "29527"}).json()
    assert e["zip"] == "29527" and "edited" in e["history"][-1]["note"]


def test_property_visibility(c):
    mine = lambda who: [x["id"] for x in call(c, who, "get", "/sanctuary/properties").json()["records"] if x["name"].startswith(TAG)]
    assert sorted(mine("cao")) == sorted([c["p1"]["id"], c["p2"]["id"]]) and sorted(mine("sa")) == sorted(mine("cao"))
    assert mine("hm") == [c["p1"]["id"]]
    assert call(c, "hm", "get", f"/sanctuary/properties/{c['p2']['id']}").status_code == 404
    assert call(c, "cm", "get", "/sanctuary/properties").status_code == 403
    assert call(c, "plain", "get", "/sanctuary/room-assignments").status_code == 403


def test_room_assignment_uniqueness_and_sync(c):
    a = call(c, "sa", "post", "/sanctuary/room-assignments", {"resident_id": c["rA"], "property_id": c["p1"]["id"],
                                                               "room_label": "Room 3A", "move_in_date": "2026-10-01"})
    assert a.status_code == 201 and a.json()["status"] == "active" and a.json()["property_name"] == f"{TAG} House"
    res = call(c, "sa", "get", f"/residents/{c['rA']}").json()
    assert res["housing"]["property_id"] == c["p1"]["id"] and res["history"][-1]["type"] == "room_assignment"
    assert call(c, "sa", "post", "/sanctuary/room-assignments", {"resident_id": c["rA"], "property_id": c["p2"]["id"],
                                                                 "room_label": "R1", "move_in_date": "2026-10-01"}).status_code == 409
    assert call(c, "cao", "post", "/sanctuary/room-assignments", {"resident_id": c["rB"], "property_id": c["p2"]["id"],
                                                                  "room_label": "R1", "move_in_date": "2026-10-01"}).status_code == 403
    assert call(c, "sa", "post", "/sanctuary/room-assignments", {"resident_id": c["rB"], "property_id": c["p2"]["id"],
                                                                 "room_label": "R1", "move_in_date": "2026-10-01"}).status_code == 201
    assert call(c, "sa", "post", "/sanctuary/room-assignments", {"resident_id": c["rC"], "property_id": c["p2"]["id"],
                                                                 "room_label": "R2", "move_in_date": "2026-10-01"}).status_code == 409
    p1 = call(c, "sa", "get", f"/sanctuary/properties/{c['p1']['id']}").json()
    assert (p1["active_beds"], p1["occupancy_pct"]) == (1, 50.0)
    hm = call(c, "hm", "get", "/sanctuary/room-assignments").json()["records"]
    assert [x["resident_id"] for x in hm] == [c["rA"]]
    assert call(c, "sa", "patch", f"/sanctuary/properties/{c['p1']['id']}/deactivate").status_code == 409
    aid = a.json()["id"]
    assert call(c, "sa", "patch", f"/sanctuary/room-assignments/{aid}/end", {"note": ""}).status_code == 422
    e = call(c, "sa", "patch", f"/sanctuary/room-assignments/{aid}/end", {"note": "moved to annex"}).json()
    assert e["status"] == "ended" and e["move_out_reason"] == "moved to annex" and e["move_out_date"]
    assert call(c, "sa", "patch", f"/sanctuary/room-assignments/{aid}/end", {"note": "x"}).status_code == 409
    assert call(c, "sa", "get", f"/residents/{c['rA']}").json()["housing"] is None
    again = call(c, "sa", "post", "/sanctuary/room-assignments", {"resident_id": c["rA"], "property_id": c["p1"]["id"],
                                                                   "room_label": "Room 4", "move_in_date": "2026-10-05"})
    assert again.status_code == 201
    hist = call(c, "sa", "get", "/sanctuary/room-assignments", params={"resident_id": c["rA"]}).json()["records"]
    assert sorted(x["status"] for x in hist) == ["active", "ended"]


def test_status_exit_ends_assignment_and_property_status(c):
    call(c, "sa", "post", f"/sa/residents/{c['rB']}/status", {"to": "exited", "reason": "left program"})
    rows = call(c, "sa", "get", "/sanctuary/room-assignments", params={"resident_id": c["rB"]}).json()["records"]
    assert rows[0]["status"] == "ended" and "exited" in rows[0]["move_out_reason"]
    d = call(c, "sa", "patch", f"/sanctuary/properties/{c['p2']['id']}/deactivate").json()
    assert d["status"] == "inactive" and d["history"][-1]["to_status"] == "inactive"
    assert call(c, "sa", "post", "/sanctuary/room-assignments", {"resident_id": c["rC"], "property_id": c["p2"]["id"],
                                                                 "room_label": "R", "move_in_date": "2026-10-01"}).status_code == 409
    assert call(c, "sa", "patch", f"/sanctuary/properties/{c['p2']['id']}/activate").json()["status"] == "active"
    s = call(c, "sa", "get", "/sanctuary/properties/summary").json()
    assert s["count"] >= 2 and 0 <= s["occupancy_pct"]
    rs = call(c, "sa", "get", "/sanctuary/room-assignments/summary").json()
    assert rs["count"] >= 1 and rs["vacant"] >= 2


def inc(c, who="cm", **kw):
    body = {"property_id": c["p1"]["id"], "resident_ids": [c["rA"]], "incident_date": "2026-10-10",
            "incident_type": "altercation", "description": f"{TAG} argument in kitchen", "action_taken": "separated", **kw}
    return call(c, who, "post", "/sanctuary/incidents", body)


def test_incident_filing_and_sms_fanout(c):
    assert inc(c, who="plain").status_code == 403
    assert inc(c, who="hm").status_code == 403
    assert inc(c, incident_type="fire").status_code == 422
    assert inc(c, resident_ids=["nope"]).status_code == 422
    assert inc(c, description=" ").status_code == 422
    r = inc(c)
    assert r.status_code == 201, r.text
    d = r.json()
    assert d["status"] == "open" and d["reported_by"]["email"].startswith(TAG)
    targets = {a["user_id"] for a in d["sms_attempts"]}
    assert c["cao_id"] in targets and c["hm_id"] not in targets and c["cm_id"] not in targets
    assert d["sms_sent"] == any(a["status"] == "sent" for a in d["sms_attempts"])
    log = _db(lambda db: db.sms_message_logs.find_one({"category": "incident", "recipient_phone": "+15555550123",
                                                         "message_preview": {"$regex": TAG}}))
    assert log and log["status"] in {a["status"] for a in d["sms_attempts"]}
    stored = _db(lambda db: db.re_incidents.find_one({"id": d["id"]}))
    assert stored["sms_sent"] == d["sms_sent"] and stored["sms_attempts"]


def test_incident_transitions_and_visibility(c):
    a, b = inc(c).json(), inc(c, who="sa", property_id=c["p2"]["id"], incident_type="medical").json()
    assert call(c, "cm", "patch", f"/sanctuary/incidents/{a['id']}/resolve", {"note": "x"}).status_code == 403
    assert call(c, "sa", "patch", f"/sanctuary/incidents/{a['id']}/resolve", {"note": ""}).status_code == 422
    esc = call(c, "sa", "patch", f"/sanctuary/incidents/{b['id']}/escalate", {"note": "ER visit"}).json()
    assert esc["status"] == "escalated" and esc["resolution_notes"] == "ER visit"
    assert call(c, "sa", "get", "/sanctuary/incidents").json()["records"][0]["status"] == "escalated"
    res = call(c, "sa", "patch", f"/sanctuary/incidents/{a['id']}/resolve", {"note": "talked it out"}).json()
    assert res["status"] == "resolved" and res["resolved_by"]
    cl = call(c, "sa", "patch", f"/sanctuary/incidents/{a['id']}/close", {}).json()
    assert cl["status"] == "closed" and [h["to_status"] for h in cl["history"]] == ["open", "resolved", "closed"]
    assert call(c, "sa", "patch", f"/sanctuary/incidents/{a['id']}/resolve", {"note": "x"}).status_code == 409
    hm_ids = {x["id"] for x in call(c, "hm", "get", "/sanctuary/incidents").json()["records"]}
    assert a["id"] in hm_ids and b["id"] not in hm_ids
    cm_ids = {x["id"] for x in call(c, "cm", "get", "/sanctuary/incidents").json()["records"]}
    assert a["id"] in cm_ids and b["id"] not in cm_ids
    cao_ids = {x["id"] for x in call(c, "cao", "get", "/sanctuary/incidents").json()["records"]}
    assert {a["id"], b["id"]} <= cao_ids
    s = call(c, "sa", "get", "/sanctuary/incidents/summary").json()
    assert s["escalated"] >= 1 and s["open"] >= 1


def test_housing_migration(c):
    rid = call(c, "sa", "post", "/residents", {"first_name": TAG, "last_name": "Mig"}).json()["id"]
    _db(lambda db: db.re_residents.update_one({"id": rid}, {"$set": {"housing": {"property_id": c["p1"]["id"], "room_id": None, "bed_id": None}}}))
    from resident_engine import sanctuary
    _db(sanctuary.migrate)
    _db(sanctuary.migrate)
    rows = call(c, "sa", "get", "/sanctuary/room-assignments", params={"resident_id": rid}).json()["records"]
    assert len(rows) == 1 and rows[0]["status"] == "active" and rows[0]["assigned_by"]["name"] == "migration"


def test_caps(c):
    m = requests.get(f"{API[:-3]}/nex-os/capability-metrics", headers=c["sa"], timeout=60).json()["metrics"]
    assert {"cap_re_properties", "cap_re_room_assignments", "cap_re_incidents"} <= set(m)
