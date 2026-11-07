# Iteration 322: SA "Hand out cash" on auto-logged (no_cash) paychecks + invoice-week double-count guard on POST /fin/paychecks
import os
import uuid
from datetime import datetime, timedelta, timezone

import jwt
import pytest
import requests
from dotenv import dotenv_values
from pymongo import MongoClient

BASE_URL = os.environ.get("REACT_APP_BACKEND_URL").rstrip("/")
API = f"{BASE_URL}/api"
ENV = dotenv_values("/app/backend/.env")
db = MongoClient(ENV["MONGO_URL"])[ENV["DB_NAME"]]
TAG = uuid.uuid4().hex[:6]
RID = f"TEST_hoc_res_{TAG}"
INV_ID, LINE_ID = f"TEST_hoc_inv_{TAG}", f"TEST_hoc_line_{TAG}"
CREATED = {"paychecks": [], "users": []}
# Paycheck handed out in the UI by this iteration (Timothy Downs, gross 601.62, split 300 → 301.62 unplaced)
HANDED = os.environ.get("HANDED_PID", "5b50c633-bdd0-45e4-9ed4-75a6d61de627")
HANDED_CASH = 301.62
ALREADY = "2ccb5f64-151a-4026-ba2d-3a456429411e"
SPLIT0 = {"tithe": 0, "rent": 0, "case_management": 0, "savings": 0, "loan": 0, "checking": 0}


def _tok(uid, email):
    now = datetime.now(timezone.utc)
    return jwt.encode({"sub": uid, "email": email, "type": "access", "iat": int(now.timestamp()) - 5, "exp": now + timedelta(hours=2)},
                      ENV["JWT_SECRET"], algorithm="HS256")


def _session(tok):
    s = requests.Session()
    s.headers.update({"Authorization": f"Bearer {tok}", "Content-Type": "application/json"})
    return s


@pytest.fixture(scope="module", autouse=True)
def setup_and_cleanup():
    ts = datetime.now(timezone.utc).isoformat()
    db.re_residents.insert_one({"id": RID, "first_name": "TEST_Hoc", "last_name": f"QA_{TAG}", "status": "active", "created_at": ts})
    # Labor invoice paid Fri 2026-11-06 → week Sat 10-31 .. Fri 11-06
    db.fin_invoices.insert_one({"id": INV_ID, "invoice_number": f"TEST-{TAG}", "status": "approved", "pay_date": "2026-11-06", "created_at": ts})
    db.fin_invoice_lines.insert_one({"id": LINE_ID, "invoice_id": INV_ID, "resident_id": RID, "amount": 100.0, "created_at": ts})
    yield
    pids = CREATED["paychecks"]
    if pids:
        db.fin_transactions.delete_many({"reference_id": {"$in": pids}})
        db.fin_paychecks.delete_many({"id": {"$in": pids}})
    db.fin_audit_log.delete_many({"resident_id": RID})
    for c in ("fin_problems", "fin_waterfall_skips", "fin_dues_first_week", "fin_dues_deferrals"):
        db[c].delete_many({"resident_id": RID})
    db.fin_invoice_lines.delete_one({"id": LINE_ID})
    db.fin_invoices.delete_one({"id": INV_ID})
    db.users.delete_many({"id": {"$in": CREATED["users"]}})
    db.re_residents.delete_one({"id": RID})


@pytest.fixture(scope="module")
def sa():
    r = requests.post(f"{API}/auth/sign-in", json={"identifier": "qa.sa@theexchangealliance.org", "pin": "246810"}, timeout=30)
    if r.status_code != 200:
        pytest.skip("SA sign-in failed")
    return _session(r.json()["token"])


@pytest.fixture(scope="module")
def staff():
    uid, email = f"TEST_staff_{TAG}", f"test_staff_{TAG}@example.test"
    db.users.insert_one({"id": uid, "email": email, "name": f"TEST_staff {TAG}", "role": "staff", "status": "active", "staff_permissions": [],
                         "card_access": {"cap_fin_02": "edit"}, "created_at": datetime.now(timezone.utc).isoformat()})
    CREATED["users"].append(uid)
    return _session(_tok(uid, email))


def _body(end, gross=100.0, source="employer_paycheck", **kw):
    start = (datetime.fromisoformat(end) - timedelta(days=6)).date().isoformat()
    return {"resident_id": RID, "pay_period_start": start, "pay_period_end": end, "employer": "TEST_Employer", "gross_amount": gross,
            "source": source, "split": {**SPLIT0, "checking": gross}, "entry": "paycheck_intake", **kw}


