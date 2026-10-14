"""Finance Engine Round 2 — fin_paychecks + fin_savings_requests end-to-end."""
import os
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
RID = "0e9e9d5b-91cc-4368-bbed-c13d31f062bf"  # Adam Watts
EMAIL = "qa.sa@theexchangealliance.org"
PASSWORD = "QaSuper2026!x"


@pytest.fixture(scope="module")
def s():
    sess = requests.Session()
    r = sess.post(f"{BASE}/api/auth/login", json={"email": EMAIL, "password": PASSWORD}, timeout=15)
    assert r.status_code == 200, r.text
    tok = r.json().get("access_token") or r.json().get("token")
    sess.headers.update({"Authorization": f"Bearer {tok}", "Content-Type": "application/json"})
    return sess


def _balances(s, rid=RID):
    r = s.get(f"{BASE}/api/fin/residents/{rid}/balances", timeout=15)
    assert r.status_code == 200, r.text
    return r.json()["balances"]


# ---------- Paychecks: validation ----------
class TestPaycheckValidation:
    def test_bad_source(self, s):
        r = s.post(f"{BASE}/api/fin/paychecks", json={
            "resident_id": RID, "pay_period_start": "2026-01-01", "pay_period_end": "2026-01-07",
            "gross_amount": 100, "source": "bogus", "employer": "TEST_FIN",
            "split": {"tithe": 0, "rent": 0, "case_management": 0, "savings": 0, "checking": 100},
        })
        assert r.status_code == 422

    def test_sum_mismatch(self, s):
        r = s.post(f"{BASE}/api/fin/paychecks", json={
            "resident_id": RID, "pay_period_start": "2026-01-01", "pay_period_end": "2026-01-07",
            "gross_amount": 100, "source": "employer_paycheck", "employer": "TEST_FIN",
            "split": {"tithe": 0, "rent": 0, "case_management": 0, "savings": 0, "checking": 50},
        })
        assert r.status_code == 422

    def test_bad_dates(self, s):
        r = s.post(f"{BASE}/api/fin/paychecks", json={
            "resident_id": RID, "pay_period_start": "2026-01-10", "pay_period_end": "2026-01-01",
            "gross_amount": 100, "source": "employer_paycheck",
            "split": {"tithe": 0, "rent": 0, "case_management": 0, "savings": 0, "checking": 100},
        })
        assert r.status_code == 422

    def test_zero_gross(self, s):
        r = s.post(f"{BASE}/api/fin/paychecks", json={
            "resident_id": RID, "pay_period_start": "2026-01-01", "pay_period_end": "2026-01-07",
            "gross_amount": 0, "source": "employer_paycheck",
            "split": {"tithe": 0, "rent": 0, "case_management": 0, "savings": 0, "checking": 0},
        })
        assert r.status_code == 422

    def test_unknown_resident(self, s):
        r = s.post(f"{BASE}/api/fin/paychecks", json={
            "resident_id": "no-such-rid", "pay_period_start": "2026-01-01", "pay_period_end": "2026-01-07",
            "gross_amount": 100, "source": "employer_paycheck",
            "split": {"tithe": 0, "rent": 0, "case_management": 0, "savings": 0, "checking": 100},
        })
        assert r.status_code == 404


# ---------- Paychecks: create, verify, flag, re-verify guard ----------
class TestPaycheckLifecycle:
    def test_create_pending(self, s):
        r = s.post(f"{BASE}/api/fin/paychecks", json={
            "resident_id": RID, "pay_period_start": "2026-01-01", "pay_period_end": "2026-01-07",
            "gross_amount": 1000, "source": "employer_paycheck", "employer": "TEST_FIN Employer",
            "notes": "TEST_FIN pending",
            "split": {"tithe": 100, "rent": 400, "case_management": 100, "savings": 200, "checking": 200},
        })
        assert r.status_code == 201, r.text
        d = r.json()
        assert d["status"] == "pending_verification"
        assert d["self_reported_by"]["email"] == EMAIL
        assert d["engine_recommendation"] == "Finance Engine"
        pytest.pc_id = d["id"]

    def test_get_single(self, s):
        r = s.get(f"{BASE}/api/fin/paychecks/{pytest.pc_id}")
        assert r.status_code == 200 and r.json()["id"] == pytest.pc_id

    def test_list_filters(self, s):
        r = s.get(f"{BASE}/api/fin/paychecks?resident_id={RID}&status=pending_verification")
        assert r.status_code == 200
        ids = [p["id"] for p in r.json()["paychecks"]]
        assert pytest.pc_id in ids

        r2 = s.get(f"{BASE}/api/fin/paychecks?status=bogus")
        assert r2.status_code == 422

    def test_verify_posts_ledger(self, s):
        before = _balances(s)
        r = s.patch(f"{BASE}/api/fin/paychecks/{pytest.pc_id}/verify")
        assert r.status_code == 200, r.text
        d = r.json()
        assert d["status"] == "verified"
        # 4 non-zero non-tithe splits -> 4 ledger rows
        assert len(d["ledger_txn_ids"]) == 4
        after = _balances(s)
        assert round(after["escrow"] - before["escrow"], 2) == 400.00
        assert round(after["program_fee"] - before["program_fee"], 2) == 100.00
        assert round(after["savings"] - before["savings"], 2) == 200.00
        assert round(after["checking"] - before["checking"], 2) == 200.00

        # confirm ledger rows have correct type + reference
        lr = s.get(f"{BASE}/api/fin/residents/{RID}/ledger?reference_type=fin_paychecks").json()
        all_tx = lr.get("transactions") or lr.get("items") or []
        rows = [x for x in all_tx if x["reference_id"] == pytest.pc_id]
        assert len(rows) == 4
        for row in rows:
            assert row["type"] == "paycheck_split"
            assert row["reference_type"] == "fin_paychecks"
        # no tithe row
        assert not any("tithe" in (r.get("description") or "").lower() for r in rows)

    def test_reverify_409(self, s):
        r = s.patch(f"{BASE}/api/fin/paychecks/{pytest.pc_id}/verify")
        assert r.status_code == 409

    def test_flag_verified_409(self, s):
        r = s.patch(f"{BASE}/api/fin/paychecks/{pytest.pc_id}/flag", json={"notes": "cannot flag verified"})
        assert r.status_code == 409


