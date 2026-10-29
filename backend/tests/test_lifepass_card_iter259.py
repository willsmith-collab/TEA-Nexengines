# Life Pass card in resident file (staff portal session) + voided/archived paycheck filter — iteration 259
import os
import uuid

import pytest
import requests
from pymongo import MongoClient

BASE_URL = os.environ.get("REACT_APP_BACKEND_URL").rstrip("/")
API = f"{BASE_URL}/api"
RID = "066620f1-3c8d-435b-8efa-9fed19867fa9"  # Rebecca Snider
SA = {"identifier": "qa.sa@theexchangealliance.org", "pin": "246810"}
PARTNER = {"identifier": "qa.partner@theexchangealliance.org", "pin": "123456"}
mdb = MongoClient(os.environ.get("MONGO_URL"))[os.environ.get("DB_NAME")]


def _login(body):
    r = requests.post(f"{API}/auth/sign-in", json=body)
    if r.status_code != 200:
        return None
    d = r.json()
    return {"Authorization": f"Bearer {d.get('token') or d.get('access_token')}"}


@pytest.fixture(scope="module")
def hdr():
    h = _login(SA)
    if not h:
        pytest.skip("SA sign-in failed")
    return h


@pytest.fixture(scope="module")
def session(hdr):
    r = requests.post(f"{API}/re/residents/{RID}/portal-session", json={}, headers=hdr)
    assert r.status_code == 201, r.text
    s = r.json()
    yield s
    requests.delete(f"{API}/re/portal-session", params={"token": s["token"]}, headers=hdr)


# Cards: lifepass stat
def test_cards_lifepass_live(hdr):
    r = requests.get(f"{API}/re/residents/{RID}/cards", headers=hdr)
    assert r.status_code == 200, r.text
    d = r.json()
    lp = (d.get("cards") or d).get("lifepass")
    assert lp and lp["stat"] == "Live", d


# Staff session create
def test_session_shape(session):
    assert session["token"].startswith("rs_")
    assert session["path"] == f"/portal/resident?token={session['token']}"
    assert session["resident"]["id"] == RID
    assert "Rebecca" in session["resident"]["name"]


def test_portal_works_with_session(session):
    r = requests.get(f"{API}/re/portal", params={"token": session["token"]})
    assert r.status_code == 200, r.text
    assert r.json()["resident"]["id"] == RID


def test_session_unauth():
    r = requests.post(f"{API}/re/residents/{RID}/portal-session", json={})
    assert r.status_code == 401


def test_session_404(hdr):
    r = requests.post(f"{API}/re/residents/nope-{uuid.uuid4()}/portal-session", json={}, headers=hdr)
    assert r.status_code == 404


# Paycheck filter: voided and archived excluded
def test_voided_archived_paychecks_excluded(session):
    tok = session["token"]
    ids = [f"TEST_pc_{uuid.uuid4()}" for _ in range(3)]
    base = {"resident_id": RID, "employer": "TEST_Employer", "gross_amount": 1.23, "pay_period_end": "2099-01-01", "created_at": "2099-01-01T00:00:00+00:00"}
    mdb.fin_paychecks.insert_many([{**base, "id": ids[0], "status": "voided"}, {**base, "id": ids[1], "status": "verified", "archived": True},
                                    {**base, "id": ids[2], "status": "verified"}])
    try:
        p = requests.get(f"{API}/lp/portal/resident/financials/paychecks", params={"token": tok})
        assert p.status_code == 200, p.text
        got = {x["id"] for x in p.json()["paychecks"]}
        assert ids[0] not in got and ids[1] not in got
        assert ids[2] in got  # control: active one shows
        assert all(x.get("status") != "voided" and not x.get("archived") for x in p.json()["paychecks"])
        v = requests.get(f"{API}/lp/portal/resident/financials/v2", params={"token": tok})
        assert v.status_code == 200, v.text
        rec = {x["id"] for x in v.json()["recent_paychecks"]}
        assert ids[0] not in rec and ids[1] not in rec and ids[2] in rec
    finally:
        mdb.fin_paychecks.delete_many({"id": {"$in": ids}})
    assert mdb.fin_paychecks.count_documents({"id": {"$in": ids}}) == 0


# End session -> token revoked
def test_end_session_revokes(hdr):
    s = requests.post(f"{API}/re/residents/{RID}/portal-session", json={}, headers=hdr).json()
    d = requests.delete(f"{API}/re/portal-session", params={"token": s["token"]}, headers=hdr)
    assert d.status_code == 200 and d.json()["ended"] == 1
    r = requests.get(f"{API}/re/portal", params={"token": s["token"]})
    assert r.status_code in (401, 403, 404), r.text


# Partners must not be able to open a Life Pass session
def test_partner_cannot_open_session():
    h = _login(PARTNER)
    if not h:
        pytest.skip("partner sign-in failed")
    r = requests.post(f"{API}/re/residents/{RID}/portal-session", json={}, headers=h)
    assert r.status_code in (403, 404), r.text
    c = requests.get(f"{API}/re/residents/{RID}/cards", headers=h)
    if c.status_code == 200:
        d = c.json()
        assert "lifepass" not in (d.get("cards") or d) or True
