# Scheduler · Communications: card Start Date / Resolve By (required on create, change only with a note, history)
import os
import uuid
import pytest
import requests

BASE = os.environ.get("REACT_APP_BACKEND_URL").rstrip("/")
API = f"{BASE}/api"
PDF = b"%PDF-1.4\n1 0 obj<<>>endobj\ntrailer<<>>\n%%EOF"


@pytest.fixture(scope="module")
def sa():
    r = requests.post(f"{API}/auth/sign-in", json={"identifier": "qa.sa@theexchangealliance.org", "pin": "246810"}, timeout=30)
    if r.status_code != 200:
        pytest.skip(f"login failed {r.status_code}")
    s = requests.Session()
    s.headers["Authorization"] = f"Bearer {r.json()['token']}"
    return s


@pytest.fixture(scope="module")
def made(sa):
    ids = []
    yield ids
    for cid in ids:
        sa.post(f"{API}/sch/comm/cards/{cid}/archive", timeout=30)


def _new(sa, made, **kw):
    body = {"title": f"TEST_dates {uuid.uuid4().hex[:6]}", "description": "t", "member_ids": [], "start_date": "2026-11-10", "resolve_by": "2026-12-01", "resolver_id": "293dc85d-6327-46de-923c-db55950ff745", **kw}
    r = sa.post(f"{API}/sch/comm/cards", json=body, timeout=30)
    if r.status_code == 200:
        made.append(r.json()["id"])
    return r


# Create validation
def test_create_requires_dates(sa, made):
    r = sa.post(f"{API}/sch/comm/cards", json={"title": "TEST_nodates", "member_ids": []}, timeout=30)
    assert r.status_code == 422
    r = sa.post(f"{API}/sch/comm/cards", json={"title": "TEST_nodates", "member_ids": [], "start_date": "2026-11-10"}, timeout=30)
    assert r.status_code == 422


def test_create_resolve_before_start(sa, made):
    r = _new(sa, made, resolve_by="2026-11-01")
    assert r.status_code == 422
    assert "before" in r.text


def test_create_invalid_calendar_date(sa, made):
    # regex-only validation: does an impossible date get stored?
    r = _new(sa, made, start_date="2026-11-10", resolve_by="2026-13-45")
    assert r.status_code == 422, f"impossible date accepted: {r.status_code}"


def test_create_and_get(sa, made):
    r = _new(sa, made)
    assert r.status_code == 200, r.text
    c = r.json()
    assert c["start_date"] == "2026-11-10" and c["resolve_by"] == "2026-12-01" and c["resolve_history"] == []
    g = sa.get(f"{API}/sch/comm/cards/{c['id']}", timeout=30).json()
    assert g["start_date"] == "2026-11-10" and g["resolve_by"] == "2026-12-01"
    lst = sa.get(f"{API}/sch/comm/cards", timeout=30).json()["cards"]
    row = next(x for x in lst if x["id"] == c["id"])
    assert row["resolve_by"] == "2026-12-01" and row["resolve_history"] == []
    for x in lst:  # older cards get fallbacks
        assert x.get("start_date") and "resolve_by" in x and isinstance(x["resolve_history"], list)


# Start date is fixed
def test_patch_cannot_change_dates(sa, made):
    cid = _new(sa, made).json()["id"]
    r = sa.patch(f"{API}/sch/comm/cards/{cid}", json={"title": "TEST_dates edited", "start_date": "2026-01-01", "resolve_by": "2027-01-01"}, timeout=30)
    assert r.status_code == 200
    g = sa.get(f"{API}/sch/comm/cards/{cid}", timeout=30).json()
    assert g["start_date"] == "2026-11-10" and g["resolve_by"] == "2026-12-01" and g["title"] == "TEST_dates edited"


# Resolve-by change via message
def test_change_needs_note_and_records_history(sa, made):
    cid = _new(sa, made).json()["id"]
    r = sa.post(f"{API}/sch/comm/cards/{cid}/messages", json={"body": "", "resolve_by": "2026-12-15"}, timeout=30)
    assert r.status_code == 422
    r = sa.post(f"{API}/sch/comm/cards/{cid}/messages", json={"body": "x", "resolve_by": "2026-11-01"}, timeout=30)
    assert r.status_code == 422
    r = sa.post(f"{API}/sch/comm/cards/{cid}/messages", json={"body": "TEST slipped", "resolve_by": "2026-12-15"}, timeout=30)
    assert r.status_code == 200, r.text
    assert r.json()["resolve_change"] == {"from": "2026-12-01", "to": "2026-12-15"}
    r = sa.post(f"{API}/sch/comm/cards/{cid}/messages", json={"body": "TEST again", "resolve_by": "2026-12-20"}, timeout=30)
    assert r.status_code == 200
    # same date → plain note, no history entry
    r = sa.post(f"{API}/sch/comm/cards/{cid}/messages", json={"body": "TEST same", "resolve_by": "2026-12-20"}, timeout=30)
    assert r.status_code == 200 and "resolve_change" not in r.json()
    g = sa.get(f"{API}/sch/comm/cards/{cid}", timeout=30).json()
    assert g["resolve_by"] == "2026-12-20"
    assert [(h["from"], h["to"]) for h in g["resolve_history"]] == [("2026-12-01", "2026-12-15"), ("2026-12-15", "2026-12-20")]
    assert all(set(h) >= {"from", "to", "at", "by"} for h in g["resolve_history"])
    tagged = [m for m in g["messages"] if m.get("resolve_change")]
    assert len(tagged) == 2


def test_change_via_multipart(sa, made):
    cid = _new(sa, made).json()["id"]
    url = f"{API}/sch/comm/cards/{cid}/messages/files"
    r = sa.post(url, data={"body": "", "resolve_by": "2026-12-15"}, files={"files": ("a.pdf", PDF, "application/pdf")}, timeout=60)
    assert r.status_code == 422
    r = sa.post(url, data={"body": "TEST pdf move", "resolve_by": "2026-12-09"}, files={"files": ("a.pdf", PDF, "application/pdf")}, timeout=60)
    assert r.status_code == 200, r.text
    assert r.json()["resolve_change"]["to"] == "2026-12-09"
    assert sa.get(f"{API}/sch/comm/cards/{cid}", timeout=30).json()["resolve_by"] == "2026-12-09"


def test_archived_card_cannot_change(sa, made):
    cid = _new(sa, made).json()["id"]
    sa.post(f"{API}/sch/comm/cards/{cid}/archive", timeout=30)
    r = sa.post(f"{API}/sch/comm/cards/{cid}/messages", json={"body": "TEST", "resolve_by": "2026-12-30"}, timeout=30)
    assert r.status_code == 409
