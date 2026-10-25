# Finance Report: vendor invoice <-> employer paycheck matching, pay status on rent/CM cards, waiting excluded (iteration 223)
import os
import pytest
import requests

BASE_URL = os.environ.get("REACT_APP_BACKEND_URL").rstrip("/")
API = f"{BASE_URL}/api/fin"


def _token(ident, pin):
    r = requests.post(f"{BASE_URL}/api/auth/sign-in", json={"identifier": ident, "pin": pin}, timeout=30)
    assert r.status_code == 200, r.text
    d = r.json()
    return d.get("token") or d.get("access_token")


@pytest.fixture(scope="module")
def sa():
    s = requests.Session()
    s.headers["Authorization"] = f"Bearer {_token('qa.sa@theexchangealliance.org', '246810')}"
    return s


@pytest.fixture(scope="module")
def partner():
    s = requests.Session()
    s.headers["Authorization"] = f"Bearer {_token('qa.partner@theexchangealliance.org', '123456')}"
    return s


def _rows(sa, cat, part, month="2026-10"):
    r = sa.get(f"{API}/flow/category/{cat}", params={"month": month}, timeout=90)
    assert r.status_code == 200, r.text
    return [x for x in r.json()["transactions"] if x.get("part") == part]


def _live(rows):
    return [x for x in rows if not x.get("voided") and not x.get("void_of")]


# Invoice-match endpoint
class TestInvoiceMatch:
    def test_run_idempotent(self, sa):
        r = sa.post(f"{API}/flow/invoice-match", json={}, timeout=90)
        assert r.status_code == 200, r.text
        d = r.json()
        print("run1", d["linked"], d["total_linked"], len(d["review"]))
        assert d["total_linked"] == 127
        assert d["linked"] == 0
        r2 = sa.post(f"{API}/flow/invoice-match", json={}, timeout=90).json()
        assert r2["linked"] == 0 and r2["total_linked"] == 127
        assert len(r2["review"]) == 9

    def test_review_shape(self, sa):
        d = sa.post(f"{API}/flow/invoice-match", json={}, timeout=90).json()
        for it in d["review"]:
            for k in ("resident", "employer", "gross", "pay_period_end", "candidates", "paycheck_id"):
                assert k in it
            assert len(it["candidates"]) >= 2
            for c in it["candidates"]:
                assert c["invoice_number"] and c["status"]
                assert abs(c["days_apart"]) <= 7
            assert "self" not in it["employer"].lower() and "resident portal" not in it["employer"].lower()

    def test_partner_forbidden(self, partner):
        r = partner.post(f"{API}/flow/invoice-match", json={}, timeout=30)
        assert r.status_code == 403, r.text

    def test_unauth(self):
        r = requests.post(f"{API}/flow/invoice-match", json={}, timeout=30)
        assert r.status_code in (401, 403)


# Pay status on rent/CM cards
class TestPayStatus:
    def test_oct_rent_waiting(self, sa):
        rows = _live(_rows(sa, "accounts", "rent"))
        waiting = [x for x in rows if x.get("pay_status") == "waiting" and x["direction"] == "credit"]
        print("waiting", [(x["resident_name"], x["amount"], x["pay_status_label"]) for x in waiting])
        assert len(waiting) == 6
        assert round(sum(x["amount"] for x in waiting), 2) == 1012.25
        for x in waiting:
            assert x["pay_status_label"].startswith("Invoice #") and "waiting · approved" in x["pay_status_label"]
        total = sum(x["amount"] for x in rows if x["direction"] == "credit")
        incl = round(total - sum(x["amount"] for x in waiting), 2)
        print("total all", round(total, 2), "excl", incl)
        assert round(total, 2) == 12515.87
        assert incl == 11503.62

    def test_pay_status_values(self, sa):
        rows = _rows(sa, "accounts", "rent")
        for x in rows:
            assert x.get("pay_status") in ("paid", "waiting", None)
            if x.get("pay_status"):
                assert x.get("pay_status_label")

    def test_oct_cm_waiting(self, sa):
        rows = _live(_rows(sa, "fees", "cm"))
        waiting = [x for x in rows if x.get("pay_status") == "waiting" and x["direction"] == "credit"]
        print("cm waiting", [(x["resident_name"], x["amount"], x["pay_status_label"]) for x in waiting])
        assert round(sum(x["amount"] for x in waiting), 2) == 750.0

    def test_sept_invoice_paid(self, sa):
        rows = _rows(sa, "accounts", "rent", "2026-09")
        paid = [x for x in rows if x.get("pay_status") == "paid" and (x.get("pay_status_label") or "").startswith("Invoice #")]
        print("sept invoice paid", len(paid), paid[:1] and paid[0]["pay_status_label"])
        assert paid
        assert all(x["pay_status_label"].endswith(" paid") for x in paid)


# Source check ledger excludes waiting
class TestSourceCheck:
    def test_ledger_excludes_waiting(self, sa):
        r = sa.get(f"{API}/flow/source-check", params={"tab": "rent", "month": "2026-10"}, timeout=120)
        assert r.status_code == 200, r.text
        led = r.json()["numbers"]["ledger"]
        print("ledger", led["amount"], led.get("waiting"))
        assert led["amount"] == 11503.62
        assert led["waiting"] == 1012.25

    def test_cm_ledger_waiting(self, sa):
        r = sa.get(f"{API}/flow/source-check", params={"tab": "cm", "month": "2026-10"}, timeout=120)
        assert r.status_code == 200, r.text
        led = r.json()["numbers"]["ledger"]
        print("cm ledger", led["amount"], led.get("waiting"))
        assert led["waiting"] == 750.0
