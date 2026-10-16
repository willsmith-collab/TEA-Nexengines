"""Iteration 80: Resident Engine Memo Board (staff + portal), public_resident phone hiding, Finance paycheck review queue.

Writes: TEST memos on Quashawn and on one other resident; all archived with reason 'test cleanup' at the end.
"""
import os

import pytest
import requests

BASE_URL = os.environ["REACT_APP_BACKEND_URL"].rstrip("/")
API = f"{BASE_URL}/api"
ADMIN = {"email": "qa.sa@theexchangealliance.org", "password": "QaSuper2026!x"}
Q = "83712329-d7ad-4e64-be95-c88ffc8380ee"
_kv = dict(p.split("=", 1) for p in open("/tmp/memo.txt").read().split())
TOK = _kv["TOK"]
CREATED = []


@pytest.fixture(scope="module")
def h():
    r = requests.post(f"{API}/auth/login", json=ADMIN, timeout=30)
    assert r.status_code == 200, r.text
    yield {"Authorization": f"Bearer {r.json()['token']}"}
    for mid in CREATED:
        requests.patch(f"{API}/re/memos/{mid}/archive", headers={"Authorization": f"Bearer {r.json()['token']}"},
                       json={"reason": "test cleanup"}, timeout=30)


@pytest.fixture(scope="module")
def other(h):
    r = requests.get(f"{API}/fin/residents?status=active", headers=h, timeout=30)
    for row in r.json()["residents"]:
        if row["id"] != Q:
            return row["id"]
    pytest.skip("no other resident")


@pytest.fixture(scope="module")
def memo(h):
    r = requests.post(f"{API}/re/memos", headers=h, json={"resident_id": Q, "subject": "TEST backend memo",
                                                           "body": "TEST body", "send_text": True}, timeout=30)
    assert r.status_code == 201, r.text
    CREATED.append(r.json()["id"])
    return r.json()


# Memo Board (staff)
class TestMemosStaff:
    def test_post(self, memo):
        assert memo["status"] == "open" and memo["resident_id"] == Q and memo["subject"] == "TEST backend memo"
        assert "sms" in memo and memo["sms"]["status"] in {"no_gateway", "no_phone", "sms_not_configured", "error", "queued", "sent"}
        print("SMS status:", memo["sms"])
        assert "_id" not in memo

    def test_post_no_text(self, h):
        r = requests.post(f"{API}/re/memos", headers=h, json={"resident_id": Q, "subject": "TEST no text", "body": "b", "send_text": False}, timeout=30)
        assert r.status_code == 201
        CREATED.append(r.json()["id"])
        assert r.json()["sms"]["status"] == "not_requested"

    def test_validation(self, h):
        assert requests.post(f"{API}/re/memos", headers=h, json={"resident_id": Q, "subject": "", "body": "b"}, timeout=30).status_code == 422
        assert requests.post(f"{API}/re/memos", headers=h, json={"resident_id": "nope", "subject": "TEST", "body": "b"}, timeout=30).status_code in (403, 404)
        assert requests.post(f"{API}/re/memos", json={"resident_id": Q, "subject": "TEST", "body": "b"}, timeout=30).status_code in (401, 403)

    def test_list(self, h, memo):
        r = requests.get(f"{API}/re/memos", headers=h, params={"resident_id": Q}, timeout=30)
        assert r.status_code == 200
        ms = r.json()["memos"]
        assert any(m["id"] == memo["id"] for m in ms)
        assert all(m["status"] == "open" for m in ms)

    def test_staff_reply(self, h, memo):
        r = requests.post(f"{API}/re/memos/{memo['id']}/replies", headers=h, json={"body": "TEST staff reply"}, timeout=30)
        assert r.status_code == 201
        reps = r.json()["replies"]
        assert reps[-1]["by_kind"] == "staff" and reps[-1]["body"] == "TEST staff reply"


