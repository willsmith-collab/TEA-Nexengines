# Partner Memos (/api/par/memos) — staff <-> partner memo threads, files, unread, close/reopen, scoping
import os
import pytest
import requests

BASE_URL = os.environ.get("REACT_APP_BACKEND_URL").rstrip("/")
API = f"{BASE_URL}/api"
QA_PARTNER_ID = "327abddd-b35e-4ee8-b520-c01962ff7bc4"
RESIDENT_ID = "test-video-qa-0001"
STATE = {"memos": [], "assignment": None}


def _login(identifier, pin):
    r = requests.post(f"{API}/auth/sign-in", json={"identifier": identifier, "pin": pin})
    if r.status_code != 200:
        pytest.skip(f"login failed {identifier}: {r.status_code} {r.text[:200]}")
    d = r.json()
    tok = d.get("token") or d.get("access_token")
    s = requests.Session()
    s.headers.update({"Authorization": f"Bearer {tok}"})
    return s


@pytest.fixture(scope="module")
def sa():
    return _login("qa.sa@theexchangealliance.org", "246810")


@pytest.fixture(scope="module")
def pt():
    return _login("qa.partner@theexchangealliance.org", "123456")


@pytest.fixture(scope="module", autouse=True)
def cleanup():
    yield
    from pymongo import MongoClient
    from dotenv import dotenv_values
    env = dotenv_values("/app/backend/.env")
    db = MongoClient(env["MONGO_URL"])[env["DB_NAME"]]
    db.par_memos.delete_many({"subject": {"$regex": "^TEST_"}})
    db.par_memo_files.delete_many({"name": {"$regex": "^TEST_"}})


def _upload(s, name="TEST_note.txt", content=b"hello memo"):
    return s.post(f"{API}/par/memos/files", files={"file": (name, content, "text/plain")})


# --- Access / role scoping
class TestAccess:
    def test_partners_staff_only(self, sa, pt):
        r = sa.get(f"{API}/par/memos/partners")
        assert r.status_code == 200
        ids = [p["id"] for p in r.json()["partners"]]
        assert QA_PARTNER_ID in ids
        assert all("phone" not in p for p in r.json()["partners"])
        assert pt.get(f"{API}/par/memos/partners").status_code == 403

    def test_list_sides(self, sa, pt):
        a = sa.get(f"{API}/par/memos?status=all")
        b = pt.get(f"{API}/par/memos?status=all")
        assert a.status_code == 200 and a.json()["side"] == "staff"
        assert b.status_code == 200 and b.json()["side"] == "partner"
        assert all(m["partner_id"] == QA_PARTNER_ID for m in b.json()["memos"])

    def test_bad_status_422(self, sa):
        assert sa.get(f"{API}/par/memos?status=bogus").status_code == 422


# --- Staff memo creation + files + unread
class TestStaffFlow:
    def test_staff_create_with_file_and_resident(self, sa, pt):
        up = _upload(sa)
        assert up.status_code == 201, up.text
        fid = up.json()["id"]
        assert "storage_path" not in up.json()
        before = pt.get(f"{API}/par/memos/unread-count").json()
        r = sa.post(f"{API}/par/memos", json={"partner_id": QA_PARTNER_ID, "subject": "TEST_staff memo", "body": "Hi partner",
                                               "priority": "urgent", "resident_id": RESIDENT_ID, "attachment_ids": [fid], "send_text": True})
        assert r.status_code == 201, r.text
        m = r.json()
        STATE["memos"].append(m["id"]); STATE["staff_memo"] = m["id"]; STATE["staff_file"] = fid
        assert m["partner_unread"] is True and m["staff_unread"] is False
        assert "sms" in m and "status" in m["sms"]
        print("SMS status:", m["sms"])
        assert m["resident"]["id"] == RESIDENT_ID
        assert m["attachments"][0]["id"] == fid
        after = pt.get(f"{API}/par/memos/unread-count").json()
        assert after["unread"] == before["unread"] + 1
        assert after["urgent"] == before["urgent"] + 1

    def test_file_reuse_rejected(self, sa):
        r = sa.post(f"{API}/par/memos", json={"partner_id": QA_PARTNER_ID, "subject": "TEST_reuse", "body": "x",
                                               "attachment_ids": [STATE["staff_file"]], "send_text": False})
        assert r.status_code == 422

    def test_others_file_rejected(self, sa, pt):
        up = _upload(sa, "TEST_sa_only.txt")
        r = pt.post(f"{API}/par/memos", json={"subject": "TEST_steal", "body": "x", "attachment_ids": [up.json()["id"]]})
        assert r.status_code == 422

    def test_bad_priority(self, sa):
        r = sa.post(f"{API}/par/memos", json={"partner_id": QA_PARTNER_ID, "subject": "TEST_p", "body": "x", "priority": "high", "send_text": False})
        assert r.status_code == 422

    def test_bad_partner(self, sa):
        r = sa.post(f"{API}/par/memos", json={"partner_id": "nope", "subject": "TEST_p", "body": "x"})
        assert r.status_code == 404

    def test_download(self, sa, pt):
        a = sa.get(f"{API}/par/memos/files/{STATE['staff_file']}")
        assert a.status_code == 200 and a.content == b"hello memo"
        b = pt.get(f"{API}/par/memos/files/{STATE['staff_file']}")
        assert b.status_code == 200 and b.content == b"hello memo"

    def test_partner_sees_no_sms_and_filters(self, pt):
        r = pt.get(f"{API}/par/memos?unread=true").json()
        m = next(x for x in r["memos"] if x["id"] == STATE["staff_memo"])
        assert "sms" not in m
        r2 = pt.get(f"{API}/par/memos?resident_id={RESIDENT_ID}").json()
        assert any(x["id"] == STATE["staff_memo"] for x in r2["memos"])

    def test_partner_reply_flips_unread(self, sa, pt):
        before = sa.get(f"{API}/par/memos/unread-count").json()
        r = pt.post(f"{API}/par/memos/{STATE['staff_memo']}/replies", json={"body": "Partner reply"})
        assert r.status_code == 201, r.text
        m = r.json()
        assert m["staff_unread"] is True and m["partner_unread"] is False
        assert "sms" not in m
        assert m["replies"][-1]["by_kind"] == "partner"
        after = sa.get(f"{API}/par/memos/unread-count").json()
        assert after["unread"] == before["unread"] + 1

    def test_mark_read(self, sa):
        assert sa.post(f"{API}/par/memos/{STATE['staff_memo']}/read").status_code == 200
        r = sa.get(f"{API}/par/memos?status=all").json()
        m = next(x for x in r["memos"] if x["id"] == STATE["staff_memo"])
        assert m["staff_unread"] is False

    def test_close_reopen(self, sa, pt):
        r = pt.patch(f"{API}/par/memos/{STATE['staff_memo']}/close", json={"reason": "done"})
        assert r.status_code == 200 and r.json()["status"] == "closed"
        assert r.json()["closed_by"]["kind"] == "partner"
        assert pt.patch(f"{API}/par/memos/{STATE['staff_memo']}/close", json={}).status_code == 409
        assert sa.post(f"{API}/par/memos/{STATE['staff_memo']}/replies", json={"body": "x"}).status_code == 409
        closed = sa.get(f"{API}/par/memos?status=closed").json()["memos"]
        assert any(x["id"] == STATE["staff_memo"] for x in closed)
        assert pt.patch(f"{API}/par/memos/{STATE['staff_memo']}/reopen").status_code == 403
        r = sa.patch(f"{API}/par/memos/{STATE['staff_memo']}/reopen")
        assert r.status_code == 200 and r.json()["status"] == "open" and "closed_by" not in r.json()


