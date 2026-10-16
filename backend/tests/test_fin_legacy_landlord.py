"""Legacy landlord/vendor/invoice import (iteration 81): vendors, invoices, read-only guards, landlord history, balances."""
import os
import re

import pytest
import requests

BASE_URL = os.environ["REACT_APP_BACKEND_URL"].rstrip("/")
ADMIN = {"email": "qa.sa@theexchangealliance.org", "password": "QaSuper2026!x"}
LANDLORD = "Kingston Plantation / Hilton Myrtle Beach Resort"
RID = "83712329-d7ad-4e64-be95-c88ffc8380ee"


@pytest.fixture(scope="module")
def h():
    r = requests.post(f"{BASE_URL}/api/auth/login", json=ADMIN, timeout=30)
    assert r.status_code == 200, r.text
    return {"Authorization": f"Bearer {r.json()['token']}"}


@pytest.fixture(scope="module")
def vendors(h):
    r = requests.get(f"{BASE_URL}/api/fin/vendors", headers=h, timeout=30)
    assert r.status_code == 200
    return r.json()["vendors"]


@pytest.fixture(scope="module")
def invoices(h):
    r = requests.get(f"{BASE_URL}/api/fin/invoices", headers=h, timeout=60)
    assert r.status_code == 200
    return r.json()["invoices"]


@pytest.fixture(scope="module")
def landlord(vendors):
    ll = [v for v in vendors if v["name"] == LANDLORD]
    assert len(ll) == 1
    return ll[0]


# --- Vendors ---
class TestVendors:
    def test_count_and_no_test_vendors(self, vendors):
        assert len(vendors) == 47
        assert all(v.get("legacy_import") for v in vendors), [v["name"] for v in vendors if not v.get("legacy_import")]
        assert not [v for v in vendors if re.search(r"test", v["name"], re.I)]

    def test_landlord_single(self, vendors, landlord):
        assert landlord["type"] == "landlord"
        assert sum(1 for v in vendors if v["type"] == "landlord") == 1

    def test_landlord_history(self, h, landlord):
        r = requests.get(f"{BASE_URL}/api/fin/vendors/{landlord['id']}/landlord-history", headers=h, timeout=30)
        assert r.status_code == 200
        d = r.json()
        assert len(d["escrow"]) == 198
        assert d["escrow_in"] == 29221.06
        assert d["escrow_out"] == 24471.06
        assert d["escrow_balance"] == 4750.00
        assert d["escrow"][0]["balance_after"] == 4750.00  # newest first
        dates = [e["occurred_at"] for e in d["escrow"]]
        assert dates == sorted(dates, reverse=True)
        assert len(d["reimbursables"]) == 7
        assert d["reimbursable_total"] == 1497.00
        assert "_id" not in d["escrow"][0]

    def test_landlord_history_404(self, h):
        r = requests.get(f"{BASE_URL}/api/fin/vendors/nope/landlord-history", headers=h, timeout=30)
        assert r.status_code == 404

    def test_landlord_history_unauth(self, landlord):
        r = requests.get(f"{BASE_URL}/api/fin/vendors/{landlord['id']}/landlord-history", timeout=30)
        assert r.status_code in (401, 403)


# --- Invoices ---
class TestInvoices:
    def test_counts(self, invoices):
        assert len(invoices) == 132
        assert all(i.get("legacy_import") for i in invoices)
        assert not [i for i in invoices if (i.get("invoice_number") or "").startswith("INV-2026")]
        flows = {}
        for i in invoices:
            flows[i.get("flow")] = flows.get(i.get("flow"), 0) + 1
        assert flows.get("receivable") == 127, flows
        assert sum(v for k, v in flows.items() if k != "receivable") == 5, flows

    def test_line_totals_sum(self, h, invoices):
        bad = []
        for inv in invoices[::7]:
            d = requests.get(f"{BASE_URL}/api/fin/invoices/{inv['id']}", headers=h, timeout=30).json()
            s = round(sum(x["line_total"] for x in d["lines"]), 2)
            if abs(s - d["total_amount"]) > 0.01:
                bad.append((d["invoice_number"], s, d["total_amount"]))
        assert not bad, bad

    def test_rent_june_2026(self, h, invoices, landlord):
        rent = [i for i in invoices if i["vendor_id"] == landlord["id"] and i["flow"] == "payable"]
        assert len(rent) == 5
        june = [i for i in rent if abs(i["total_amount"] - 395) < 0.01]
        assert june, [(i["invoice_number"], i["total_amount"]) for i in rent]
        d = requests.get(f"{BASE_URL}/api/fin/invoices/{june[0]['id']}", headers=h, timeout=30).json()
        totals = sorted(x["line_total"] for x in d["lines"])
        assert any(t < 0 for t in totals), totals
        assert round(sum(t for t in totals if t > 0), 2) == 525 and -130 in totals, totals

    @pytest.mark.parametrize("action", ["pay", "void", "approve", "submit"])
    def test_read_only_actions(self, h, invoices, action):
        iid = invoices[0]["id"]
        body = {"void_reason": "x"} if action == "void" else {}
        r = requests.patch(f"{BASE_URL}/api/fin/invoices/{iid}/{action}", headers=h, json=body, timeout=30)
        assert r.status_code == 409, (r.status_code, r.text)

    def test_read_only_pending_pay(self, h, invoices):
        pend = [i for i in invoices if i["status"] != "paid"]
        if not pend:
            pytest.skip("no pending invoices")
        r = requests.patch(f"{BASE_URL}/api/fin/invoices/{pend[0]['id']}/pay", headers=h, json={}, timeout=30)
        assert r.status_code == 409

    def test_add_line_blocked(self, h, invoices):
        r = requests.post(f"{BASE_URL}/api/fin/invoices/{invoices[0]['id']}/lines", headers=h,
                          json={"description": "x", "quantity": 1, "unit_amount": 1, "bucket": "overhead"}, timeout=30)
        assert r.status_code == 409

    def test_upload_blocked(self, h, invoices):
        r = requests.post(f"{BASE_URL}/api/fin/invoices/{invoices[0]['id']}/document", headers=h,
                          files={"file": ("x.pdf", b"%PDF-1.4 test", "application/pdf")}, timeout=30)
        assert r.status_code == 409

    def test_document_pdf(self, h, invoices):
        with_doc = [i for i in invoices if i.get("document_url")]
        assert len(with_doc) >= 1
        print(f"invoices with document: {len(with_doc)}/{len(invoices)}")
        for inv in with_doc[:3]:
            r = requests.get(f"{BASE_URL}/api/fin/invoices/{inv['id']}/document", headers=h, timeout=60)
            assert r.status_code == 200
            assert r.headers["content-type"].startswith("application/pdf")
            assert r.content[:4] == b"%PDF"

    def test_no_document_path_leak(self, invoices):
        assert all("document_path" not in i for i in invoices)


# --- Resident balances unchanged ---
class TestBalances:
    def test_balances(self, h):
        r = requests.get(f"{BASE_URL}/api/fin/residents/{RID}/balances", headers=h, timeout=30)
        assert r.status_code == 200
        d = r.json()
        print(d)
        b = d.get("balances", d)
        get = lambda k: b[k] if not isinstance(b[k], dict) else b[k].get("balance", b[k].get("amount"))  # noqa: E731
        assert round(get("escrow"), 2) == 165.63
        assert round(get("checking"), 2) == 225
        assert round(get("savings"), 2) == 46.88
        assert round(get("loan"), 2) == -20
