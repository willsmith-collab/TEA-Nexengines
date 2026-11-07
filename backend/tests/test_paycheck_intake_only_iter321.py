# Iteration 321: Paycheck Intake is the only place to log a paycheck — entry gates, 410s on removed flows, SA lock release, week_invoices per line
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
RID = f"TEST_intake_res_{TAG}"
VENDOR = db.fin_vendors.find_one({}, {"_id": 0, "id": 1, "name": 1})
CREATED = {"paychecks": [], "users": [], "locks": [], "invoices": [], "lines": []}
SPLIT_ZERO = {"tithe": 0, "rent": 0, "case_management": 0, "savings": 0, "loan": 0, "checking": 0}


def _tok(uid, email):
    now = datetime.now(timezone.utc)
    return jwt.encode({"sub": uid, "email": email, "type": "access", "iat": int(now.timestamp()) - 5, "exp": now + timedelta(hours=2)},
                      ENV["JWT_SECRET"], algorithm="HS256")


def _session(tok):
    s = requests.Session()
    s.headers.update({"Authorization": f"Bearer {tok}", "Content-Type": "application/json"})
    return s


def _temp_user(role, extra=None):
    uid = f"TEST_{role}_{TAG}"
    email = f"test_{role}_{TAG}@example.test"
    db.users.insert_one({"id": uid, "email": email, "name": f"TEST_{role} {TAG}", "role": role, "status": "active", "staff_permissions": [],
                         "card_access": {"cap_fin_02": "edit", "cap_fin_review": "edit"}, "created_at": datetime.now(timezone.utc).isoformat(), **(extra or {})})
    CREATED["users"].append(uid)
    return _session(_tok(uid, email))


@pytest.fixture(scope="module", autouse=True)
def setup_and_cleanup():
    ts = datetime.now(timezone.utc).isoformat()
    db.re_residents.insert_one({"id": RID, "first_name": "TEST_Intake", "last_name": f"QA_{TAG}", "status": "active", "created_at": ts})
    db.par_partners.insert_one({"id": f"TEST_par_{TAG}", "first_name": "TEST_Partner", "last_name": TAG, "status": "active", "type": "ambassador", "resident_ids": [RID], "created_at": ts})
    yield
    db.par_partners.delete_one({"id": f"TEST_par_{TAG}"})
    pids = CREATED["paychecks"]
    if pids:
        db.fin_transactions.delete_many({"reference_id": {"$in": pids}})
        db.fin_paychecks.delete_many({"id": {"$in": pids}})
    db.fin_dues_week_locks.delete_many({"id": {"$in": CREATED["locks"]}})
    db.fin_audit_log.delete_many({"resident_id": RID})
    for c in db.list_collection_names():
        if c.startswith("fin_") and c not in ("fin_vendors",):
            db[c].delete_many({"resident_id": RID})
    db.fin_invoice_lines.delete_many({"id": {"$in": CREATED["lines"]}})
    db.fin_invoices.delete_many({"id": {"$in": CREATED["invoices"]}})
    db.users.delete_many({"id": {"$in": CREATED["users"]}})
    db.re_residents.delete_one({"id": RID})


@pytest.fixture(scope="module")
def sa():
    r = requests.post(f"{API}/auth/sign-in", json={"identifier": "qa.sa@theexchangealliance.org", "pin": "246810"}, timeout=30)
    if r.status_code != 200:
        pytest.skip("SA sign-in failed")
    return _session(r.json()["token"])


def _body(gross=100.0, start="2026-10-24", end="2026-10-30", **kw):
    return {"resident_id": RID, "pay_period_start": start, "pay_period_end": end, "employer": "TEST_Employer", "gross_amount": gross,
            "pay_date": end, "split": {**SPLIT_ZERO, "checking": gross}, "notes": "TEST_ iteration 321", **kw}


