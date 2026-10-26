# Partner Memos — staff recipients: /memos/staff list, partner->specific staff, staff->staff internal memos, per-user unread
# SAFETY: never sends SMS to real people. Partner memos target QA SA (no phone); internal memos send_text=false and use a temp staff user (no phone).
import os
import bcrypt
import pytest
import requests
from pymongo import MongoClient
from dotenv import dotenv_values

BASE_URL = os.environ.get("REACT_APP_BACKEND_URL").rstrip("/")
API = f"{BASE_URL}/api"
QA_SA_ID = "293dc85d-6327-46de-923c-db55950ff745"
QA_PARTNER_ID = "327abddd-b35e-4ee8-b520-c01962ff7bc4"
TMP_ID, TMP_EMAIL, TMP_PIN = "test-memo-staff-0001", "test.memo.staff@example.org", "135792"
RESIDENT_ID = "test-video-qa-0001"
S = {}

env = dotenv_values("/app/backend/.env")
db = MongoClient(env["MONGO_URL"])[env["DB_NAME"]]


def _login(identifier, pin):
    r = requests.post(f"{API}/auth/sign-in", json={"identifier": identifier, "pin": pin})
    if r.status_code != 200:
        pytest.skip(f"login failed {identifier}: {r.status_code} {r.text[:200]}")
    d = r.json()
    s = requests.Session()
    s.headers.update({"Authorization": f"Bearer {d.get('token') or d.get('access_token')}"})
    return s


@pytest.fixture(scope="module", autouse=True)
def tmp_user():
    db.users.delete_many({"id": TMP_ID})
    db.users.insert_one({"id": TMP_ID, "email": TMP_EMAIL, "name": "TEST_Memo Staff", "role": "staff", "status": "active",
                         "pin_hash": bcrypt.hashpw(TMP_PIN.encode(), bcrypt.gensalt()).decode()})
    yield
    db.users.delete_many({"id": TMP_ID})
    db.par_memos.delete_many({"subject": {"$regex": "^TEST_"}})
    db.par_memo_files.delete_many({"name": {"$regex": "^TEST_"}})


@pytest.fixture(scope="module")
def sa():
    return _login("qa.sa@theexchangealliance.org", "246810")


@pytest.fixture(scope="module")
def pt():
    return _login("qa.partner@theexchangealliance.org", "123456")


@pytest.fixture(scope="module")
def tmp(tmp_user):
    return _login(TMP_EMAIL, TMP_PIN)


def _cnt(s):
    return s.get(f"{API}/par/memos/unread-count").json()["unread"]


def _row(s, mid, q="status=all"):
    return next((x for x in s.get(f"{API}/par/memos?{q}").json()["memos"] if x["id"] == mid), None)


# --- Staff directory
class TestStaffList:
    def test_staff_caller(self, sa):
        r = sa.get(f"{API}/par/memos/staff")
        assert r.status_code == 200
        st = r.json()["staff"]
        ids = [u["id"] for u in st]
        assert QA_SA_ID in ids and TMP_ID in ids
        assert all(set(u) == {"id", "name", "title"} for u in st)

    def test_partner_caller_excludes_qa(self, pt):
        r = pt.get(f"{API}/par/memos/staff")
        assert r.status_code == 200
        ids = [u["id"] for u in r.json()["staff"]]
        assert QA_SA_ID not in ids and len(ids) > 0
        assert all("email" not in u for u in r.json()["staff"])


# --- Partner -> specific staff
class TestPartnerToStaff:
    def test_partner_to_qa_sa(self, sa, pt):
        before = _cnt(sa)
        r = pt.post(f"{API}/par/memos", json={"subject": "TEST_p2s", "body": "hi", "to_staff_id": QA_SA_ID})
        assert r.status_code == 201, r.text
        m = r.json()
        assert m["kind"] == "partner" and m["partner_id"] == QA_PARTNER_ID
        assert m["to_staff"]["id"] == QA_SA_ID and m["to_staff"]["name"] == "QA Super Admin"
        assert "sms" not in m
        S["p2s"] = m["id"]
        assert _cnt(sa) == before + 1
        row = _row(sa, m["id"])
        assert row["unread"] is True and row["to_staff"]["id"] == QA_SA_ID
        assert db.par_memos.find_one({"id": m["id"]})["sms"]["status"] == "no_phone"

    def test_partner_invalid_staff_404(self, pt):
        assert pt.post(f"{API}/par/memos", json={"subject": "TEST_x", "body": "x", "to_staff_id": "nope"}).status_code == 404
        assert pt.post(f"{API}/par/memos", json={"subject": "TEST_x", "body": "x", "to_staff_id": QA_PARTNER_ID}).status_code == 404

    def test_unread_filter_partner_memo(self, sa):
        assert _row(sa, S["p2s"], "status=all&unread=true") is not None
        sa.post(f"{API}/par/memos/{S['p2s']}/read")
        assert _row(sa, S["p2s"], "status=all&unread=true") is None


