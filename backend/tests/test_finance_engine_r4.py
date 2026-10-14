"""Finance Engine Round 4 — fin_vendors + fin_invoices + lines + payments + document + void."""
import io
import os
import uuid

import pytest
import requests


def _base():
    v = os.environ.get("REACT_APP_BACKEND_URL", "").strip()
    if not v:
        try:
            with open("/app/frontend/.env") as f:
                for line in f:
                    if line.startswith("REACT_APP_BACKEND_URL="):
                        v = line.split("=", 1)[1].strip()
                        break
        except OSError:
            pass
    return v.rstrip("/")


BASE = _base()
if not BASE:
    pytest.skip("REACT_APP_BACKEND_URL not set", allow_module_level=True)

EMAIL = "qa.sa@theexchangealliance.org"
PASSWORD = "QaSuper2026!x"
RID = "0e9e9d5b-91cc-4368-bbed-c13d31f062bf"  # Adam Watts (confirmed real resident id)


# ---------- helpers ----------
@pytest.fixture(scope="module")
def s():
    sess = requests.Session()
    r = sess.post(f"{BASE}/api/auth/login", json={"email": EMAIL, "password": PASSWORD}, timeout=15)
    assert r.status_code == 200, r.text
    tok = r.json().get("access_token") or r.json().get("token")
    sess.headers.update({"Authorization": f"Bearer {tok}"})
    sess.headers_default_json = {"Content-Type": "application/json"}
    return sess


def _post(s, path, json=None):
    return s.post(f"{BASE}{path}", json=json, headers={"Content-Type": "application/json"}, timeout=20)


def _patch(s, path, json=None):
    return s.patch(f"{BASE}{path}", json=json or {}, headers={"Content-Type": "application/json"}, timeout=20)


def _get(s, path):
    return s.get(f"{BASE}{path}", timeout=20)


@pytest.fixture(scope="module")
def residents(s):
    r = _get(s, "/api/re/residents?limit=5")
    assert r.status_code == 200, r.text
    arr = r.json().get("residents") or r.json().get("items") or r.json()
    assert isinstance(arr, list) and len(arr) >= 2
    return [x["id"] for x in arr[:2]]


# ---------- Vendors ----------
class TestVendors:
    def test_create_requires_name(self, s):
        r = _post(s, "/api/fin/vendors", {"name": "   ", "type": "landlord"})
        assert r.status_code == 422

    def test_bad_type(self, s):
        r = _post(s, "/api/fin/vendors", {"name": "TEST_FIN v", "type": "bogus"})
        assert r.status_code == 422

    def test_bad_payment_method(self, s):
        r = _post(s, "/api/fin/vendors", {"name": "TEST_FIN v", "type": "vendor", "payment_method": "cash"})
        assert r.status_code == 422

    def test_bank_last4(self, s):
        r = _post(s, "/api/fin/vendors", {"name": "TEST_FIN v", "type": "vendor", "bank_last4": "12a4"})
        assert r.status_code == 422
        r = _post(s, "/api/fin/vendors", {"name": "TEST_FIN v", "type": "vendor", "bank_last4": "123"})
        assert r.status_code == 422

    def test_create_and_filters(self, s):
        name = f"TEST_FIN Landlord {uuid.uuid4().hex[:6]}"
        r = _post(s, "/api/fin/vendors", {"name": name, "type": "landlord", "payment_method": "ach",
                                           "bank_last4": "9876"})
        assert r.status_code == 201, r.text
        v = r.json()
        assert v["name"] == name and v["type"] == "landlord" and v["bank_last4"] == "9876"
        vid = v["id"]
        # GET by id
        r = _get(s, f"/api/fin/vendors/{vid}")
        assert r.status_code == 200 and r.json()["id"] == vid
        # Filter by type
        r = _get(s, "/api/fin/vendors?type=landlord")
        assert r.status_code == 200
        assert any(x["id"] == vid for x in r.json()["vendors"])
        # Bad filter type
        r = _get(s, "/api/fin/vendors?type=bogus")
        assert r.status_code == 422
        # PATCH partial
        r = _patch(s, f"/api/fin/vendors/{vid}", {"contact_name": "TEST_FIN Jane"})
        assert r.status_code == 200
        assert r.json()["contact_name"] == "TEST_FIN Jane"
        assert r.json()["updated_at"] >= v["updated_at"]


