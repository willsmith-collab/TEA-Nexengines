# Scheduler · Communications: "Who is to resolve" (resolver_id) on project cards
import os
import uuid
import pytest
import requests
from pymongo import MongoClient

BASE = os.environ.get("REACT_APP_BACKEND_URL").rstrip("/")
API = f"{BASE}/api"
SA_ID = "293dc85d-6327-46de-923c-db55950ff745"
TMP_ID = f"test-comm-resolver-{uuid.uuid4().hex[:8]}"  # temp TEST_ user with NO phone → no real text is sent
_db = MongoClient(os.environ.get("MONGO_URL", "mongodb://localhost:27017"))[os.environ.get("DB_NAME", "test_database")]


@pytest.fixture(scope="module")
def sa():
    r = requests.post(f"{API}/auth/sign-in", json={"identifier": "qa.sa@theexchangealliance.org", "pin": "246810"}, timeout=30)
    if r.status_code != 200:
        pytest.skip(f"login failed {r.status_code}")
    s = requests.Session()
    s.headers["Authorization"] = f"Bearer {r.json()['token']}"
    return s


@pytest.fixture(scope="module", autouse=True)
def tmp_user():
    _db.users.insert_one({"id": TMP_ID, "email": f"{TMP_ID}@example.test", "name": "TEST_Comm Resolver", "role": "staff", "status": "active", "active": True})
    yield TMP_ID
    _db.users.delete_one({"id": TMP_ID})


@pytest.fixture(scope="module")
def made(sa):
    ids = []
    yield ids
    for cid in ids:
        sa.post(f"{API}/sch/comm/cards/{cid}/archive", timeout=30)


def _new(sa, made, **kw):
    body = {"title": f"TEST_resolver {uuid.uuid4().hex[:6]}", "description": "t", "member_ids": [TMP_ID], "start_date": "2026-01-10", "resolve_by": "2026-02-01", **kw}
    r = sa.post(f"{API}/sch/comm/cards", json=body, timeout=30)
    if r.status_code == 200:
        made.append(r.json()["id"])
    return r


# Create validation
def test_create_without_resolver_422(sa, made):
    r = _new(sa, made)
    assert r.status_code == 422


def test_create_empty_resolver_422(sa, made):
    assert _new(sa, made, resolver_id="").status_code == 422


def test_create_non_member_resolver_422(sa, made):
    r = _new(sa, made, member_ids=[], resolver_id=TMP_ID)
    assert r.status_code == 422
    assert "on the card" in r.json()["detail"]


def test_create_with_self_resolver(sa, made):
    r = _new(sa, made, resolver_id=SA_ID)
    assert r.status_code == 200, r.text
    c = r.json()
    assert c["resolver_id"] == SA_ID
    g = sa.get(f"{API}/sch/comm/cards/{c['id']}", timeout=30).json()
    assert g["resolver_id"] == SA_ID
    assert {m["id"] for m in g["members"]} == {SA_ID, TMP_ID}


# List includes members + resolver_id
def test_list_has_members_and_resolver(sa, made):
    cid = _new(sa, made, resolver_id=TMP_ID).json()["id"]
    rows = sa.get(f"{API}/sch/comm/cards", timeout=30).json()["cards"]
    c = next(x for x in rows if x["id"] == cid)
    assert c["resolver_id"] == TMP_ID
    assert any(m["id"] == TMP_ID and m["name"] == "TEST_Comm Resolver" for m in c["members"])


# PUT /cards/{id}/resolver
def test_set_resolver_switch_and_persist(sa, made):
    cid = _new(sa, made, resolver_id=SA_ID).json()["id"]
    r = sa.put(f"{API}/sch/comm/cards/{cid}/resolver", json={"user_id": TMP_ID}, timeout=30)
    assert r.status_code == 200 and r.json()["resolver_id"] == TMP_ID
    assert sa.get(f"{API}/sch/comm/cards/{cid}", timeout=30).json()["resolver_id"] == TMP_ID


def test_set_resolver_non_member_422(sa, made):
    cid = _new(sa, made, resolver_id=SA_ID).json()["id"]
    r = sa.put(f"{API}/sch/comm/cards/{cid}/resolver", json={"user_id": "nobody-xyz"}, timeout=30)
    assert r.status_code == 422
    assert sa.get(f"{API}/sch/comm/cards/{cid}", timeout=30).json()["resolver_id"] == SA_ID


