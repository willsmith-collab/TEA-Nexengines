# Finance Report 'Fix this week' (iter 212): SA move/waive/reopen week fixes, memo ledger pairs, ledger LOC per week + totals
import os
import uuid
from datetime import datetime, timezone

import bcrypt
import pytest
import requests
from dotenv import load_dotenv
from pymongo import MongoClient

load_dotenv("/app/frontend/.env")
load_dotenv("/app/backend/.env")
BASE_URL = os.environ.get("REACT_APP_BACKEND_URL").rstrip("/")
db = MongoClient(os.environ["MONGO_URL"])[os.environ["DB_NAME"]]
QB = "83712329-d7ad-4e64-be95-c88ffc8380ee"  # Quashawn Burgess (move 05-29 -> 05-22 already applied; read-only here)
TV = "test-video-qa-0001"
TW = "2026-10-30"
STAFF_EMAIL = "test_weekfix_staff@theexchangealliance.org"
STAFF_PIN = "135792"


def _sign(identifier, pin):
    s = requests.Session()
    r = s.post(f"{BASE_URL}/api/auth/sign-in", json={"identifier": identifier, "pin": pin})
    assert r.status_code == 200, r.text
    tok = r.json().get("token") or r.json().get("access_token")
    if tok:
        s.headers["Authorization"] = f"Bearer {tok}"
    return s


@pytest.fixture(scope="module")
def sa():
    return _sign("qa.sa@theexchangealliance.org", "246810")


@pytest.fixture(scope="module")
def staff():
    db.users.delete_many({"email": STAFF_EMAIL})
    db.users.insert_one({"id": str(uuid.uuid4()), "email": STAFF_EMAIL, "name": "TEST WeekFix Staff", "role": "staff", "staff_permissions": ["defer_dues"],
                         "pin_hash": bcrypt.hashpw(STAFF_PIN.encode(), bcrypt.gensalt()).decode(), "created_at": datetime.now(timezone.utc).isoformat(),
                         "must_change_password": False})
    yield _sign(STAFF_EMAIL, STAFF_PIN)
    db.users.delete_many({"email": STAFF_EMAIL})


@pytest.fixture(scope="module")
def qb(sa):
    r = sa.get(f"{BASE_URL}/api/fin/flow/dues/{QB}")
    assert r.status_code == 200, r.text
    return r.json()


def wk(board, w):
    return next(x for x in board["weeks_detail"] if x["week_ending"] == w)


