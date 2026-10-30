# Partner Memos — bulk compose (POST /api/par/memos/bulk): one individual memo per picked partner/staff, cloned attachments, validation
# SAFETY: recipients are TEMP users/partners with NO phone; send_text=false always; TEST_ subjects cleaned up afterwards.
import os
import bcrypt
import pytest
import requests
from pymongo import MongoClient
from dotenv import dotenv_values

BASE_URL = os.environ.get("REACT_APP_BACKEND_URL").rstrip("/")
API = f"{BASE_URL}/api"
QA_SA_ID = "293dc85d-6327-46de-923c-db55950ff745"
STAFF = [("test-bulk-staff-0001", "test.bulk.staff1@example.org", "TEST_Bulk Staff One"),
         ("test-bulk-staff-0002", "test.bulk.staff2@example.org", "TEST_Bulk Staff Two")]
PIN = "135792"
P_ACTIVE, P_INACTIVE = "test-bulk-partner-0001", "test-bulk-partner-0002"
P_EMAIL, P_PIN = "test.bulk.partner@example.org", "123456"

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


def _cleanup():
    db.users.delete_many({"id": {"$in": [s[0] for s in STAFF]}})
    db.users.delete_many({"partner_id": {"$in": [P_ACTIVE, P_INACTIVE]}})
    db.par_partners.delete_many({"id": {"$in": [P_ACTIVE, P_INACTIVE]}})
    db.par_memos.delete_many({"subject": {"$regex": "^TEST_"}})
    db.par_memo_files.delete_many({"name": {"$regex": "^TEST_"}})


@pytest.fixture(scope="module", autouse=True)
def seed():
    _cleanup()
    h = lambda p: bcrypt.hashpw(p.encode(), bcrypt.gensalt()).decode()
    for i, e, n in STAFF:
        db.users.insert_one({"id": i, "email": e, "name": n, "role": "staff", "status": "active", "pin_hash": h(PIN)})
    for pid, st in ((P_ACTIVE, "active"), (P_INACTIVE, "inactive")):
        db.par_partners.insert_one({"id": pid, "first_name": "TEST_Bulk", "last_name": st.title(), "email": P_EMAIL if st == "active" else f"x.{P_EMAIL}",
                                    "phone": None, "type": "agency_caseworker", "organization": "TEST_Org", "status": st, "pin_hash": h(P_PIN)})
    yield
    _cleanup()


@pytest.fixture(scope="module")
def sa():
    return _login("qa.sa@theexchangealliance.org", "246810")


@pytest.fixture(scope="module")
def pt():
    s = _login(P_EMAIL, P_PIN)
    # temp partner desk account needs Edit on the memos card (cap_par_06) to write
    db.users.update_many({"partner_id": P_ACTIVE}, {"$set": {"card_access": {"cap_par_06": "edit"}, "visible_cards": ["cap_par_06"]}})
    return s


def _bulk(s, **kw):
    body = {"subject": "TEST_bulk", "body": "TEST bulk body", "send_text": False, **kw}
    return s.post(f"{API}/par/memos/bulk", json=body)


# Validation
class TestBulkValidation:
    def test_no_recipients_422(self, sa):
        r = _bulk(sa)
        assert r.status_code == 422
        assert "recipient" in r.json()["detail"].lower()

    def test_inactive_partner_404(self, sa):
        r = _bulk(sa, partner_ids=[P_INACTIVE])
        assert r.status_code == 404

    def test_self_only_ignored_422(self, sa):
        r = _bulk(sa, staff_ids=[QA_SA_ID])
        assert r.status_code == 422

    def test_self_ignored_among_others(self, sa):
        r = _bulk(sa, subject="TEST_self_ignored", staff_ids=[QA_SA_ID, STAFF[0][0]])
        assert r.status_code == 201, r.text
        d = r.json()
        assert d["sent"] == 1
        assert d["memos"][0]["to_staff"]["id"] == STAFF[0][0]

    def test_bad_priority_422(self, sa):
        assert _bulk(sa, staff_ids=[STAFF[0][0]], priority="x").status_code == 422

    def test_unknown_staff_404(self, sa):
        assert _bulk(sa, staff_ids=["nope-user"]).status_code == 404

    def test_partner_user_is_not_staff_target(self, sa):
        pu = db.users.find_one({"role": "partner_user"}, {"id": 1})
        if pu:
            assert _bulk(sa, staff_ids=[pu["id"]]).status_code == 404


