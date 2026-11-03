# Resident Leader card permissions (View vs Edit like staff) + partner/staff regression (iteration 301)
import os
import uuid
from datetime import datetime, timezone, timedelta

import jwt
import pytest
import requests
from dotenv import load_dotenv
from pymongo import MongoClient

load_dotenv("/app/backend/.env")
BASE_URL = os.environ.get("REACT_APP_BACKEND_URL").rstrip("/")
API = f"{BASE_URL}/api"
LEADER = "7e57ead0-0000-4000-8000-00000000a001"
RL_USER = f"rl-{LEADER}"
SAFE_RES = "5ce83c84-1d8b-4ac1-9df5-59031d1645f6"  # TEST_VendorWorker, no phone -> no SMS
db = MongoClient(os.environ["MONGO_URL"])[os.environ["DB_NAME"]]


def sign_in(identifier, pin):
    r = requests.post(f"{API}/auth/sign-in", json={"identifier": identifier, "pin": pin}, timeout=30)
    assert r.status_code == 200, r.text
    return r.json()


def rl_headers():
    d = sign_in("(843) 555-0188", "135790")
    assert d.get("desk_token"), d.keys()
    return {"Authorization": f"Bearer {d['desk_token']}"}


def set_rl(access):
    db.users.update_one({"id": RL_USER}, {"$set": {"card_access": access, "visible_cards": sorted(access)}})


def any_real_resident(h):
    rows = requests.get(f"{API}/re/residents", headers=h, params={"limit": 200}, timeout=30).json()
    if isinstance(rows, dict):
        rows = rows.get("items") or rows.get("residents") or []
    return next(x for x in rows if not str(x.get("first_name", "")).upper().startswith("TEST") and x["id"] != LEADER)


@pytest.fixture(scope="module", autouse=True)
def restore_rl():
    set_rl({"cap_00": "view", "cap_re_memos": "view"})
    yield
    set_rl({"cap_00": "view", "cap_re_memos": "view"})


# RL with View on cap_00 + cap_re_memos
class TestRLView:
    def test_me(self):
        me = requests.get(f"{API}/auth/me", headers=rl_headers()).json()
        assert me["role_title"] == "Resident Leader"
        assert me["card_access"] == {"cap_00": "view", "cap_re_memos": "view"}
        assert "case_manager" in me["staff_permissions"]

    def test_resident_detail_and_tabs_data(self):
        h = rl_headers()
        res = any_real_resident(h)
        rid = res["id"]
        r = requests.get(f"{API}/re/residents/{rid}", headers=h)
        assert r.status_code == 200, r.text
        assert r.json()["id"] == rid
        for path, params in [("/re/memos", {"resident_id": rid}), ("/re/memos/compose-info", {"resident_id": rid}),
                             ("/re/documents", {"resident_id": rid}), (f"/re/residents/{rid}/cards", None)]:
            x = requests.get(f"{API}{path}", headers=h, params=params)
            print(path, x.status_code, x.text[:120])
            assert x.status_code == 200, (path, x.text)

    def test_memo_post_read_only(self):
        r = requests.post(f"{API}/re/memos", headers=rl_headers(),
                          json={"resident_id": SAFE_RES, "subject": "TEST_x", "body": "TEST_x", "send_text": False})
        assert r.status_code == 403
        assert r.json()["detail"] == "Read only on this card"

    def test_own_file_404(self):
        r = requests.get(f"{API}/re/residents/{LEADER}", headers=rl_headers())
        assert r.status_code == 404

    def test_console_blocked(self):
        r = requests.get(f"{API}/console/residents", headers=rl_headers())
        assert r.status_code == 403

    def test_fin_blocked(self):
        h = rl_headers()
        for p in ("/fin/cash/resident-savings", "/fin/transactions"):
            r = requests.get(f"{API}{p}", headers=h)
            print(p, r.status_code, r.text[:100])
            assert r.status_code == 403


# RL with Edit: writes allowed, only against a TEST_ resident with no phone
class TestRLEdit:
    def test_edit_memo_write(self):
        set_rl({"cap_00": "edit", "cap_re_memos": "edit"})
        try:
            h = rl_headers()
            me = requests.get(f"{API}/auth/me", headers=h).json()
            assert me["card_access"]["cap_re_memos"] == "edit"
            r = requests.post(f"{API}/re/memos", headers=h,
                              json={"resident_id": SAFE_RES, "subject": "TEST_RL memo", "body": "TEST_RL body", "send_text": False})
            print(r.status_code, r.text[:200])
            assert r.status_code == 201, r.text
            mid = r.json()["id"]
            assert r.json()["sms"]["status"] == "not_requested"
            lst = requests.get(f"{API}/re/memos", headers=h, params={"resident_id": SAFE_RES}).json()["memos"]
            assert any(m["id"] == mid for m in lst)
            db.re_memos.delete_one({"id": mid})
            # own file still blocked with edit
            assert requests.get(f"{API}/re/residents/{LEADER}", headers=h).status_code == 404
            assert requests.post(f"{API}/re/memos", headers=h, json={"resident_id": LEADER, "subject": "TEST_", "body": "x", "send_text": False}).status_code == 404
        finally:
            set_rl({"cap_00": "view", "cap_re_memos": "view"})