# --- POST /fin/paychecks entry gate
class TestPaycheckEntryGate:
    def test_no_entry_403(self, sa):
        r = sa.post(f"{API}/fin/paychecks", json=_body())
        assert r.status_code == 403, r.text
        assert "Paycheck Intake" in r.json()["detail"]

    def test_wrong_entry_403(self, sa):
        r = sa.post(f"{API}/fin/paychecks", json=_body(entry="session"))
        assert r.status_code == 403, r.text

    def test_sa_with_entry_201(self, sa):
        r = sa.post(f"{API}/fin/paychecks", json=_body(gross=111.11, entry="paycheck_intake"))
        assert r.status_code == 201, r.text
        d = r.json()
        CREATED["paychecks"].append(d["id"])
        assert d["resident_id"] == RID and d["gross_amount"] == 111.11 and d["status"] == "pending_verification"
        g = sa.get(f"{API}/fin/paychecks", params={"resident_id": RID})
        assert g.status_code == 200
        rows = g.json() if isinstance(g.json(), list) else (g.json().get("paychecks") or g.json().get("items") or [])
        assert any(p["id"] == d["id"] for p in rows)

    def test_resident_role_403(self):
        s = _temp_user("resident", {"resident_id": RID})
        r = s.post(f"{API}/fin/paychecks", json=_body(gross=12.0, entry="paycheck_intake"))
        assert r.status_code == 403, r.text

    def test_partner_role_403(self):
        s = _temp_user("partner_user", {"partner_id": f"TEST_par_{TAG}"})
        r = s.post(f"{API}/fin/paychecks", json=_body(gross=13.0, entry="paycheck_intake"))
        assert r.status_code == 403, r.text
        assert "Paycheck Intake" in r.text or "partner" in r.text.lower(), r.text
        print("partner:", r.text)


# --- Hand-locked week: SA logs and releases the lock, staff gets 409
class TestLockedWeek:
    WEEK = "2026-10-23"  # Friday

    def _lock(self):
        lid = f"TEST_lock_{uuid.uuid4().hex[:8]}"
        db.fin_dues_week_locks.insert_one({"id": lid, "resident_id": RID, "week": self.WEEK, "values": {}, "txn_ids": [], "active": True,
                                           "note": "TEST_ lock", "by": {"id": None, "name": "TEST"}, "at": datetime.now(timezone.utc).isoformat()})
        CREATED["locks"].append(lid)
        return lid

    def test_staff_409_on_locked_week(self):
        lid = self._lock()
        s = _temp_user("staff")
        r = s.post(f"{API}/fin/paychecks", json=_body(gross=44.0, start="2026-10-17", end="2026-10-23", entry="paycheck_intake", for_week=self.WEEK))
        if r.status_code == 201:
            CREATED["paychecks"].append(r.json()["id"])
        assert r.status_code == 409, r.text
        assert db.fin_dues_week_locks.find_one({"id": lid})["active"] is True
        db.fin_dues_week_locks.update_one({"id": lid}, {"$set": {"active": False}})

    def test_staff_without_entry_403(self):
        s = _temp_user("staff", {"id_suffix": "x"}) if False else None  # reuse below
        s = _session(_tok(f"TEST_staff_{TAG}", f"test_staff_{TAG}@example.test"))
        r = s.post(f"{API}/fin/paychecks", json=_body(gross=45.0))
        assert r.status_code == 403, r.text

    def test_sa_releases_lock(self, sa):
        lid = self._lock()
        r = sa.post(f"{API}/fin/paychecks", json=_body(gross=55.0, start="2026-10-17", end="2026-10-23", entry="paycheck_intake", for_week=self.WEEK))
        assert r.status_code == 201, r.text
        CREATED["paychecks"].append(r.json()["id"])
        lk = db.fin_dues_week_locks.find_one({"id": lid}, {"_id": 0})
        assert lk["active"] is False
        assert db.fin_audit_log.find_one({"action": "week_lock_released", "lock_id": lid}) is not None

    def test_for_week_not_friday_422(self, sa):
        r = sa.post(f"{API}/fin/paychecks", json=_body(gross=56.0, entry="paycheck_intake", for_week="2026-10-22"))
        assert r.status_code == 422, r.text