# --- Cross-partner isolation
class TestIsolation:
    def test_other_partner_memo_hidden(self, sa, pt):
        partners = [p for p in sa.get(f"{API}/par/memos/partners").json()["partners"] if p["id"] != QA_PARTNER_ID]
        if not partners:
            pytest.skip("No second active partner")
        up = _upload(sa, "TEST_other.txt", b"secret")
        r = sa.post(f"{API}/par/memos", json={"partner_id": partners[0]["id"], "subject": "TEST_other partner", "body": "x",
                                               "attachment_ids": [up.json()["id"]], "send_text": False})
        assert r.status_code == 201
        mid = r.json()["id"]
        assert r.json()["sms"]["status"] == "not_requested"
        lst = pt.get(f"{API}/par/memos?status=all").json()["memos"]
        assert all(x["id"] != mid for x in lst)
        assert pt.post(f"{API}/par/memos/{mid}/replies", json={"body": "x"}).status_code == 404
        assert pt.post(f"{API}/par/memos/{mid}/read").status_code == 404
        assert pt.patch(f"{API}/par/memos/{mid}/close", json={}).status_code == 404
        assert pt.get(f"{API}/par/memos/files/{up.json()['id']}").status_code == 404


# --- Partner-originated memo + resident scope
class TestPartnerCompose:
    def test_partner_resident_out_of_scope(self, pt):
        r = pt.post(f"{API}/par/memos", json={"subject": "TEST_scope", "body": "x", "resident_id": RESIDENT_ID})
        assert r.status_code in (403, 404)
        res = pt.get(f"{API}/par/memos/residents")
        assert res.status_code == 200
        assert all(x["id"] != RESIDENT_ID for x in res.json()["residents"])

    def test_partner_with_assignment(self, sa, pt):
        a = sa.post(f"{API}/par/assignments", json={"partner_id": QA_PARTNER_ID, "resident_id": RESIDENT_ID, "notes": "TEST_memo"})
        assert a.status_code == 201, a.text
        aid = a.json()["id"]
        try:
            res = pt.get(f"{API}/par/memos/residents").json()["residents"]
            assert any(x["id"] == RESIDENT_ID for x in res)
            up = _upload(pt, "TEST_partner.txt", b"pfile")
            assert up.status_code == 201
            before = sa.get(f"{API}/par/memos/unread-count").json()
            r = pt.post(f"{API}/par/memos", json={"partner_id": "ignored-other", "subject": "TEST_partner memo", "body": "From partner",
                                                   "to_staff_id": "293dc85d-6327-46de-923c-db55950ff745",  # QA SA (no phone) — avoid texting real admins
                                                   "resident_id": RESIDENT_ID, "attachment_ids": [up.json()["id"]]})
            assert r.status_code == 201, r.text
            m = r.json()
            assert m["partner_id"] == QA_PARTNER_ID
            assert "sms" not in m
            assert m["staff_unread"] is True and m["partner_unread"] is False
            assert m["author"]["kind"] == "partner"
            after = sa.get(f"{API}/par/memos/unread-count").json()
            assert after["unread"] == before["unread"] + 1
            # staff reply flips
            rp = sa.post(f"{API}/par/memos/{m['id']}/replies", json={"body": "staff reply"})
            assert rp.status_code == 201 and rp.json()["partner_unread"] is True and rp.json()["staff_unread"] is False
            # staff can close
            c = sa.patch(f"{API}/par/memos/{m['id']}/close", json={"reason": "TEST"})
            assert c.status_code == 200 and c.json()["closed_by"]["kind"] == "staff"
            assert sa.get(f"{API}/par/memos/files/{up.json()['id']}").status_code == 200
        finally:
            e = sa.patch(f"{API}/par/assignments/{aid}/end", json={})
            print("end assignment:", e.status_code, e.text[:200])
            assert e.status_code == 200
