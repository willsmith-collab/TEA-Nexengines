# 10-Step Impact Flow (/api/re/impact-flow): steps/summary shape, auth, placement gates (Z- residents, restored), referrals, daily-cost (SA only)
import os
import uuid
from datetime import datetime, timezone

import bcrypt
import pytest
import requests
from dotenv import load_dotenv
from pymongo import MongoClient

load_dotenv("/app/backend/.env")
load_dotenv("/app/frontend/.env")
BASE_URL = os.environ.get("REACT_APP_BACKEND_URL").rstrip("/")
API = f"{BASE_URL}/api/re/impact-flow"
db = MongoClient(os.environ["MONGO_URL"])[os.environ["DB_NAME"]]
NOW = datetime.now(timezone.utc).isoformat()
Z_WILL = "a142a15d-3913-4c9c-820c-ed389613c8d9"
Z_TIM = "74490b99-3db6-46ea-b815-2989fe133349"
S = {}


def login(email, pw):
    r = requests.post(f"{BASE_URL}/api/auth/login", json={"email": email, "password": pw})
    assert r.status_code == 200, r.text
    return {"Authorization": f"Bearer {r.json()['token']}"}


def flow(h=None):
    r = requests.get(API, headers=h or S["sa"])
    assert r.status_code == 200, r.text
    return r.json()


def step_of(d, pid):
    for s in d["steps"]:
        for p in s["people"]:
            if p["id"] == pid:
                return s["id"], p
    return None, None


@pytest.fixture(scope="module", autouse=True)
def env():
    uid, email = f"TEST_{uuid.uuid4()}", f"test_impact_staff_{uuid.uuid4().hex[:6]}@example.com"
    db.users.insert_one({"id": uid, "email": email, "name": "TEST_Impact Staff", "role": "staff", "status": "active", "staff_permissions": [],
                         "password_hash": bcrypt.hashpw(b"TestPass123!", bcrypt.gensalt()).decode(), "created_at": NOW})
    S["tim"] = (db.re_residents.find_one({"id": Z_TIM}, {"_id": 0, "welcome_seen_at": 1}) or {}).get("welcome_seen_at")
    S["cfg"] = db.app_settings.find_one({"key": "impact_flow"}, {"_id": 0})
    S["sa"] = login("qa.sa@theexchangealliance.org", "QaSuper2026!x")
    S["staff"] = login(email, "TestPass123!")
    yield
    db.users.delete_one({"id": uid})
    db.par_referrals.delete_many({"id": {"$regex": "^TEST_IMPACT"}})
    db.doc_requests.delete_many({"id": {"$regex": "^TEST_IMPACT"}})
    db.re_residents.update_one({"id": Z_TIM}, {"$set": {"welcome_seen_at": S["tim"]}} if S["tim"] else {"$unset": {"welcome_seen_at": ""}})
    restore_cfg()


def restore_cfg():
    db.app_settings.delete_one({"key": "impact_flow"})
    if S.get("cfg"):
        db.app_settings.insert_one(dict(S["cfg"]))


def test_auth_required():
    assert requests.get(API).status_code == 401


def test_shape_and_steps():
    d = flow()
    assert [s["id"] for s in d["steps"]] == [f"{i:02d}" for i in range(1, 11)]
    titles = [s["title"] for s in d["steps"]]
    assert titles[0] == "Referral In" and titles[9] == "Own Place & Leadership"
    for s in d["steps"]:
        for k in ("id", "title", "about", "count", "people", "cost", "earned", "saved"):
            assert k in s
        assert s["count"] == len(s["people"])
    for k in ("in_program", "graduates", "exited_early", "referrals", "earned", "saved", "avg_cost", "cost_per_graduate"):
        assert k in d["summary"]


def test_staff_non_sa_can_read():
    d = flow(S["staff"])
    assert len(d["steps"]) == 10