# Regression: partner desk limits and plain staff
class TestRegression:
    def test_plain_staff(self):
        h = {"Authorization": f"Bearer {sign_in('test.staffdocs@theexchangealliance.org', '975310')['token']}"}
        res = any_real_resident(h)
        assert requests.get(f"{API}/re/residents/{res['id']}", headers=h).status_code == 200
        assert requests.get(f"{API}/re/documents", headers=h, params={"resident_id": res["id"]}).status_code == 200

    def test_partner_limits(self):
        pid = str(uuid.uuid4())
        uid = f"par-{pid}"
        now = datetime.now(timezone.utc).isoformat()
        db.par_partners.insert_one({"id": pid, "first_name": "TEST_RLReg", "last_name": "Partner", "email": f"test_rlreg_{pid[:8]}@test.local",
                                    "type": "volunteer_mentor", "status": "active", "created_at": now})
        db.par_assignments.insert_one({"id": f"TEST_{pid}", "partner_id": pid, "resident_id": SAFE_RES, "status": "active", "created_at": now})
        db.users.insert_one({"id": uid, "email": f"{pid}@partner.desk", "name": "TEST_RLReg Partner", "role": "partner_user", "partner_id": pid,
                             "status": "active", "staff_permissions": [], "created_at": now})
        try:
            tok = jwt.encode({"sub": uid, "email": f"{pid}@partner.desk", "type": "access", "iat": int(datetime.now(timezone.utc).timestamp()),
                              "exp": datetime.now(timezone.utc) + timedelta(hours=1)}, os.environ["JWT_SECRET"], algorithm="HS256")
            h = {"Authorization": f"Bearer {tok}"}
            me = requests.get(f"{API}/auth/me", headers=h).json()
            print("partner me:", me.get("role_title"), me.get("partner_permissions"), me.get("staff_permissions"))
            assert me["role_title"] != "Resident Leader"
            assert "view_resident_finance" not in (me.get("partner_permissions") or [])
            assert requests.get(f"{API}/re/residents/{SAFE_RES}", headers=h).status_code == 200
            other = any_real_resident(rl_headers())
            assert requests.get(f"{API}/re/residents/{other['id']}", headers=h).status_code == 404
            assert requests.get(f"{API}/re/intake", headers=h).status_code in (403, 404)
        finally:
            db.users.delete_one({"id": uid})
            db.par_assignments.delete_one({"id": f"TEST_{pid}"})
            db.par_partners.delete_one({"id": pid})


# Iteration 302 retest: service-value (Impact tab) and RL read-only /api/fin parity with staff
class TestRLFinAndImpact:
    def test_service_value_rl(self):
        h = rl_headers()
        rid = any_real_resident(h)["id"]
        r = requests.get(f"{API}/re/residents/{rid}/service-value", headers=h)
        assert r.status_code == 200, r.text
        assert "rates" in r.json() and "pillars" in r.json()
        # own file still blocked
        assert requests.get(f"{API}/re/residents/{LEADER}/service-value", headers=h).status_code in (403, 404)

    def test_fin_reads_rl(self):
        h = rl_headers()
        rid = any_real_resident(h)["id"]
        for p, params in [(f"/fin/residents/{rid}/balances", None), (f"/fin/residents/{rid}/ledger", None),
                          (f"/fin/residents/{rid}/legacy", None), (f"/fin/residents/{rid}/reconcile", None),
                          ("/fin/paychecks", {"resident_id": rid}), ("/fin/savings/requests", {"resident_id": rid})]:
            r = requests.get(f"{API}{p}", headers=h, params=params)
            print(p, r.status_code, r.text[:120])
            assert r.status_code == 200, (p, r.text)

    def test_fin_balances_match_staff(self):
        h = rl_headers()
        rid = any_real_resident(h)["id"]
        sh = {"Authorization": f"Bearer {sign_in('test.staffdocs@theexchangealliance.org', '975310')['token']}"}
        a = requests.get(f"{API}/fin/residents/{rid}/balances", headers=h)
        b = requests.get(f"{API}/fin/residents/{rid}/balances", headers=sh)
        assert a.status_code == b.status_code == 200
        assert a.json() == b.json()

    def test_expected_paychecks_same_as_staff(self):
        h = rl_headers()
        sh = {"Authorization": f"Bearer {sign_in('test.staffdocs@theexchangealliance.org', '975310')['token']}"}
        a = requests.get(f"{API}/fin/expected-paychecks", headers=h)
        b = requests.get(f"{API}/fin/expected-paychecks", headers=sh)
        print("expected", a.status_code, a.text[:100], b.status_code, b.text[:100])
        assert a.status_code == b.status_code

    def test_fin_own_file_blocked(self):
        r = requests.get(f"{API}/fin/residents/{LEADER}/balances", headers=rl_headers())
        print("own fin", r.status_code, r.text[:100])
        assert r.status_code in (403, 404)

    def test_fin_writes_blocked(self):
        h = rl_headers()
        rid = any_real_resident(h)["id"]
        for m, p in [("post", "/fin/paychecks"), ("post", "/fin/savings/requests"), ("post", "/fin/transactions")]:
            r = getattr(requests, m)(f"{API}{p}", headers=h, json={"resident_id": SAFE_RES, "amount": 1})
            print(m, p, r.status_code, r.text[:100])
            assert r.status_code == 403, (p, r.status_code)
        assert requests.get(f"{API}/fin/transactions", headers=h).status_code == 403

    def test_memo_reply_and_archive_view_blocked(self):
        h = rl_headers()
        r1 = requests.post(f"{API}/re/memos/nonexistent-id/replies", headers=h, json={"body": "TEST_x", "send_text": False})
        r2 = requests.patch(f"{API}/re/memos/nonexistent-id/archive", headers=h, json={"reason": "TEST_x"})
        print(r1.status_code, r1.text[:80], r2.status_code, r2.text[:80])
        assert r1.status_code == 403 and r2.status_code == 403