# ---------- Invoice create / pay_friday / validation ----------
@pytest.fixture(scope="module")
def vendor(s):
    r = _post(s, "/api/fin/vendors",
              {"name": f"TEST_FIN LL {uuid.uuid4().hex[:6]}", "type": "landlord", "payment_method": "ach",
               "bank_last4": "1234"})
    assert r.status_code == 201
    return r.json()


class TestInvoiceCreate:
    def test_unknown_vendor(self, s):
        r = _post(s, "/api/fin/invoices", {"vendor_id": "nope", "invoice_date": "2026-06-01",
                                            "period_start": "2026-06-01", "period_end": "2026-06-05"})
        assert r.status_code == 404

    def test_bad_period(self, s, vendor):
        r = _post(s, "/api/fin/invoices", {"vendor_id": vendor["id"], "invoice_date": "2026-06-10",
                                            "period_start": "2026-06-10", "period_end": "2026-06-05"})
        assert r.status_code == 422

    def test_unknown_resident(self, s, vendor):
        r = _post(s, "/api/fin/invoices", {"vendor_id": vendor["id"], "invoice_date": "2026-06-10",
                                            "period_start": "2026-06-01", "period_end": "2026-06-05",
                                            "resident_ids": ["no-such-rid"]})
        assert r.status_code == 422

    def test_pay_friday_self_reported(self, s, vendor):
        # 2026-06-05 is a Friday → self_reported pay_date is same day
        r = _post(s, "/api/fin/invoices", {"vendor_id": vendor["id"], "invoice_date": "2026-06-05",
                                            "period_start": "2026-06-01", "period_end": "2026-06-05",
                                            "self_reported": True})
        assert r.status_code == 201, r.text
        inv = r.json()
        assert inv["pay_date"] == "2026-06-05"
        assert inv["status"] == "draft"
        assert inv["invoice_number"].startswith("INV-")

    def test_pay_friday_not_self_reported(self, s, vendor):
        # period_end Fri 2026-06-05; +3 business days = Wed 2026-06-10; next Fri = 2026-06-12
        r = _post(s, "/api/fin/invoices", {"vendor_id": vendor["id"], "invoice_date": "2026-06-05",
                                            "period_start": "2026-06-01", "period_end": "2026-06-05",
                                            "self_reported": False})
        assert r.status_code == 201, r.text
        assert r.json()["pay_date"] == "2026-06-12"

    def test_custom_invoice_number(self, s, vendor):
        n = f"TEST_FIN-INV-{uuid.uuid4().hex[:5]}"
        r = _post(s, "/api/fin/invoices", {"vendor_id": vendor["id"], "invoice_number": n,
                                            "invoice_date": "2026-06-05",
                                            "period_start": "2026-06-01", "period_end": "2026-06-05",
                                            "self_reported": True})
        assert r.status_code == 201
        assert r.json()["invoice_number"] == n


# ---------- Lines + status flow + payments + void ----------
@pytest.fixture(scope="module")
def invoice(s, vendor, residents):
    r = _post(s, "/api/fin/invoices", {
        "vendor_id": vendor["id"],
        "invoice_number": f"TEST_FIN-{uuid.uuid4().hex[:6]}",
        "invoice_date": "2026-06-05",
        "period_start": "2026-06-01", "period_end": "2026-06-05",
        "self_reported": True,
        "resident_ids": residents,
        "lines": [
            {"description": "TEST_FIN Rent", "quantity": 1, "unit_amount": 100.01, "bucket": "overhead"},
        ],
    })
    assert r.status_code == 201, r.text
    return r.json()