class TestPaycheckFlagFlow:
    def test_create_and_flag_then_verify(self, s):
        c = s.post(f"{BASE}/api/fin/paychecks", json={
            "resident_id": RID, "pay_period_start": "2026-01-08", "pay_period_end": "2026-01-14",
            "gross_amount": 500, "source": "outside_income", "employer": "TEST_FIN side gig",
            "split": {"tithe": 0, "rent": 0, "case_management": 0, "savings": 100, "checking": 400},
        })
        assert c.status_code == 201
        pid = c.json()["id"]

        # flag requires notes
        r_blank = s.patch(f"{BASE}/api/fin/paychecks/{pid}/flag", json={"notes": "   "})
        assert r_blank.status_code == 422

        r = s.patch(f"{BASE}/api/fin/paychecks/{pid}/flag", json={"notes": "TEST_FIN please clarify"})
        assert r.status_code == 200
        assert r.json()["status"] == "flagged"

        # flagged can still be verified
        v = s.patch(f"{BASE}/api/fin/paychecks/{pid}/verify")
        assert v.status_code == 200, v.text
        d = v.json()
        assert d["status"] == "verified"
        assert len(d["ledger_txn_ids"]) == 2  # savings + checking only
        lr = s.get(f"{BASE}/api/fin/residents/{RID}/ledger?reference_type=fin_paychecks").json()
        all_tx = lr.get("transactions") or lr.get("items") or []
        rows = [x for x in all_tx if x["reference_id"] == pid]
        assert len(rows) == 2
        for row in rows:
            assert row["type"] == "outside_income"


# ---------- Savings requests ----------
class TestSavingsValidation:
    def test_bad_type(self, s):
        r = s.post(f"{BASE}/api/fin/savings/requests", json={
            "resident_id": RID, "request_type": "foo", "amount": 10, "reason": "x"})
        assert r.status_code == 422

    def test_blank_reason(self, s):
        r = s.post(f"{BASE}/api/fin/savings/requests", json={
            "resident_id": RID, "request_type": "withdrawal", "amount": 10, "reason": "   "})
        assert r.status_code == 422

    def test_bad_amount(self, s):
        r = s.post(f"{BASE}/api/fin/savings/requests", json={
            "resident_id": RID, "request_type": "withdrawal", "amount": 0, "reason": "x"})
        assert r.status_code == 422

    def test_bad_resident(self, s):
        r = s.post(f"{BASE}/api/fin/savings/requests", json={
            "resident_id": "no-such", "request_type": "withdrawal", "amount": 10, "reason": "x"})
        assert r.status_code == 404

    def test_list_filter_status_422(self, s):
        r = s.get(f"{BASE}/api/fin/savings/requests?status=weird")
        assert r.status_code == 422


class TestSavingsApproveWithdrawalSufficient:
    def test_full_withdrawal(self, s):
        bb = _balances(s)
        amount = max(round(bb["savings"] * 0.25, 2), 1.00)
        # ensure savings has enough; prior tests credited +300 total so it's fine
        c = s.post(f"{BASE}/api/fin/savings/requests", json={
            "resident_id": RID, "request_type": "withdrawal", "amount": amount, "reason": "TEST_FIN groceries"})
        assert c.status_code == 201
        rid_ = c.json()["id"]
        a = s.patch(f"{BASE}/api/fin/savings/requests/{rid_}/approve",
                    json={"review_notes": "TEST_FIN ok"})
        assert a.status_code == 200, a.text
        rows = a.json()["ledger_rows"]
        assert len(rows) == 1
        assert rows[0]["type"] == "savings_withdrawal"
        assert rows[0]["bucket"] == "savings"
        assert rows[0]["direction"] == "debit"
        assert rows[0]["reference_type"] == "fin_savings_requests"
        aa = _balances(s)
        assert round(bb["savings"] - aa["savings"], 2) == amount