# --- Quashawn: the applied move ---
class TestQuashawnMove:
    def test_target_week_0522(self, qb):
        w = wk(qb, "2026-05-22")
        assert (w["rent_paid"], w["cm_paid"], w["rent_deferred"], w["rent_balance"], w["cm_balance"]) == (175, 125, False, 0, 0), w
        assert len(w["fixes"]) == 1 and w["fixes"][0]["before"] and w["fixes"][0]["after"]
        assert any(r["kind"] == "moved_in" for r in w["refs"])

    def test_source_week_0529(self, qb):
        w = wk(qb, "2026-05-29")
        assert (w["rent_paid"], w["cm_paid"], w["rent_balance"], w["cm_balance"]) == (175, 125, 0, 0), w
        assert len(w["fixes"]) == 1 and w["fixes"][0]["before"] and w["fixes"][0]["after"]
        assert any(r["kind"] == "moved_out" for r in w["refs"])

    def test_week_0605_balance(self, qb):
        w = wk(qb, "2026-06-05")
        assert (w["rent_balance"], w["cm_balance"]) == (175, 125), w

    def test_loc_totals(self, sa, qb):
        bal = sa.get(f"{BASE_URL}/api/fin/residents/{QB}/balances").json()["balances"]
        newest = qb["weeks_detail"][0]["loc_balance"]
        assert qb["line_of_credit"] == qb["ledger_line_of_credit"] == newest == round(-bal["loan"], 2) == 60.0, (qb["line_of_credit"], newest, bal["loan"])

    def test_every_week_has_loc_fields(self, qb):
        for w in qb["weeks_detail"]:
            assert {"loc_owed", "loc_paid", "loc_balance", "fixes", "refs", "rent_waived", "cm_waived"} <= set(w)

    def test_fixes_list_and_reconcile(self, sa):
        f = sa.get(f"{BASE_URL}/api/fin/flow/dues/{QB}/fixes").json()["fixes"]
        assert any(x["action"] == "move" and x["source_week"] == "2026-05-29" and x["target_week"] == "2026-05-22" for x in f)
        rc = sa.get(f"{BASE_URL}/api/fin/residents/{QB}/reconcile")
        assert rc.status_code == 200, rc.text
        assert len(rc.json()["week_fixes"]) >= 1

    def test_ledger_memo_rows(self, sa):
        r = sa.get(f"{BASE_URL}/api/fin/transactions", params={"resident_id": QB, "type": "dues_week_move", "page_size": 100})
        assert r.status_code == 200, r.text
        items = r.json().get("items") or r.json().get("transactions") or r.json().get("rows")
        assert len(items) == 4, items
        assert sorted(x["bucket"] for x in items) == ["escrow", "escrow", "program_fee", "program_fee"]
        assert all(x["excluded_from_balance"] for x in items)
        for b in ("escrow", "program_fee"):
            d = sum(x["amount"] * (1 if x["direction"] == "debit" else -1) for x in items if x["bucket"] == b)
            assert abs(d) < 0.01


# --- validation (no data change) ---
class TestValidation:
    def _post(self, s, body, rid=QB):
        n = db.fin_dues_week_fixes.count_documents({"resident_id": rid})
        r = s.post(f"{BASE_URL}/api/fin/flow/dues/{rid}/fix", json=body)
        assert db.fin_dues_week_fixes.count_documents({"resident_id": rid}) == n
        return r

    def test_short_note(self, sa):
        assert self._post(sa, {"action": "move", "source_week": "2026-05-29", "target_week": "2026-05-22", "rent": 1, "note": "abcd"}).status_code == 422

    def test_too_much(self, sa):
        r = self._post(sa, {"action": "move", "source_week": "2026-06-05", "target_week": "2026-05-22", "rent": 1000, "note": "Testing validation"})
        assert r.status_code == 422 and "$0.00" in r.json()["detail"], r.text

    def test_same_week(self, sa):
        assert self._post(sa, {"action": "move", "source_week": "2026-05-22", "target_week": "2026-05-22", "rent": 1, "note": "Testing validation"}).status_code == 422

    def test_non_friday(self, sa):
        assert self._post(sa, {"action": "move", "source_week": "2026-05-28", "target_week": "2026-05-22", "rent": 1, "note": "Testing validation"}).status_code == 422
        assert self._post(sa, {"action": "waive", "week": "2026-05-28", "kinds": ["rent"], "note": "Testing validation"}).status_code == 422

    def test_zero_amount_and_no_kinds(self, sa):
        assert self._post(sa, {"action": "move", "source_week": "2026-05-29", "target_week": "2026-05-22", "note": "Testing validation"}).status_code == 422
        assert self._post(sa, {"action": "waive", "week": "2026-05-22", "kinds": [], "note": "Testing validation"}).status_code == 422

    def test_partner_forbidden(self):
        p = _sign("qa.partner@theexchangealliance.org", "123456")
        assert self._post(p, {"action": "move", "source_week": "2026-05-29", "target_week": "2026-05-22", "rent": 1, "note": "Testing validation"}).status_code == 403

    def test_non_sa_staff_forbidden(self, staff):
        assert staff.get(f"{BASE_URL}/api/fin/flow/dues/{QB}").status_code == 200  # defer_dues staff can view
        assert self._post(staff, {"action": "waive", "week": "2026-05-22", "kinds": ["rent"], "note": "Testing validation"}).status_code == 403
        assert staff.get(f"{BASE_URL}/api/fin/flow/dues/{QB}/fixes").status_code == 403