def test_set_resolver_empty_422(sa, made):
    cid = _new(sa, made, resolver_id=SA_ID).json()["id"]
    assert sa.put(f"{API}/sch/comm/cards/{cid}/resolver", json={"user_id": ""}, timeout=30).status_code == 422


def test_set_resolver_unknown_card_404(sa):
    assert sa.put(f"{API}/sch/comm/cards/nope-{uuid.uuid4().hex}/resolver", json={"user_id": SA_ID}, timeout=30).status_code == 404


def test_set_resolver_archived_409(sa, made):
    cid = _new(sa, made, resolver_id=SA_ID).json()["id"]
    sa.post(f"{API}/sch/comm/cards/{cid}/archive", timeout=30)
    assert sa.put(f"{API}/sch/comm/cards/{cid}/resolver", json={"user_id": TMP_ID}, timeout=30).status_code == 409


def test_legacy_card_no_resolver_can_be_set(sa, made):
    cid = _new(sa, made, resolver_id=SA_ID).json()["id"]
    _db.sch_comm_cards.update_one({"id": cid}, {"$unset": {"resolver_id": ""}})  # simulate an older card (own TEST_ card only)
    assert sa.get(f"{API}/sch/comm/cards/{cid}", timeout=30).json()["resolver_id"] is None
    rows = sa.get(f"{API}/sch/comm/cards", timeout=30).json()["cards"]
    assert next(x for x in rows if x["id"] == cid)["resolver_id"] is None
    assert sa.put(f"{API}/sch/comm/cards/{cid}/resolver", json={"user_id": SA_ID}, timeout=30).status_code == 200
    assert sa.get(f"{API}/sch/comm/cards/{cid}", timeout=30).json()["resolver_id"] == SA_ID


# Removing the resolver from members clears resolver_id; keeping them doesn't
def test_edit_members_removing_resolver_clears(sa, made):
    cid = _new(sa, made, resolver_id=TMP_ID).json()["id"]
    r = sa.patch(f"{API}/sch/comm/cards/{cid}", json={"member_ids": []}, timeout=30)
    assert r.status_code == 200 and r.json()["resolver_id"] is None
    assert sa.get(f"{API}/sch/comm/cards/{cid}", timeout=30).json()["resolver_id"] is None


def test_edit_title_keeps_resolver(sa, made):
    cid = _new(sa, made, resolver_id=TMP_ID).json()["id"]
    sa.patch(f"{API}/sch/comm/cards/{cid}", json={"title": "TEST_resolver renamed", "member_ids": [TMP_ID]}, timeout=30)
    assert sa.get(f"{API}/sch/comm/cards/{cid}", timeout=30).json()["resolver_id"] == TMP_ID


# Regression: resolve-by change with a note still works
def test_resolve_by_change_with_note(sa, made):
    cid = _new(sa, made, resolver_id=SA_ID).json()["id"]
    assert sa.post(f"{API}/sch/comm/cards/{cid}/messages", json={"body": "", "resolve_by": "2026-03-01"}, timeout=30).status_code == 422
    r = sa.post(f"{API}/sch/comm/cards/{cid}/messages", json={"body": "TEST_ moving", "resolve_by": "2026-03-01"}, timeout=30)
    assert r.status_code == 200
    g = sa.get(f"{API}/sch/comm/cards/{cid}", timeout=30).json()
    assert g["resolve_by"] == "2026-03-01" and g["resolve_history"][-1]["from"] == "2026-02-01"
    assert g["resolver_id"] == SA_ID


# SMS: picking a phoneless member doesn't log a text; picking self never texts
def test_no_sms_logged_for_phoneless_or_self(sa, made):
    cid = _new(sa, made, resolver_id=SA_ID).json()["id"]
    sa.put(f"{API}/sch/comm/cards/{cid}/resolver", json={"user_id": TMP_ID}, timeout=30)
    import time
    time.sleep(1.5)
    n = sum(_db[c].count_documents({"related.id": cid}) for c in _db.list_collection_names() if "sms" in c)
    assert n == 0
