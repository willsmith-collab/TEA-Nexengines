# Archived residents hidden from staff work lists/counts (pillars, paychecks, savings, rent-roll, program-fees,
# campus-checkout board/recent/history, sch events, pillar-health, nex-os pillar KPIs, problems, impact-flow step 10)
# + archive/unarchive round-trip on Z-Tim (seeded TEST_ rows, fully restored afterwards)
import copy
import os
import uuid
from datetime import datetime, timedelta, timezone

import pytest
import requests
from dotenv import load_dotenv
from pymongo import MongoClient

load_dotenv("/app/backend/.env")
load_dotenv("/app/frontend/.env")
BASE_URL = os.environ.get("REACT_APP_BACKEND_URL").rstrip("/")
db = MongoClient(os.environ["MONGO_URL"])[os.environ["DB_NAME"]]
Z_TIM = "74490b99-3db6-46ea-b815-2989fe133349"
S = {}


@pytest.fixture(scope="module", autouse=True)
def sa():
    r = requests.post(f"{BASE_URL}/api/auth/login", json={"email": "qa.sa@theexchangealliance.org", "password": "QaSuper2026!x"})
    if r.status_code != 200:
        pytest.skip(f"login failed {r.status_code}")
    S["h"] = {"Authorization": f"Bearer {r.json()['token']}"}


def get(path, **params):
    r = requests.get(f"{BASE_URL}/api{path}", headers=S["h"], params=params, timeout=60)
    assert r.status_code == 200, f"{path} {r.status_code} {r.text[:300]}"
    return r.json()


def arch():
    return set(db.re_residents.distinct("id", {"status": "archived"}))


LISTS = [
    ("/re/pillar-assignments", {}, "assignments"),
    ("/re/pillar-assignments", {"status": "pending"}, "assignments"),
    ("/re/pillar-assignments", {"status": "resident_submitted"}, "assignments"),
    ("/re/pillar-assignments", {"status": "staff_assessed"}, "assignments"),
    ("/fin/paychecks", {"view": "active"}, "paychecks"),
    ("/fin/paychecks", {"view": "all"}, "paychecks"),
    ("/fin/savings/requests", {}, "requests"),
    ("/fin/rent-roll", {}, "records"),
    ("/fin/program-fees", {}, "records"),
    ("/lp/admin/campus-checkout/recent", {"limit": 500}, "rows"),
    ("/lp/admin/campus-checkout/board", {}, "off_campus"),
    ("/lp/admin/campus-checkout/history", {"limit": 1000}, "rows"),
]


# ---- lists without resident_id contain zero archived residents
@pytest.mark.parametrize("path,params,key", LISTS)
def test_list_excludes_archived(path, params, key):
    a = arch()
    rows = get(path, **params)[key]
    bad = [x.get("resident_id") for x in rows if x.get("resident_id") in a]
    assert not bad, f"{path} {params}: {len(bad)} archived rows"


# ---- with resident_id=<archived> the history is still returned
@pytest.mark.parametrize("path,coll,key,extra", [
    ("/re/pillar-assignments", "re_pillar_assignments", "assignments", {}),
    ("/fin/paychecks", "fin_paychecks", "paychecks", {"view": "all"}),
    ("/fin/savings/requests", "fin_savings_requests", "requests", {}),
])
def test_archived_resident_history_preserved(path, coll, key, extra):
    a = list(arch())
    rid = db[coll].find_one({"resident_id": {"$in": a}, "archived": {"$ne": True}}, {"_id": 0, "resident_id": 1})
    if not rid:
        pytest.skip(f"no {coll} rows for archived residents")
    rid = rid["resident_id"]
    expected = db[coll].count_documents({"resident_id": rid, "archived": {"$ne": True}}) if key != "paychecks" else db[coll].count_documents({"resident_id": rid})
    rows = get(path, resident_id=rid, **extra)[key]
    assert len(rows) == expected and len(rows) > 0
    assert all(x["resident_id"] == rid for x in rows)