# --- waive / reopen on test resident, restore deferral after ---
class TestWaiveReopen:
    @pytest.fixture(scope="class", autouse=True)
    def restore(self, sa):
        yield
        for k in ("rent", "cm"):
            sa.post(f"{BASE_URL}/api/fin/flow/dues/{TV}/defer", json={"week": TW, "kind": k, "deferred": True})
        w = wk(sa.get(f"{BASE_URL}/api/fin/flow/dues/{TV}").json(), TW)
        assert w["rent_deferred"] and w["cm_deferred"] and not w["rent_waived"]

    def test_flow(self, sa):
        bal0 = sa.get(f"{BASE_URL}/api/fin/residents/{TV}/balances").json()["balances"]
        fl0 = sa.get(f"{BASE_URL}/api/fin/flow", params={"month": "2026-10"}).json()
        r = sa.post(f"{BASE_URL}/api/fin/flow/dues/{TV}/fix", json={"action": "waive", "week": TW, "kinds": ["rent", "cm"], "note": "Testing the waive flow"})
        assert r.status_code == 200, r.text
        w = wk(r.json()["board"], TW)
        assert w["rent_waived"] and w["cm_waived"] and w["rent_deferred"] and w["rent_balance"] == 0 and w["cm_balance"] == 0, w
        assert len(w["fixes"]) >= 1
        r2 = sa.post(f"{BASE_URL}/api/fin/flow/dues/{TV}/fix", json={"action": "waive", "week": TW, "kinds": ["rent"], "note": "Testing the waive flow"})
        assert r2.status_code == 409
        r = sa.post(f"{BASE_URL}/api/fin/flow/dues/{TV}/fix", json={"action": "reopen", "week": TW, "kinds": ["rent", "cm"], "note": "Testing the reopen flow"})
        assert r.status_code == 200, r.text
        w = wk(r.json()["board"], TW)
        assert not w["rent_deferred"] and not w["rent_waived"] and w["rent_balance"] == 175 and w["cm_balance"] == 125, w
        r = sa.post(f"{BASE_URL}/api/fin/flow/dues/{TV}/fix", json={"action": "reopen", "week": TW, "kinds": ["rent", "cm"], "note": "Testing the reopen flow"})
        assert r.status_code == 409
        bal1 = sa.get(f"{BASE_URL}/api/fin/residents/{TV}/balances").json()["balances"]
        assert bal0 == bal1
        fl1 = sa.get(f"{BASE_URL}/api/fin/flow", params={"month": "2026-10"}).json()
        for k in ("internal", "summary", "categories"):
            if k in fl0:
                assert fl0[k] == fl1[k], (k, fl0[k], fl1[k])
        print("flow keys", list(fl0)[:20])
        types = {t["type"] for t in db.fin_transactions.find({"resident_id": TV, "reference_type": "dues_week_fix"}, {"_id": 0, "type": 1})}
        assert {"dues_week_waive", "dues_week_reopen"} <= types


# --- board consistency ---
class TestBoard:
    def test_board_vs_desk(self, sa):
        b = sa.get(f"{BASE_URL}/api/fin/flow/dues", params={"week": TW}).json()
        p = sa.get(f"{BASE_URL}/api/desk/pulse/money").json()
        tile = p.get("tiles", p)["loc_owed"]["value"]
        q = next(x for x in b["residents"] if x["id"] == QB)
        assert q["line_of_credit"] == 60.0
        assert abs(b["line_of_credit"] - tile) < 0.01, (b["line_of_credit"], tile)

    def test_flow_summary_excludes_memos(self, sa):
        r = sa.get(f"{BASE_URL}/api/fin/flow", params={"month": "2026-10"})
        assert r.status_code == 200, r.text
        txt = r.text
        assert "dues_week_waive" not in txt and "dues_week_reopen" not in txt and "dues_week_move" not in txt
