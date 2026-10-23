# Staff Log paycheck: Line of Credit payback (split.loan) -> loan_repaid credit, owed drops, overpay 422; cleanup via records/remove
import os
import pytest
import requests

BASE_URL = os.environ.get("REACT_APP_BACKEND_URL").rstrip("/")
RID = "ab858666-bdfe-4aba-bad9-601994d201ba"
CREATED = []


@pytest.fixture(scope="module")
def sa():
    r = requests.post(f"{BASE_URL}/api/auth/sign-in", json={"identifier": "qa.sa@theexchangealliance.org", "pin": "246810"})
    if r.status_code != 200:
        pytest.skip("SA sign-in failed")
    d = r.json()
    s = requests.Session()
    s.headers["Authorization"] = f"Bearer {d.get('token') or d.get('access_token')}"
    yield s
    if CREATED:
        x = s.post(f"{BASE_URL}/api/fin/statements/records/remove", json={"kind": "paychecks", "ids": CREATED, "action": "delete", "note": "test"})
        print("cleanup", x.status_code, x.text[:200])


def _bal(s):
    return s.get(f"{BASE_URL}/api/fin/residents/{RID}/balances").json()["balances"]


def _body(gross, loan, checking):
    return {"resident_id": RID, "pay_period_start": "2026-01-01", "pay_period_end": "2026-01-14", "employer": "TEST_LoanEmp",
            "gross_amount": gross, "split": {"tithe": 0, "rent": 0, "case_management": 0, "savings": 0, "loan": loan, "checking": checking},
            "notes": "TEST_ loan split"}


class TestLoanSplit:
    def test_loan_payback_posts_and_drops_owed(self, sa):
        before = _bal(sa)
        assert -before["loan"] > 20
        r = sa.post(f"{BASE_URL}/api/fin/paychecks", json=_body(50, 20, 30))
        assert r.status_code == 201, r.text
        pc = r.json(); CREATED.append(pc["id"])
        assert pc["split"]["loan"] == 20
        v = sa.patch(f"{BASE_URL}/api/fin/paychecks/{pc['id']}/verify")
        assert v.status_code == 200 and len(v.json()["ledger_txn_ids"]) == 2
        after = _bal(sa)
        assert round(after["loan"] - before["loan"], 2) == 20
        assert round(after["checking"] - before["checking"], 2) == 30
        lst = sa.get(f"{BASE_URL}/api/fin/paychecks", params={"resident_id": RID}).json()["paychecks"]
        row = next(p for p in lst if p["id"] == pc["id"])
        assert len(row["loan_lines"]) == 1 and row["loan_lines"][0]["amount"] == 20 and row["loan_lines"][0]["direction"] == "credit"

    def test_overpay_422(self, sa):
        owed = -_bal(sa)["loan"]
        big = round(owed + 10, 2)
        r = sa.post(f"{BASE_URL}/api/fin/paychecks", json=_body(big, big, 0))
        assert r.status_code == 422, r.text
        assert "more than what's owed" in r.text

    def test_negative_loan_422(self, sa):
        r = sa.post(f"{BASE_URL}/api/fin/paychecks", json=_body(10, -5, 15))
        assert r.status_code == 422
