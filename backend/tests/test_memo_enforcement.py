# Memo enforcement (iteration 267): resident unread gate, confirm, staff unread-count, staff_view; showcase music file
import os
import requests
import pytest

BASE = os.environ.get("REACT_APP_BACKEND_URL").rstrip("/")
API = f"{BASE}/api/re"
RID = "066620f1-3c8d-435b-8efa-9fed19867fa9"
TOK = "rp_s9xbad1CVnlM9nCKdwtrgV6TnJdEVey1QRS2Bw3yCjk"
CREATED = []


@pytest.fixture(scope="module")
def sa():
    r = requests.post(f"{BASE}/api/auth/sign-in", json={"identifier": "qa.sa@theexchangealliance.org", "pin": "246810"})
    assert r.status_code == 200, r.text
    d = r.json()
    tok = d.get("token") or d.get("access_token")
    s = requests.Session()
    if tok:
        s.headers["Authorization"] = f"Bearer {tok}"
    else:
        s.cookies.update(r.cookies)
    me = s.get(f"{BASE}/api/auth/me").json()
    s.uid = (me.get("user") or me).get("id")
    yield s
    for mid in CREATED:
        s.patch(f"{API}/memos/{mid}/archive", json={"reason": "test cleanup"})


def unread_ids():
    r = requests.get(f"{API}/portal/memos/unread", params={"token": TOK})
    assert r.status_code == 200, r.text
    assert r.json()["staff_view"] is False
    return [m["id"] for m in r.json()["memos"]]


# Showcase music bed
def test_music_bed_v2():
    r = requests.get(f"{BASE}/media/showcase/music-bed-v2.mp3")
    assert r.status_code == 200
    assert "audio/mpeg" in r.headers.get("content-type", "")
    assert 3_400_000 < len(r.content) < 3_800_000


# Resident unread → confirm → staff reply makes it unread again
def test_resident_unread_cycle(sa):
    r = sa.post(f"{API}/memos", json={"resident_id": RID, "subject": "TEST_gate memo", "body": "TEST body", "send_text": False})
    assert r.status_code == 201, r.text
    mid = r.json()["id"]; CREATED.append(mid)
    assert mid in unread_ids()
    c = requests.post(f"{API}/portal/memos/{mid}/confirm", params={"token": TOK})
    assert c.status_code == 200 and c.json()["ok"] is True
    assert mid not in unread_ids()
    rp = sa.post(f"{API}/memos/{mid}/replies", json={"body": "TEST staff reply"})
    assert rp.status_code == 201
    assert mid in unread_ids()
    # resident reply also confirms
    rr = requests.post(f"{API}/portal/memos/{mid}/replies", params={"token": TOK}, json={"body": "TEST resident reply"})
    assert rr.status_code == 201 and rr.json()["reply"]["by_kind"] == "resident"
    assert mid not in unread_ids()


def test_confirm_wrong_memo_404():
    r = requests.post(f"{API}/portal/memos/does-not-exist/confirm", params={"token": TOK})
    assert r.status_code == 404


def test_staff_portal_session_no_gate(sa):
    r = sa.post(f"{API}/memos", json={"resident_id": RID, "subject": "TEST_staffview", "body": "b", "send_text": False})
    mid = r.json()["id"]; CREATED.append(mid)
    ps = sa.post(f"{API}/residents/{RID}/portal-session")
    assert ps.status_code in (200, 201), ps.text
    stok = ps.json().get("token")
    u = requests.get(f"{API}/portal/memos/unread", params={"token": stok})
    assert u.status_code == 200
    assert u.json() == {"memos": [], "staff_view": True}
    # staff confirm via session should not mark resident seen
    requests.post(f"{API}/portal/memos/{mid}/confirm", params={"token": stok})
    assert mid in unread_ids()
    requests.post(f"{API}/portal/memos/{mid}/confirm", params={"token": TOK})


# Resident → SA memo shows in staff unread-count; opening board clears
def test_staff_unread_count(sa):
    r = requests.post(f"{API}/portal/memos", params={"token": TOK}, json={"staff_id": sa.uid, "subject": "TEST_to SA", "body": "hi"})
    # QA SA is in TEST_EMAILS so resident can't address it directly -> 404 expected
    assert r.status_code == 404
    # Path that works: SA authors memo, resident replies
    r = sa.post(f"{API}/memos", json={"resident_id": RID, "subject": "TEST_SA authored", "body": "b", "send_text": False})
    mid = r.json()["id"]; CREATED.append(mid)
    requests.post(f"{API}/portal/memos/{mid}/replies", params={"token": TOK}, json={"body": "resident answer"})
    c = sa.get(f"{API}/memos/unread-count").json()
    assert c["unread"] >= 1
    assert any(x["resident_id"] == RID and x["count"] >= 1 for x in c["residents"])
    sa.get(f"{API}/memos", params={"resident_id": RID})
    c2 = sa.get(f"{API}/memos/unread-count").json()
    assert not any(x["resident_id"] == RID for x in c2["residents"])
    # resident reply → unread again
    requests.post(f"{API}/portal/memos/{mid}/replies", params={"token": TOK}, json={"body": "again"})
    c3 = sa.get(f"{API}/memos/unread-count").json()
    assert any(x["resident_id"] == RID for x in c3["residents"])
    sa.get(f"{API}/memos", params={"resident_id": RID})


def test_unread_count_requires_auth():
    assert requests.get(f"{API}/memos/unread-count").status_code in (401, 403)