# --- Removed flows return 410; unlock still routed
class TestRemovedFlows:
    def test_lock_410(self, sa):
        r = sa.post(f"{API}/fin/flow/dues/{RID}/lock", json={"week": "2026-10-23", "values": {"rent_paid": 1}, "note": "TEST note here"})
        assert r.status_code == 410, r.text

    def test_unlock_still_works(self, sa):
        lid = f"TEST_lock_{uuid.uuid4().hex[:8]}"
        db.fin_dues_week_locks.insert_one({"id": lid, "resident_id": RID, "week": "2026-10-16", "values": {}, "txn_ids": [], "active": True,
                                           "note": "TEST_", "by": {"id": None, "name": "TEST"}, "at": datetime.now(timezone.utc).isoformat()})
        CREATED["locks"].append(lid)
        r = sa.post(f"{API}/fin/flow/dues/{RID}/lock/2026-10-16/unlock", json={"note": "TEST unlock note"})
        assert r.status_code in (200, 201), r.text
        assert db.fin_dues_week_locks.find_one({"id": lid})["active"] is False

    def test_create_all_410(self, sa):
        r = sa.post(f"{API}/fin/paychecks-owed/bulk/create-all", json={"line_ids": ["x"]})
        assert r.status_code == 410, r.text

    def test_lifepass_report_410(self):
        r = requests.post(f"{API}/lp/portal/resident/financials/paychecks", params={"token": "x"},
                          json={"gross_amount": 10, "pay_period_start": "2026-10-24", "pay_period_end": "2026-10-30"})
        assert r.status_code == 410, r.text

    def test_statement_add_paycheck_410(self, sa):
        found = None
        for st in sa.get(f"{API}/fin/statements").json().get("items", []):
            d = sa.get(f"{API}/fin/statements/{st['id']}").json()
            it = next((z for z in d.get("items", []) if z.get("type") == "paycheck" and z.get("state") == "pdf_only"), None)
            if it:
                found = (st["id"], it["key"])
                break
        if not found:
            pytest.skip("no pdf_only paycheck item in any statement")
        r = sa.post(f"{API}/fin/statements/{found[0]}/act", json={"key": found[1], "action": "add"})
        assert r.status_code == 410, r.text


# --- Paychecks owed create_one gate + week_invoices per line
class TestOwedAndWeekInvoices:
    def _invoice(self, pay):
        iid, lid = f"TEST_inv_{uuid.uuid4().hex[:8]}", f"TEST_line_{uuid.uuid4().hex[:8]}"
        ts = datetime.now(timezone.utc).isoformat()
        db.fin_invoices.insert_one({"id": iid, "vendor_id": VENDOR["id"], "flow": "receivable", "invoice_number": f"TEST{TAG.upper()}", "invoice_date": "2026-11-02",
                                    "period_start": "2026-10-24", "period_end": "2026-10-30", "pay_date": "2026-11-03", "status": "approved", "voided": False,
                                    "resident_ids": [RID], "total_amount": pay, "paid_amount": 0, "created_at": ts})
        db.fin_invoice_lines.insert_one({"id": lid, "invoice_id": iid, "resident_id": RID, "line_pay": pay, "line_total": pay, "reg_hours": 10, "pay_rate": pay / 10, "created_at": ts})
        CREATED["invoices"].append(iid)
        CREATED["lines"].append(lid)
        return iid, lid

    def _row(self, sa):
        r = sa.get(f"{API}/fin/residents", params={"week_start": "2026-10-31"}, timeout=120)
        assert r.status_code == 200, r.text
        return next(x for x in r.json()["residents"] if x["id"] == RID)

    def test_week_invoice_line_shape_and_create_one(self, sa):
        iid, lid = self._invoice(80.0)
        wi = self._row(sa)["week_invoices"]
        line = next(i for i in wi if i["line_id"] == lid)
        keys = {"line_id", "invoice_id", "invoice_number", "vendor_name", "pay_date", "status", "logged", "split", "period_start", "period_end", "amount"}
        assert keys <= set(line), line
        assert line["logged"] is False and line["split"] and line["period_start"] == "2026-10-24" and line["period_end"] == "2026-10-30"
        assert line["amount"] == 80.0 and line["invoice_id"] == iid and line["vendor_name"] == VENDOR["name"]
        # no entry → 403
        r = sa.post(f"{API}/fin/paychecks-owed/{lid}", json={})
        assert r.status_code == 403, r.text
        r = requests.post(f"{API}/fin/paychecks-owed/{lid}", headers={"Authorization": sa.headers["Authorization"]})
        assert r.status_code == 403, r.text
        # with entry + split → 201 linked invoice paycheck
        split = {**SPLIT_ZERO, "rent": 30.0, "checking": 50.0}
        r = sa.post(f"{API}/fin/paychecks-owed/{lid}", json={"entry": "paycheck_intake", "split": split})
        assert r.status_code == 201, r.text
        d = r.json()
        CREATED["paychecks"].append(d["id"])
        assert d["invoice_id"] == iid and d["invoice_line_id"] == lid and d["source_info"]["kind"] == "invoice"
        assert d["split"]["rent"] == 30.0 and d["gross_amount"] == 80.0
        assert db.fin_invoice_lines.find_one({"id": lid})["paycheck_id"] == d["id"]
        line2 = next(i for i in self._row(sa)["week_invoices"] if i["line_id"] == lid)
        assert line2["logged"] is True and line2["split"] is None

    def test_owed_create_staff_entry_resident_403(self):
        _, lid = self._invoice(25.0)
        s = _session(_tok(f"TEST_partner_user_{TAG}", f"test_partner_user_{TAG}@example.test"))
        r = s.post(f"{API}/fin/paychecks-owed/{lid}", json={"entry": "paycheck_intake"})
        assert r.status_code == 403, r.text