# Portal memos
class TestPortal:
    def test_list(self, memo):
        r = requests.get(f"{API}/re/portal/memos", params={"token": TOK}, timeout=30)
        assert r.status_code == 200
        ms = r.json()["memos"]
        assert any(m["id"] == memo["id"] for m in ms)
        for m in ms:
            assert m["resident_id"] == Q and m["status"] == "open" and "sms" not in m
            assert "email" not in (m.get("author") or {})

    def test_reply(self, h, memo):
        r = requests.post(f"{API}/re/portal/memos/{memo['id']}/replies", params={"token": TOK}, json={"body": "TEST resident reply"}, timeout=30)
        assert r.status_code == 201 and r.json()["reply"]["by_kind"] == "resident"
        g = requests.get(f"{API}/re/memos", headers=h, params={"resident_id": Q}, timeout=30).json()["memos"]
        m = next(x for x in g if x["id"] == memo["id"])
        assert m["replies"][-1]["by_kind"] == "resident" and m["last_reply_by_kind"] == "resident"

    def test_other_resident_memo_404(self, h, other):
        r = requests.post(f"{API}/re/memos", headers=h, json={"resident_id": other, "subject": "TEST other", "body": "b", "send_text": False}, timeout=30)
        assert r.status_code == 201
        oid = r.json()["id"]
        CREATED.append(oid)
        assert requests.post(f"{API}/re/portal/memos/{oid}/replies", params={"token": TOK}, json={"body": "x"}, timeout=30).status_code == 404
        ids = [m["id"] for m in requests.get(f"{API}/re/portal/memos", params={"token": TOK}, timeout=30).json()["memos"]]
        assert oid not in ids

    def test_bad_token(self, memo):
        assert requests.get(f"{API}/re/portal/memos", params={"token": "rp_bad"}, timeout=30).status_code in (401, 403)
        assert requests.post(f"{API}/re/portal/memos/{memo['id']}/replies", params={"token": "rp_bad"}, json={"body": "x"}, timeout=30).status_code in (401, 403)


# Archive
class TestArchive:
    def test_archive_flow(self, h, memo):
        mid = memo["id"]
        assert requests.patch(f"{API}/re/memos/{mid}/archive", headers=h, json={}, timeout=30).status_code == 422
        assert requests.patch(f"{API}/re/memos/{mid}/archive", headers=h, json={"reason": "  "}, timeout=30).status_code == 422
        r = requests.patch(f"{API}/re/memos/{mid}/archive", headers=h, json={"reason": "test cleanup"}, timeout=30)
        assert r.status_code == 200 and r.json()["status"] == "archived" and r.json()["archive_reason"] == "test cleanup"
        assert requests.patch(f"{API}/re/memos/{mid}/archive", headers=h, json={"reason": "again"}, timeout=30).status_code == 409
        assert requests.post(f"{API}/re/memos/{mid}/replies", headers=h, json={"body": "x"}, timeout=30).status_code == 409
        assert requests.post(f"{API}/re/portal/memos/{mid}/replies", params={"token": TOK}, json={"body": "x"}, timeout=30).status_code == 409
        open_ids = [m["id"] for m in requests.get(f"{API}/re/memos", headers=h, params={"resident_id": Q}, timeout=30).json()["memos"]]
        assert mid not in open_ids
        all_ids = [m["id"] for m in requests.get(f"{API}/re/memos", headers=h, params={"resident_id": Q, "include_archived": "true"}, timeout=30).json()["memos"]]
        assert mid in all_ids
        portal_ids = [m["id"] for m in requests.get(f"{API}/re/portal/memos", params={"token": TOK}, timeout=30).json()["memos"]]
        assert mid not in portal_ids


# public_resident hides encrypted phone
def test_resident_no_phone_enc(h):
    r = requests.get(f"{API}/re/residents/{Q}", headers=h, timeout=30)
    assert r.status_code == 200
    txt = r.text
    assert "mobile_phone_enc" not in txt
    d = r.json()
    res = d.get("resident", d)
    assert "mobile_phone_last4" in res, list(res.keys())[:40]


# Paycheck review queue
def test_flagged_paychecks(h):
    r = requests.get(f"{API}/fin/paychecks", headers=h, params={"status": "flagged"}, timeout=30)
    assert r.status_code == 200
    pcs = r.json()["paychecks"]
    dupes = [p for p in pcs if (p.get("notes") or "").startswith("Likely duplicate")]
    print("flagged", len(pcs), "dupes", len(dupes), "residents", len({p["resident_id"] for p in dupes}))
    assert all(p["status"] == "flagged" for p in pcs)
    assert len(pcs) == 14
    assert len(dupes) == 13
    assert len({p["resident_id"] for p in dupes}) == 8