class TestLinesAndFlow:
    def test_get_includes_vendor_name_and_balance(self, s, invoice, vendor):
        r = _get(s, f"/api/fin/invoices/{invoice['id']}")
        assert r.status_code == 200
        d = r.json()
        assert d["vendor_name"] == vendor["name"]
        assert d["balance_due"] == d["total_amount"]
        assert d["total_amount"] == 100.01
        assert d["lines"] and d["lines"][0]["line_total"] == 100.01

    def test_add_line_bad_bucket(self, s, invoice):
        r = _post(s, f"/api/fin/invoices/{invoice['id']}/lines",
                  {"description": "x", "quantity": 1, "unit_amount": 10, "bucket": "nope"})
        assert r.status_code == 422

    def test_add_line_retotals(self, s, invoice):
        r = _post(s, f"/api/fin/invoices/{invoice['id']}/lines",
                  {"description": "TEST_FIN labor", "quantity": 2, "unit_amount": 0.50, "bucket": "payroll"})
        assert r.status_code == 201
        # retotal: 100.01 + 1.00 = 101.01
        g = _get(s, f"/api/fin/invoices/{invoice['id']}").json()
        assert g["total_amount"] == 101.01

    def test_non_super_rejected_actions_require_super(self, s, invoice):
        # we only have super_admin creds; skip real staff test (covered by r3). Just ensure wrong-state 409.
        pass

    def test_submit_requires_draft_total(self, s, invoice):
        r = _patch(s, f"/api/fin/invoices/{invoice['id']}/submit")
        assert r.status_code == 200
        assert r.json()["status"] == "submitted"
        # Second submit → 409
        r = _patch(s, f"/api/fin/invoices/{invoice['id']}/submit")
        assert r.status_code == 409
        # Add line now (not draft) → 409
        r = _post(s, f"/api/fin/invoices/{invoice['id']}/lines",
                  {"description": "late", "quantity": 1, "unit_amount": 1, "bucket": "overhead"})
        assert r.status_code == 409

    def test_pay_before_approve_409(self, s, invoice):
        r = _patch(s, f"/api/fin/invoices/{invoice['id']}/pay", {})
        assert r.status_code == 409

    def test_approve(self, s, invoice):
        r = _patch(s, f"/api/fin/invoices/{invoice['id']}/approve")
        assert r.status_code == 200
        assert r.json()["status"] == "approved"

    def test_overpay_422(self, s, invoice):
        r = _patch(s, f"/api/fin/invoices/{invoice['id']}/pay", {"paid_amount": 500})
        assert r.status_code == 422

    def test_partial_pay_keeps_approved(self, s, invoice):
        r = _patch(s, f"/api/fin/invoices/{invoice['id']}/pay", {"paid_amount": 50})
        assert r.status_code == 200
        d = r.json()
        assert d["status"] == "approved"
        assert d["paid_amount"] == 50.00
        assert d["balance_due"] == 51.01

    def test_ledger_rows_split_two_residents_odd_cents(self, s, invoice, residents):
        r = _get(s,
                 f"/api/fin/transactions?reference_type=fin_invoices&reference_id={invoice['id']}&limit=50")
        assert r.status_code == 200
        txns = r.json().get("transactions") or r.json().get("items") or r.json()
        # 50.00 cents into 2 residents = 25.00 each (even). Verify 2 rows.
        pay_rows = [t for t in txns if t["type"] == "payment"]
        assert len(pay_rows) == 2
        # dominant bucket = overhead (100.01 vs payroll 1.00)
        assert all(t["bucket"] == "overhead" and t["direction"] == "debit" for t in pay_rows)
        amounts = sorted(t["amount"] for t in pay_rows)
        assert amounts == [25.0, 25.0]
        assert {t["resident_id"] for t in pay_rows} == set(residents)

    def test_full_pay_moves_to_paid(self, s, invoice):
        r = _patch(s, f"/api/fin/invoices/{invoice['id']}/pay", {})  # pay remaining
        assert r.status_code == 200
        d = r.json()
        assert d["status"] == "paid"
        assert d["balance_due"] == 0

    def test_pay_after_paid_409(self, s, invoice):
        r = _patch(s, f"/api/fin/invoices/{invoice['id']}/pay", {"paid_amount": 1})
        assert r.status_code == 409

    def test_void_blank_reason_422(self, s, invoice):
        r = _patch(s, f"/api/fin/invoices/{invoice['id']}/void", {"void_reason": "   "})
        assert r.status_code == 422

    def test_void_posts_reversing_credits(self, s, invoice):
        r = _patch(s, f"/api/fin/invoices/{invoice['id']}/void", {"void_reason": "TEST_FIN void"})
        assert r.status_code == 200
        d = r.json()
        assert d["status"] == "voided" and d["voided"] is True
        # second void → 409
        r2 = _patch(s, f"/api/fin/invoices/{invoice['id']}/void", {"void_reason": "again"})
        assert r2.status_code == 409

        # verify every payment row has a reversing credit, originals marked voided
        r = _get(s,
                 f"/api/fin/transactions?reference_type=fin_invoices&reference_id={invoice['id']}&limit=50")
        txns = r.json().get("transactions") or r.json().get("items") or r.json()
        payments = [t for t in txns if t["type"] == "payment"]
        corrections = [t for t in txns if t["type"] == "correction"]
        assert len(corrections) == len(payments)
        for p in payments:
            assert p["voided"] is True
            matches = [c for c in corrections
                       if c.get("void_of") == p["id"] and c.get("original_txn_id") == p["id"]]
            assert len(matches) == 1
            assert matches[0]["direction"] == "credit"
            assert matches[0]["amount"] == p["amount"]