class TestSavingsApproveWithdrawalInsufficient:
    def test_shortfall_posts_loan(self, s):
        bb = _balances(s)
        over = round(bb["savings"] + 50.00, 2)
        c = s.post(f"{BASE}/api/fin/savings/requests", json={
            "resident_id": RID, "request_type": "withdrawal", "amount": over,
            "reason": "TEST_FIN overdraft"})
        assert c.status_code == 201
        req_id = c.json()["id"]
        a = s.patch(f"{BASE}/api/fin/savings/requests/{req_id}/approve", json={"review_notes": "TEST_FIN approve"})
        assert a.status_code == 200
        rows = a.json()["ledger_rows"]
        types = {r["type"] for r in rows}
        assert "savings_withdrawal" in types or bb["savings"] <= 0
        assert "loan_taken" in types
        loan_row = next(r for r in rows if r["type"] == "loan_taken")
        assert loan_row["bucket"] == "loan" and loan_row["direction"] == "debit"
        aa = _balances(s)
        assert aa["savings"] == 0.00
        assert round(aa["loan"] - bb["loan"], 2) == -round(over - max(bb["savings"], 0), 2)


class TestSavingsApproveTransfer:
    def test_transfer_posts_checking_credit(self, s):
        # pump savings up so there's room
        s.post(f"{BASE}/api/fin/transactions", json={
            "resident_id": RID, "type": "savings_deposit", "bucket": "savings", "amount": 50,
            "direction": "credit", "description": "TEST_FIN pump savings"})
        bb = _balances(s)
        amt = 25.00
        c = s.post(f"{BASE}/api/fin/savings/requests", json={
            "resident_id": RID, "request_type": "transfer", "amount": amt, "reason": "TEST_FIN move to checking"})
        req_id = c.json()["id"]
        a = s.patch(f"{BASE}/api/fin/savings/requests/{req_id}/approve", json={"review_notes": "ok"})
        assert a.status_code == 200
        rows = a.json()["ledger_rows"]
        assert len(rows) == 2
        d = next(r for r in rows if r["direction"] == "debit")
        cr = next(r for r in rows if r["direction"] == "credit")
        assert d["type"] == "savings_withdrawal" and d["bucket"] == "savings" and d["amount"] == amt
        assert cr["type"] == "transfer" and cr["bucket"] == "checking" and cr["amount"] == amt
        aa = _balances(s)
        assert round(aa["savings"] - bb["savings"], 2) == -amt
        assert round(aa["checking"] - bb["checking"], 2) == amt


class TestSavingsDenyAndVoid:
    def test_deny_requires_notes_and_posts_nothing(self, s):
        c = s.post(f"{BASE}/api/fin/savings/requests", json={
            "resident_id": RID, "request_type": "withdrawal", "amount": 5, "reason": "TEST_FIN deny-me"})
        req_id = c.json()["id"]
        bad = s.patch(f"{BASE}/api/fin/savings/requests/{req_id}/deny", json={"review_notes": "  "})
        assert bad.status_code == 422
        bb = _balances(s)
        ok = s.patch(f"{BASE}/api/fin/savings/requests/{req_id}/deny", json={"review_notes": "TEST_FIN no funds"})
        assert ok.status_code == 200
        assert ok.json()["status"] == "denied"
        aa = _balances(s)
        assert bb == aa
        # cannot act again
        again = s.patch(f"{BASE}/api/fin/savings/requests/{req_id}/approve", json={"review_notes": "x"})
        assert again.status_code == 409

    def test_void_super_admin_pending(self, s):
        c = s.post(f"{BASE}/api/fin/savings/requests", json={
            "resident_id": RID, "request_type": "withdrawal", "amount": 7, "reason": "TEST_FIN void-me"})
        req_id = c.json()["id"]
        bb = _balances(s)
        v = s.patch(f"{BASE}/api/fin/savings/requests/{req_id}/void", json={"review_notes": "TEST_FIN duplicate"})
        assert v.status_code == 200
        assert v.json()["status"] == "voided"
        assert _balances(s) == bb
        # cannot deny after void
        again = s.patch(f"{BASE}/api/fin/savings/requests/{req_id}/deny", json={"review_notes": "nope"})
        assert again.status_code == 409


class TestRegression:
    def test_residents_intact(self, s):
        r = s.get(f"{BASE}/api/fin/residents")
        assert r.status_code == 200
        assert "residents" in r.json()

    def test_transactions_intact(self, s):
        r = s.get(f"{BASE}/api/fin/residents/{RID}/ledger?limit=5")
        assert r.status_code == 200
        body = r.json()
        assert "transactions" in body or "items" in body