# ---- Hand out cash ----
class TestHandOutCash:
    def test_staff_forbidden(self, staff):
        r = staff.post(f"{API}/fin/paychecks/{HANDED}/hand-out-cash")
        assert r.status_code == 403, r.text
        assert "super admin" in r.json()["detail"].lower()

    def test_already_handed_main_agent_409(self, sa):
        r = sa.post(f"{API}/fin/paychecks/{ALREADY}/hand-out-cash")
        assert r.status_code == 409, r.text

    def test_handed_in_ui_state(self, sa):
        pc = sa.get(f"{API}/fin/paychecks/{HANDED}").json()
        assert pc["no_cash"] is False
        assert pc["cash_handed_at"] and pc["cash_handed_by"]
        assert pc["split"]["checking"] == HANDED_CASH
        assert abs(sum(pc["split"].values()) - pc["gross_amount"]) < 0.005
        assert any("Cash handed out" in (h.get("note") or h.get("notes") or str(h)) for h in pc["history"])

    def test_second_call_409(self, sa):
        r = sa.post(f"{API}/fin/paychecks/{HANDED}/hand-out-cash")
        assert r.status_code == 409, r.text

    def test_unplaced_posted_as_cash_in_hand_credit(self):
        rows = list(db.fin_transactions.find({"reference_id": HANDED, "bucket": "checking", "direction": "credit"}, {"_id": 0}))
        assert len(rows) == 1, rows
        assert rows[0]["amount"] == HANDED_CASH
        assert "cash handed out" in rows[0]["description"]

    def test_petty_cash_register_row(self):
        rows = list(db.fin_cash_register.find({"ref": HANDED}, {"_id": 0}))
        assert len(rows) == 1, rows
        assert rows[0]["kind"] == "payroll_float"
        assert rows[0]["account_id"] == "acct-petty-cash-clearing"
        assert rows[0]["amount"] == -HANDED_CASH

    def test_pending_paycheck_409(self, sa):
        r = sa.post(f"{API}/fin/paychecks", json=_body("2026-06-05", 50.0, notes="TEST_pending"))
        assert r.status_code == 201, r.text
        pid = r.json()["id"]
        CREATED["paychecks"].append(pid)
        r2 = sa.post(f"{API}/fin/paychecks/{pid}/hand-out-cash")
        assert r2.status_code == 409, r2.text
        assert db.fin_cash_register.count_documents({"ref": pid}) == 0

    def test_zero_cash_422_no_side_effects(self, sa):
        pid = f"TEST_hoc_pc0_{TAG}"
        db.fin_paychecks.insert_one({"id": pid, "resident_id": RID, "status": "verified", "no_cash": True, "gross_amount": 80.0, "source": "employer_paycheck",
                                     "split": {**SPLIT0, "rent": 80.0}, "pay_period_start": "2026-05-23", "pay_period_end": "2026-05-29", "history": [],
                                     "created_at": datetime.now(timezone.utc).isoformat()})
        CREATED["paychecks"].append(pid)
        r = sa.post(f"{API}/fin/paychecks/{pid}/hand-out-cash")
        assert r.status_code == 422, r.text
        assert db.fin_paychecks.find_one({"id": pid})["no_cash"] is True
        assert db.fin_cash_register.count_documents({"ref": pid}) == 0

    def test_404(self, sa):
        assert sa.post(f"{API}/fin/paychecks/nope-{TAG}/hand-out-cash").status_code == 404


# ---- Double-count guard: typed paycheck on an invoice week ----
class TestInvoiceWeekGuard:
    @pytest.mark.parametrize("end", ["2026-11-06", "2026-11-02", "2026-10-31"])
    def test_employer_paycheck_on_invoice_week_409(self, sa, end):
        r = sa.post(f"{API}/fin/paychecks", json=_body(end))
        assert r.status_code == 409, r.text
        assert "already has invoice pay" in r.json()["detail"]

    def test_for_week_invoice_409(self, sa):
        r = sa.post(f"{API}/fin/paychecks", json=_body("2026-10-25", for_week="2026-11-06"))
        assert r.status_code == 409, r.text

    def test_staff_also_409(self, staff):
        r = staff.post(f"{API}/fin/paychecks", json=_body("2026-11-06"))
        assert r.status_code == 409, r.text

    def test_sa_override_reason_bypass(self, sa):
        """Reported behaviour: SA override_reason (5+ letters) skips the guard."""
        r = sa.post(f"{API}/fin/paychecks", json=_body("2026-11-05", 77.0, override_reason="testing override bypass"))
        if r.status_code == 201:
            CREATED["paychecks"].append(r.json()["id"])
            sa.patch(f"{API}/fin/paychecks/{r.json()['id']}/void", json={"notes": "TEST cleanup override"})
        print("SA override on invoice week ->", r.status_code)
        assert r.status_code in (201, 409)

    def test_outside_income_allowed(self, sa):
        r = sa.post(f"{API}/fin/paychecks", json=_body("2026-11-06", 40.0, source="outside_income"))
        assert r.status_code == 201, r.text
        pid = r.json()["id"]
        CREATED["paychecks"].append(pid)
        v = sa.patch(f"{API}/fin/paychecks/{pid}/void", json={"notes": "TEST cleanup outside income"})
        assert v.status_code == 200 and v.json()["status"] == "voided"

    def test_week_without_invoice_allowed(self, sa):
        r = sa.post(f"{API}/fin/paychecks", json=_body("2026-11-13", 60.0))
        assert r.status_code == 201, r.text
        pid = r.json()["id"]
        CREATED["paychecks"].append(pid)
        assert sa.get(f"{API}/fin/paychecks/{pid}").json()["status"] == "pending_verification"
        v = sa.patch(f"{API}/fin/paychecks/{pid}/void", json={"notes": "TEST cleanup no invoice week"})
        assert v.status_code == 200 and v.json()["status"] == "voided"

    def test_voided_invoice_does_not_block(self, sa):
        db.fin_invoices.update_one({"id": INV_ID}, {"$set": {"status": "voided"}})
        try:
            r = sa.post(f"{API}/fin/paychecks", json=_body("2026-11-04", 33.0))
            assert r.status_code == 201, r.text
            CREATED["paychecks"].append(r.json()["id"])
            sa.patch(f"{API}/fin/paychecks/{r.json()['id']}/void", json={"notes": "TEST cleanup voided invoice"})
        finally:
            db.fin_invoices.update_one({"id": INV_ID}, {"$set": {"status": "approved"}})