# --- Regression: intake paychecks can still be edited, voided, verified and void-posted; voiding an invoice paycheck reopens its line
class TestIntakeLifecycle:
    def _make(self, sa, gross, start="2026-10-10", end="2026-10-16"):
        r = sa.post(f"{API}/fin/paychecks", json=_body(gross=gross, start=start, end=end, entry="paycheck_intake"))
        assert r.status_code == 201, r.text
        CREATED["paychecks"].append(r.json()["id"])
        return r.json()["id"]

    def test_edit_then_void(self, sa):
        pid = self._make(sa, 70.0)
        r = sa.patch(f"{API}/fin/paychecks/{pid}", json={"gross_amount": 72.0, "split": {**SPLIT_ZERO, "checking": 72.0}, "reason": "TEST edit amount"})
        assert r.status_code == 200, r.text
        assert r.json()["gross_amount"] == 72.0
        r = sa.patch(f"{API}/fin/paychecks/{pid}/void", json={"notes": "TEST void cleanup"})
        assert r.status_code == 200, r.text
        assert db.fin_paychecks.find_one({"id": pid})["status"] == "voided"

    def test_verify_then_void_posted(self, sa):
        pid = self._make(sa, 90.0, start="2026-10-03", end="2026-10-09")
        r = sa.patch(f"{API}/fin/paychecks/{pid}/verify", json={})
        assert r.status_code == 200, r.text
        pc = db.fin_paychecks.find_one({"id": pid}, {"_id": 0})
        print("verified status:", pc["status"], "ledger:", len(pc.get("ledger_txn_ids") or []))
        assert pc["status"] == "verified"
        r = sa.post(f"{API}/fin/paychecks/{pid}/void-posted", json={"notes": "TEST void posted"})
        assert r.status_code == 200, r.text
        assert db.fin_paychecks.find_one({"id": pid})["status"] == "voided"

    def test_void_invoice_paycheck_reopens_line(self, sa):
        t = TestOwedAndWeekInvoices()
        _, lid = t._invoice(33.0)
        r = sa.post(f"{API}/fin/paychecks-owed/{lid}", json={"entry": "paycheck_intake"})
        assert r.status_code == 201, r.text
        pid = r.json()["id"]
        CREATED["paychecks"].append(pid)
        assert sa.patch(f"{API}/fin/paychecks/{pid}/void", json={"notes": "TEST void cleanup"}).status_code == 200
        line = next(i for i in t._row(sa)["week_invoices"] if i["line_id"] == lid)
        assert line["logged"] is False and line["split"]