def test_counts_sum_matches_db():
    d = flow()
    active = db.re_residents.count_documents({"status": "active"})
    grads = db.re_residents.count_documents({"status": "archived", "archive_reason": "program_graduation"})
    refs = db.par_referrals.count_documents({"status": {"$in": ["submitted", "reviewing", "accepted"]}, "resident_id": None})
    assert sum(s["count"] for s in d["steps"]) == active + grads + refs
    assert d["summary"]["graduates"] == grads == d["steps"][9]["count"]
    assert d["summary"]["in_program"] == active
    assert d["summary"]["referrals"] == refs
    assert d["summary"]["exited_early"] == db.re_residents.count_documents({"status": "archived", "archive_reason": {"$ne": "program_graduation"}})


def test_welcome_seen_moves_out_of_04():
    db.re_residents.update_one({"id": Z_TIM}, {"$unset": {"welcome_seen_at": ""}})
    st, p = step_of(flow(), Z_TIM)
    assert st == "04" and p["next"] == "Watch the welcome tour"
    db.re_residents.update_one({"id": Z_TIM}, {"$set": {"welcome_seen_at": NOW}})
    try:
        st2, p2 = step_of(flow(), Z_TIM)
        assert st2 > "04", st2
        assert st2 == "05" and p2["next"] == "Log first paycheck · PMC job sign-off"  # no paycheck, no PMC sign-off
    finally:
        db.re_residents.update_one({"id": Z_TIM}, {"$unset": {"welcome_seen_at": ""}})


def test_pending_doc_moves_to_04():
    st, _ = step_of(flow(), Z_WILL)
    assert st == "05"
    db.doc_requests.insert_one({"id": "TEST_IMPACT_doc", "person_id": Z_WILL, "person_type": "resident", "status": "pending", "created_at": NOW})
    try:
        st2, p2 = step_of(flow(), Z_WILL)
        assert st2 == "04" and p2["next"] == "Sign pending documents"
    finally:
        db.doc_requests.delete_one({"id": "TEST_IMPACT_doc"})
    assert step_of(flow(), Z_WILL)[0] == "05"


def test_referrals_placed():
    db.par_referrals.insert_many([{"id": "TEST_IMPACT_ref1", "first_name": "TEST_Ref", "last_name": "Sub", "status": "submitted", "created_at": NOW},
                                  {"id": "TEST_IMPACT_ref2", "first_name": "TEST_Ref", "last_name": "Rev", "status": "reviewing", "created_at": NOW}])
    try:
        d = flow()
        assert step_of(d, "TEST_IMPACT_ref1")[0] == "01"
        assert step_of(d, "TEST_IMPACT_ref2")[0] == "02"
        assert step_of(d, "TEST_IMPACT_ref2")[1]["kind"] == "referral"
        assert d["summary"]["in_program"] == db.re_residents.count_documents({"status": "active"})
    finally:
        db.par_referrals.delete_many({"id": {"$regex": "^TEST_IMPACT"}})


def test_daily_cost_permissions_and_validation():
    assert requests.put(f"{API}/daily-cost", headers=S["staff"], json={"daily_cost": 50}).status_code == 403
    assert requests.put(f"{API}/daily-cost", headers=S["sa"], json={"daily_cost": -1}).status_code == 422
    assert requests.put(f"{API}/daily-cost", json={"daily_cost": 5}).status_code == 401


def test_daily_cost_applied():
    r = requests.put(f"{API}/daily-cost", headers=S["sa"], json={"daily_cost": 42.5})
    assert r.status_code == 200 and r.json()["daily_cost"] == 42.5
    d = flow()
    assert d["daily_cost"] == 42.5
    for s in d["steps"]:
        res = [p for p in s["people"] if p["kind"] == "resident"]
        for p in res:
            assert p["cost"] == round(p["days"] * 42.5, 2)
        assert s["cost"] == pytest.approx(sum(p["cost"] or 0 for p in s["people"]), abs=0.05)
    assert d["summary"]["avg_cost"] is not None
    if d["summary"]["graduates"]:
        assert d["summary"]["cost_per_graduate"] is not None
    db.app_settings.delete_one({"key": "impact_flow"})
    d2 = flow()
    assert d2["daily_cost"] is None and d2["summary"]["avg_cost"] is None
    restore_cfg()  # keep the owner's real daily cost if one was set