# ---- sch events
def test_events_exclude_all_archived():
    a = arch()
    ev = get("/sch/events")["events"]
    bad = [e["id"] for e in ev if e.get("assigned_resident_ids") and all(r in a for r in e["assigned_resident_ids"])]
    assert not bad, f"{len(bad)} all-archived events shown"
    exp = db.sch_events.count_documents({"status": {"$ne": "cancelled"}, "archived": {"$ne": True},
                                         "$or": [{"assigned_resident_ids": {"$in": [None, []]}}, {"assigned_resident_ids": {"$exists": False}},
                                                 {"assigned_resident_ids": {"$elemMatch": {"$nin": list(a)}}}]})
    assert len(ev) == min(exp, 3000)


def test_events_by_archived_resident_returned():
    a = list(arch())
    e = db.sch_events.find_one({"assigned_resident_ids": {"$in": a}, "status": {"$ne": "cancelled"}, "archived": {"$ne": True}}, {"_id": 0})
    if not e:
        pytest.skip("no events for archived residents")
    rid = next(r for r in e["assigned_resident_ids"] if r in a)
    ev = get("/sch/events", resident_id=rid)["events"]
    assert e["id"] in [x["id"] for x in ev]


# ---- counts
def test_pillar_health_counts():
    a = list(arch())
    d = get("/re/pillar-health")
    for p in d["pillars"]:
        f = {"pillar_id": p["id"], "resident_id": {"$nin": a}}
        for st in ("pending", "resident_submitted", "staff_assessed"):
            assert p[st] == db.re_pillar_assignments.count_documents({**f, "status": st}), (p["id"], st)
        assert p["overdue"] == db.re_homework_tasks.count_documents({**f, "status": "overdue"})
    assert d["residents_tracked"] == db.re_participant_state.count_documents({"resident_id": {"$nin": a}})


def test_nex_os_pillar_kpis():
    a = list(arch())
    k = {x["id"]: x["value"] for x in get("/nex-os/kpis", vertical="pillar_engine", mode="live")["kpis"]}
    pa = db.re_pillar_assignments
    live = {"resident_id": {"$nin": a}}
    month = datetime.now(timezone.utc).strftime("%Y-%m")
    assert k["open_tasks"] == pa.count_documents({"status": "pending", **live})
    assert k["awaiting"] == pa.count_documents({"status": "resident_submitted", **live})
    assert k["assessed"] == pa.count_documents({**live, "status": "staff_assessed", "staff_response_at": {"$regex": f"^{month}"}})
    assert k["open_tasks"] < pa.count_documents({"status": "pending"}) or pa.count_documents({"status": "pending", "resident_id": {"$in": a}}) == 0


def test_problems_no_archived():
    a = arch()
    probs = get("/problems")["problems"]
    assert not [p for p in probs if p.get("resident_id") in a]


def test_impact_flow_step10_no_next():
    d = get("/re/impact-flow")
    s10 = next(s for s in d["steps"] if s["id"] == "10")
    assert all(p["next"] == "" for p in s10["people"])
    others = [p for s in d["steps"] if s["id"] != "10" for p in s["people"]]
    assert others and all(p["next"] for p in others)