# Bulk delivery
class TestBulkDelivery:
    def test_bulk_staff_and_partner(self, sa):
        r = _bulk(sa, subject="TEST_bulk_mix", partner_ids=[P_ACTIVE, P_ACTIVE], staff_ids=[s[0] for s in STAFF])
        assert r.status_code == 201, r.text
        d = r.json()
        assert d["sent"] == 3  # dup partner de-duped
        assert d["texted"] == 0
        ids = {m["id"] for m in d["memos"]}
        assert len(ids) == 3
        kinds = sorted(m["kind"] for m in d["memos"])
        assert kinds == ["internal", "internal", "partner"]
        rows = list(db.par_memos.find({"subject": "TEST_bulk_mix"}, {"_id": 0}))
        assert len(rows) == 3
        assert all(m["sms"]["status"] == "not_requested" for m in rows)
        assert {(m.get("to_staff") or {}).get("id") for m in rows} == {None, STAFF[0][0], STAFF[1][0]}
        lst = sa.get(f"{API}/par/memos").json()["memos"]
        assert len([m for m in lst if m["subject"] == "TEST_bulk_mix"]) == 3

    def test_recipient_sees_own_unread_memo(self, sa):
        s1 = _login(STAFF[1][1], PIN)
        rows = s1.get(f"{API}/par/memos", params={"unread": True}).json()["memos"]
        mine = [m for m in rows if m["subject"] == "TEST_bulk_mix" and (m.get("to_staff") or {}).get("id") == STAFF[1][0]]
        assert len(mine) == 1 and mine[0]["unread"] is True

    def test_partner_recipient_sees_memo(self, pt):
        rows = pt.get(f"{API}/par/memos").json()["memos"]
        assert any(m["subject"] == "TEST_bulk_mix" for m in rows)
        assert all(m["partner_id"] == P_ACTIVE for m in rows)

    def test_bulk_attachments_cloned_and_downloadable(self, sa):
        up = sa.post(f"{API}/par/memos/files", files={"file": ("TEST_bulk.pdf", b"%PDF-1.4 test bulk", "application/pdf")})
        assert up.status_code == 201, up.text
        fid = up.json()["id"]
        r = _bulk(sa, subject="TEST_bulk_att", attachment_ids=[fid], staff_ids=[s[0] for s in STAFF], partner_ids=[P_ACTIVE])
        assert r.status_code == 201, r.text
        memos = r.json()["memos"]
        fids = [m["attachments"][0]["id"] for m in memos]
        assert len(set(fids)) == 3 and fid in fids
        for m in memos:
            f = db.par_memo_files.find_one({"id": m["attachments"][0]["id"]})
            assert f["memo_id"] == m["id"]
            assert "storage_path" not in m["attachments"][0]
        for x in fids:
            dl = sa.get(f"{API}/par/memos/files/{x}")
            assert dl.status_code == 200 and dl.content.startswith(b"%PDF")

    def test_partner_downloads_own_cloned_attachment(self, sa, pt):
        m = db.par_memos.find_one({"subject": "TEST_bulk_att", "partner_id": P_ACTIVE})
        dl = pt.get(f"{API}/par/memos/files/{m['attachments'][0]['id']}")
        assert dl.status_code == 200
        other = db.par_memos.find_one({"subject": "TEST_bulk_att", "kind": "internal"})
        assert pt.get(f"{API}/par/memos/files/{other['attachments'][0]['id']}").status_code == 404

    def test_attachment_reuse_rejected(self, sa):
        m = db.par_memos.find_one({"subject": "TEST_bulk_att", "kind": "internal"})
        r = _bulk(sa, subject="TEST_reuse", attachment_ids=[m["attachments"][0]["id"]], staff_ids=[STAFF[0][0]])
        assert r.status_code == 422


# Partner side
class TestPartnerSide:
    def test_partner_any_staff_single(self, pt):
        # partner -> "any TEA staff" fans out a REAL admin SMS alert (send_admin_sms_alert); opt-in only
        if not os.environ.get("ALLOW_STAFF_ALERT_SMS"):
            pytest.skip("would send a real staff alert SMS")
        r = pt.post(f"{API}/par/memos", json={"subject": "TEST_any_staff", "body": "TEST hi"})
        assert r.status_code == 201, r.text
        assert r.json()["to_staff"] is None and r.json()["partner_id"] == P_ACTIVE

    def test_partner_cannot_list_partners(self, pt):
        assert pt.get(f"{API}/par/memos/partners").status_code == 403

    def test_partner_bulk_partner_ids_ignored(self, pt):
        r = pt.post(f"{API}/par/memos/bulk", json={"subject": "TEST_pb", "body": "b", "partner_ids": ["355712ac-7a92-4444-89e8-312d0ebeae1d"]})
        assert r.status_code == 422

    def test_partner_bulk_to_staff(self, pt):
        r = pt.post(f"{API}/par/memos/bulk", json={"subject": "TEST_pb_staff", "body": "b", "staff_ids": [s[0] for s in STAFF]})
        assert r.status_code == 201, r.text
        d = r.json()
        assert d["sent"] == 2
        assert all(m["partner_id"] == P_ACTIVE and m["kind"] == "partner" for m in d["memos"])
        assert "sms" not in d["memos"][0]