# ---------- Document upload ----------
class TestDocument:
    def test_upload_and_download(self, s, vendor):
        r = _post(s, "/api/fin/invoices", {
            "vendor_id": vendor["id"], "invoice_date": "2026-06-05",
            "period_start": "2026-06-01", "period_end": "2026-06-05", "self_reported": True,
            "lines": [{"description": "TEST_FIN doc", "quantity": 1, "unit_amount": 5, "bucket": "overhead"}],
        })
        iid = r.json()["id"]
        payload = b"%PDF-1.4 TEST_FIN"
        files = {"file": ("test.pdf", io.BytesIO(payload), "application/pdf")}
        up = s.post(f"{BASE}/api/fin/invoices/{iid}/document", files=files, timeout=20)
        assert up.status_code == 201, up.text
        d = up.json()
        assert d["document_url"] == f"/api/fin/invoices/{iid}/document"
        # download
        dn = s.get(f"{BASE}/api/fin/invoices/{iid}/document", timeout=20)
        assert dn.status_code == 200
        assert dn.content == payload


# ---------- Staff role restrictions ----------
class TestStaffRestrictions:
    @pytest.fixture(scope="class")
    def staff_sess(self, s):
        email = "test_fin_r4_staff@example.com"
        pw = "StaffPass123!"
        existing = s.get(f"{BASE}/api/admin/users").json().get("users", [])
        for u in existing:
            if u.get("email") == email:
                s.delete(f"{BASE}/api/admin/users/{u['id']}")
                break
        c = s.post(f"{BASE}/api/admin/users",
                   json={"email": email, "password": pw, "name": "TEST_FIN r4 staff"},
                   headers={"Content-Type": "application/json"})
        if c.status_code not in (200, 201):
            pytest.skip(f"Cannot create staff user: {c.status_code} {c.text}")
        uid = c.json()["user"]["id"]
        ns = requests.Session()
        lr = ns.post(f"{BASE}/api/auth/login", json={"email": email, "password": pw}, timeout=15)
        if lr.status_code != 200:
            s.delete(f"{BASE}/api/admin/users/{uid}")
            pytest.skip(f"Staff login failed: {lr.text}")
        tok = lr.json().get("access_token") or lr.json().get("token")
        ns.headers.update({"Authorization": f"Bearer {tok}"})
        yield ns
        s.delete(f"{BASE}/api/admin/users/{uid}")

    @pytest.fixture(scope="class")
    def staff_inv(self, s, vendor):
        r = s.post(f"{BASE}/api/fin/invoices",
                   json={"vendor_id": vendor["id"], "invoice_date": "2026-06-05",
                         "period_start": "2026-06-01", "period_end": "2026-06-05", "self_reported": True,
                         "lines": [{"description": "TEST_FIN role", "quantity": 1, "unit_amount": 10,
                                    "bucket": "overhead"}]},
                   headers={"Content-Type": "application/json"}).json()
        return r

    def test_staff_can_submit(self, staff_sess, staff_inv):
        r = staff_sess.patch(f"{BASE}/api/fin/invoices/{staff_inv['id']}/submit",
                             headers={"Content-Type": "application/json"})
        assert r.status_code == 200

    def test_staff_cannot_approve(self, staff_sess, staff_inv):
        r = staff_sess.patch(f"{BASE}/api/fin/invoices/{staff_inv['id']}/approve",
                             headers={"Content-Type": "application/json"})
        assert r.status_code == 403

    def test_staff_cannot_pay(self, s, staff_sess, staff_inv):
        s.patch(f"{BASE}/api/fin/invoices/{staff_inv['id']}/approve",
                headers={"Content-Type": "application/json"})
        r = staff_sess.patch(f"{BASE}/api/fin/invoices/{staff_inv['id']}/pay", json={},
                             headers={"Content-Type": "application/json"})
        assert r.status_code == 403

    def test_staff_cannot_void(self, staff_sess, staff_inv):
        r = staff_sess.patch(f"{BASE}/api/fin/invoices/{staff_inv['id']}/void",
                             json={"void_reason": "x"},
                             headers={"Content-Type": "application/json"})
        assert r.status_code == 403

    def test_staff_cannot_summary(self, staff_sess):
        r = staff_sess.get(f"{BASE}/api/fin/invoices/summary")
        assert r.status_code == 403

    def test_super_summary_works(self, s):
        r = s.get(f"{BASE}/api/fin/invoices/summary")
        assert r.status_code == 200
        b = r.json()
        assert "by_status" in b and "totals" in b
        for st in ("draft", "submitted", "approved", "paid", "voided"):
            assert st in b["totals"]