# ---- archive -> hidden, unarchive -> back (Z-Tim, seeded TEST_ rows)
def test_archive_unarchive_roundtrip():
    tag = f"TEST_arch_{uuid.uuid4().hex[:8]}"
    t0 = datetime.now(timezone.utc).isoformat()
    res_snap = db.re_residents.find_one({"id": Z_TIM}, {"_id": 0})
    rooms_snap = list(db.re_room_assignments.find({"resident_id": Z_TIM}))
    assert res_snap["status"] == "active"
    other = next(iter(arch()))
    seeds = {}

    def clone(coll, flt, **over):
        src = db[coll].find_one(flt, {"_id": 0})
        assert src, coll
        doc = {**copy.deepcopy(src), "id": f"{tag}_{coll}", **over}
        db[coll].insert_one(dict(doc))
        seeds[coll] = doc["id"]

    past = (datetime.now(timezone.utc) - timedelta(days=2)).isoformat()
    past_end = (datetime.now(timezone.utc) - timedelta(days=2) + timedelta(hours=1)).isoformat()
    try:
        clone("re_pillar_assignments", {"status": "pending"}, resident_id=Z_TIM, archived=False)
        clone("fin_paychecks", {}, resident_id=Z_TIM, archived=False, status="pending_verification")
        clone("fin_savings_requests", {}, resident_id=Z_TIM, archived=False)
        clone("re_campus_checkouts", {"returned_at": None}, resident_id=Z_TIM, archived=False, returned_at=None, left_at=datetime.now(timezone.utc).isoformat())
        clone("sch_events", {"status": "active"}, assigned_resident_ids=[Z_TIM], status="active", archived=False, start_time=past, end_time=past_end)
        mixed = f"{tag}_mixed"
        src = db.sch_events.find_one({"status": "active"}, {"_id": 0})
        db.sch_events.insert_one({**src, "id": mixed, "assigned_resident_ids": [other, Z_TIM], "status": "active", "archived": False,
                                  "start_time": past, "end_time": past_end})

        def present():
            return {
                "pa": seeds["re_pillar_assignments"] in [x["id"] for x in get("/re/pillar-assignments")["assignments"]],
                "pc": seeds["fin_paychecks"] in [x["id"] for x in get("/fin/paychecks")["paychecks"]],
                "sv": seeds["fin_savings_requests"] in [x["id"] for x in get("/fin/savings/requests")["requests"]],
                "rr": Z_TIM in [x["resident_id"] for x in get("/fin/rent-roll")["records"]],
                "board": seeds["re_campus_checkouts"] in [x["id"] for x in get("/lp/admin/campus-checkout/board")["off_campus"]],
                "recent": seeds["re_campus_checkouts"] in [x["id"] for x in get("/lp/admin/campus-checkout/recent", limit=500)["rows"]],
                "hist": seeds["re_campus_checkouts"] in [x["id"] for x in get("/lp/admin/campus-checkout/history", limit=1000)["rows"]],
                "ev": seeds["sch_events"] in [x["id"] for x in get("/sch/events")["events"]],
            }

        before = present()
        assert all(before.values()), before
        reasons = [x["key"] for x in get("/re/residents/archive/reasons")["reasons"]]
        reason = "other" if "other" in reasons else reasons[-1]
        assert reason != "program_graduation"
        r = requests.post(f"{BASE_URL}/api/re/residents/{Z_TIM}/archive", headers=S["h"], json={"reason": reason, "notes": tag})
        assert r.status_code == 200, r.text
        during = present()
        assert not any(during.values()), during
        ev_all = {x["id"] for x in get("/sch/events")["events"]}
        # mixed event (other archived + Z-Tim archived) -> now all archived -> hidden
        assert mixed not in ev_all
        # resident_id param still returns history
        assert seeds["re_pillar_assignments"] in [x["id"] for x in get("/re/pillar-assignments", resident_id=Z_TIM)["assignments"]]
        assert seeds["fin_paychecks"] in [x["id"] for x in get("/fin/paychecks", resident_id=Z_TIM)["paychecks"]]
        assert seeds["sch_events"] in [x["id"] for x in get("/sch/events", resident_id=Z_TIM)["events"]]
        assert Z_TIM not in [p.get("resident_id") for p in get("/problems")["problems"]]

        r = requests.post(f"{BASE_URL}/api/re/residents/{Z_TIM}/unarchive", headers=S["h"])
        assert r.status_code == 200, r.text
        after = present()
        assert all(after.values()), after
        assert mixed in {x["id"] for x in get("/sch/events")["events"]}  # mixed archived+active -> shown
    finally:
        if db.re_residents.find_one({"id": Z_TIM})["status"] == "archived":
            requests.post(f"{BASE_URL}/api/re/residents/{Z_TIM}/unarchive", headers=S["h"])
        for coll, sid in seeds.items():
            db[coll].delete_many({"id": sid})
        db.sch_events.delete_many({"id": {"$regex": f"^{tag}"}})
        db.fin_transactions.delete_many({"resident_id": Z_TIM, "type": {"$in": ["archive_sweep", "archive_return"]}, "created_at": {"$gte": t0}})
        db.fin_archived_funds.delete_many({"resident_id": Z_TIM, "created_at": {"$gte": t0}})
        for rm in rooms_snap:
            db.re_room_assignments.replace_one({"_id": rm["_id"]}, rm)
        keep = {k: res_snap.get(k) for k in ("status", "housing", "funds_swept_at")}
        db.re_residents.update_one({"id": Z_TIM}, {"$set": keep, "$unset": {k: "" for k in ("archived_at", "archived_by", "archive_reason", "archive_notes", "archive_closed", "previous_status", "previous_housing", "unarchived_at", "unarchived_by") if k not in res_snap}})