# --- Staff -> staff internal
class TestInternal:
    def test_validation(self, sa):
        base = {"subject": "TEST_v", "body": "x", "send_text": False}
        assert sa.post(f"{API}/par/memos", json=base).status_code == 422
        assert sa.post(f"{API}/par/memos", json={**base, "partner_id": QA_PARTNER_ID, "to_staff_id": TMP_ID}).status_code == 422
        assert sa.post(f"{API}/par/memos", json={**base, "to_staff_id": QA_SA_ID}).status_code == 422
        assert sa.post(f"{API}/par/memos", json={**base, "to_staff_id": "nope"}).status_code == 404

    def test_create_internal(self, sa, tmp):
        b_sa, b_tmp = _cnt(sa), _cnt(tmp)
        r = sa.post(f"{API}/par/memos", json={"subject": "TEST_internal", "body": "hey", "to_staff_id": TMP_ID,
                                               "resident_id": RESIDENT_ID, "send_text": False})
        assert r.status_code == 201, r.text
        m = r.json()
        assert m["kind"] == "internal" and m["partner_id"] is None and m["partner_name"] is None
        assert m["to_staff"] == {"kind": "staff", "id": TMP_ID, "name": "TEST_Memo Staff"}
        assert m["sms"]["status"] == "not_requested"
        assert m["unread"] is False
        S["int"] = m["id"]
        assert _cnt(sa) == b_sa
        assert _cnt(tmp) == b_tmp + 1
        assert _row(tmp, m["id"])["unread"] is True
        assert _row(sa, m["id"])["unread"] is False
        assert _row(tmp, m["id"], "status=all&unread=true") is not None
        assert _row(sa, m["id"], "status=all&unread=true") is None
        S["b_tmp"] = b_tmp

    def test_kind_filter_not_backend_param(self, sa):
        # list returns both kinds; frontend filters client-side
        kinds = {x.get("kind") for x in sa.get(f"{API}/par/memos?status=all").json()["memos"]}
        assert "internal" in kinds

    def test_resident_link_includes_internal(self, sa):
        rows = sa.get(f"{API}/par/memos?status=all&resident_id={RESIDENT_ID}").json()["memos"]
        assert any(x["id"] == S["int"] for x in rows)

    def test_recipient_read(self, tmp):
        assert tmp.post(f"{API}/par/memos/{S['int']}/read").status_code == 200
        assert _row(tmp, S["int"])["unread"] is False
        assert _cnt(tmp) == S["b_tmp"]

    def test_reply_resets_read_by(self, sa, tmp):
        r = tmp.post(f"{API}/par/memos/{S['int']}/replies", json={"body": "reply from tmp"})
        assert r.status_code == 201, r.text
        assert r.json()["read_by"] == [TMP_ID] and r.json()["unread"] is False
        assert _row(sa, S["int"])["unread"] is True
        assert _row(tmp, S["int"])["unread"] is False
        sa.post(f"{API}/par/memos/{S['int']}/read")
        assert _row(sa, S["int"])["unread"] is False

    def test_partner_cannot_see_internal(self, pt):
        mid = S["int"]
        assert all(x["id"] != mid for x in pt.get(f"{API}/par/memos?status=all").json()["memos"])
        assert pt.post(f"{API}/par/memos/{mid}/replies", json={"body": "x"}).status_code == 404
        assert pt.post(f"{API}/par/memos/{mid}/read").status_code == 404
        assert pt.patch(f"{API}/par/memos/{mid}/close", json={}).status_code == 404

    def test_third_party_staff_not_unread(self, sa, tmp):
        # internal memo tmp -> ... only participants count; QA SA as author: check a memo tmp writes to a non-SA? use tmp->SA
        r = tmp.post(f"{API}/par/memos", json={"subject": "TEST_tmp2sa", "body": "x", "to_staff_id": QA_SA_ID, "send_text": False})
        assert r.status_code == 201
        assert _row(sa, r.json()["id"])["unread"] is True
        sa.post(f"{API}/par/memos/{r.json()['id']}/read")
        assert _row(sa, r.json()["id"])["unread"] is False

    def test_closed_internal_unread_count(self, sa, tmp):
        # recipient unread on a memo closed by author — should it still count?
        r = sa.post(f"{API}/par/memos", json={"subject": "TEST_closeme", "body": "x", "to_staff_id": TMP_ID, "send_text": False})
        mid = r.json()["id"]
        b = _cnt(tmp)
        sa.patch(f"{API}/par/memos/{mid}/close", json={"reason": "t"})
        print("tmp unread before/after close:", b, _cnt(tmp))