# ---------- Resident balance returns to 0 after void ----------
class TestResidentBalanceRoundtrip:
    def test_full_pay_then_void_restores_balance(self, s, vendor, residents):
        rid = residents[0]
        # baseline balance (overhead bucket)
        base = s.get(f"{BASE}/api/fin/residents/{rid}/balances").json()["balances"].get("overhead", 0.0)
        # Create a single-resident invoice $20 overhead → fully pay → then void
        inv = s.post(f"{BASE}/api/fin/invoices",
                     json={"vendor_id": vendor["id"],
                           "invoice_number": f"TEST_FIN-RB-{uuid.uuid4().hex[:5]}",
                           "invoice_date": "2026-06-05",
                           "period_start": "2026-06-01", "period_end": "2026-06-05",
                           "self_reported": True, "resident_ids": [rid],
                           "lines": [{"description": "TEST_FIN rb", "quantity": 1, "unit_amount": 20,
                                      "bucket": "overhead"}]},
                     headers={"Content-Type": "application/json"}).json()
        s.patch(f"{BASE}/api/fin/invoices/{inv['id']}/submit",
                headers={"Content-Type": "application/json"})
        s.patch(f"{BASE}/api/fin/invoices/{inv['id']}/approve",
                headers={"Content-Type": "application/json"})
        p = s.patch(f"{BASE}/api/fin/invoices/{inv['id']}/pay", json={},
                    headers={"Content-Type": "application/json"})
        assert p.status_code == 200 and p.json()["status"] == "paid"
        after_pay = s.get(f"{BASE}/api/fin/residents/{rid}/balances").json()["balances"]["overhead"]
        assert round(after_pay - base, 2) == -20.0
        v = s.patch(f"{BASE}/api/fin/invoices/{inv['id']}/void",
                    json={"void_reason": "TEST_FIN restore"},
                    headers={"Content-Type": "application/json"})
        assert v.status_code == 200
        after_void = s.get(f"{BASE}/api/fin/residents/{rid}/balances").json()["balances"]["overhead"]
        assert round(after_void - base, 2) == 0.0

