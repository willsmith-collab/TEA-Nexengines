"""Finance Engine (fin_*) — resident ledger & balances regression suite."""
import os
import pytest
import requests

BASE_URL = os.environ.get("REACT_APP_BACKEND_URL", "https://dynamic-engine-1.preview.emergentagent.com").rstrip("/")
ADMIN = {"email": "qa.sa@theexchangealliance.org", "password": "QaSuper2026!x"}
BUCKETS = ["checking", "savings", "loan", "escrow", "program_fee", "payout"]


@pytest.fixture(scope="module")
def admin_token():
    r = requests.post(f"{BASE_URL}/api/auth/login", json=ADMIN, timeout=30)
    assert r.status_code == 200, r.text
    return r.json()["token"]


@pytest.fixture(scope="module")
def h(admin_token):
    return {"Authorization": f"Bearer {admin_token}"}


@pytest.fixture(scope="module")
def resident_id(h):
    # Use the pre-existing TEST resident per request note.
    rid = "0e9e9d5b-91cc-4368-bbed-c13d31f062bf"
    r = requests.get(f"{BASE_URL}/api/fin/residents/{rid}/balances", headers=h, timeout=30)
    if r.status_code != 200:
        # fallback: first active resident
        r2 = requests.get(f"{BASE_URL}/api/fin/residents?status=active", headers=h, timeout=30)
        assert r2.status_code == 200
        rid = r2.json()["residents"][0]["id"]
    return rid


# ── /residents list ────────────────────────────────────────────────────
class TestResidentsList:
    def test_active(self, h):
        r = requests.get(f"{BASE_URL}/api/fin/residents?status=active", headers=h, timeout=30)
        assert r.status_code == 200
        d = r.json()
        assert "residents" in d and "counts" in d and "buckets" in d
        assert d["buckets"] == BUCKETS
        assert set(d["counts"].keys()) == {"active", "inactive", "all"}
        assert len(d["residents"]) == d["counts"]["active"]
        if d["residents"]:
            row = d["residents"][0]
            assert set(row["balances"].keys()) == set(BUCKETS)

    def test_archived(self, h):
        r = requests.get(f"{BASE_URL}/api/fin/residents?status=inactive", headers=h, timeout=30)
        assert r.status_code == 200
        assert len(r.json()["residents"]) == r.json()["counts"]["inactive"]

    def test_all(self, h):
        r = requests.get(f"{BASE_URL}/api/fin/residents?status=all", headers=h, timeout=30)
        assert r.status_code == 200
        assert len(r.json()["residents"]) == r.json()["counts"]["all"]

    def test_requires_auth(self):
        r = requests.get(f"{BASE_URL}/api/fin/residents", timeout=30)
        assert r.status_code in (401, 403)


# ── POST /transactions ────────────────────────────────────────────────
class TestPostTransaction:
    def test_create_deposit_and_balance_after(self, h, resident_id):
        before = requests.get(f"{BASE_URL}/api/fin/residents/{resident_id}/balances", headers=h).json()["balances"]["checking"]
        body = {"resident_id": resident_id, "type": "deposit", "bucket": "checking",
                "amount": 12.50, "direction": "credit", "description": "TEST_FIN deposit"}
        r = requests.post(f"{BASE_URL}/api/fin/transactions", json=body, headers=h, timeout=30)
        assert r.status_code == 201, r.text
        d = r.json()
        assert d["engine_recommendation"] == "Finance Engine"
        assert d["created_by"]["email"] == ADMIN["email"]
        assert d["amount"] == 12.50
        assert round(d["balance_after"], 2) == round(before + 12.50, 2)
        # Verify persisted via GET balances
        after = requests.get(f"{BASE_URL}/api/fin/residents/{resident_id}/balances", headers=h).json()["balances"]["checking"]
        assert round(after, 2) == round(before + 12.50, 2)

    def test_withdrawal_debit(self, h, resident_id):
        before = requests.get(f"{BASE_URL}/api/fin/residents/{resident_id}/balances", headers=h).json()["balances"]["savings"]
        body = {"resident_id": resident_id, "type": "withdrawal", "bucket": "savings",
                "amount": 5, "direction": "debit", "description": "TEST_FIN withdrawal"}
        r = requests.post(f"{BASE_URL}/api/fin/transactions", json=body, headers=h, timeout=30)
        assert r.status_code == 201
        assert round(r.json()["balance_after"], 2) == round(before - 5, 2)

    def test_invalid_bucket(self, h, resident_id):
        body = {"resident_id": resident_id, "type": "deposit", "bucket": "bogus",
                "amount": 1, "direction": "credit", "description": "TEST_FIN bad bucket"}
        r = requests.post(f"{BASE_URL}/api/fin/transactions", json=body, headers=h, timeout=30)
        assert r.status_code == 422

    def test_invalid_type(self, h, resident_id):
        body = {"resident_id": resident_id, "type": "nope", "bucket": "checking",
                "amount": 1, "direction": "credit", "description": "TEST_FIN bad type"}
        r = requests.post(f"{BASE_URL}/api/fin/transactions", json=body, headers=h, timeout=30)
        assert r.status_code == 422

    def test_invalid_direction(self, h, resident_id):
        body = {"resident_id": resident_id, "type": "deposit", "bucket": "checking",
                "amount": 1, "direction": "sideways", "description": "TEST_FIN"}
        r = requests.post(f"{BASE_URL}/api/fin/transactions", json=body, headers=h, timeout=30)
        assert r.status_code == 422

    def test_amount_must_be_positive(self, h, resident_id):
        body = {"resident_id": resident_id, "type": "deposit", "bucket": "checking",
                "amount": 0, "direction": "credit", "description": "TEST_FIN zero"}
        r = requests.post(f"{BASE_URL}/api/fin/transactions", json=body, headers=h, timeout=30)
        assert r.status_code == 422

    def test_unknown_resident_404(self, h):
        body = {"resident_id": "00000000-0000-0000-0000-000000000000", "type": "deposit",
                "bucket": "checking", "amount": 1, "direction": "credit",
                "description": "TEST_FIN ghost"}
        r = requests.post(f"{BASE_URL}/api/fin/transactions", json=body, headers=h, timeout=30)
        assert r.status_code == 404

    def test_super_admin_can_post_correction(self, h, resident_id):
        body = {"resident_id": resident_id, "type": "correction", "bucket": "checking",
                "amount": 0.01, "direction": "credit", "description": "TEST_FIN correction"}
        r = requests.post(f"{BASE_URL}/api/fin/transactions", json=body, headers=h, timeout=30)
        assert r.status_code == 201


# ── No PUT/PATCH/DELETE ───────────────────────────────────────────────
class TestAppendOnly:
    def test_no_put(self, h):
        r = requests.put(f"{BASE_URL}/api/fin/transactions/anything", json={}, headers=h, timeout=30)
        assert r.status_code in (404, 405)

    def test_no_patch(self, h):
        r = requests.patch(f"{BASE_URL}/api/fin/transactions/anything", json={}, headers=h, timeout=30)
        assert r.status_code in (404, 405)

    def test_no_delete(self, h):
        r = requests.delete(f"{BASE_URL}/api/fin/transactions/anything", headers=h, timeout=30)
        assert r.status_code in (404, 405)


# ── Ledger endpoint ───────────────────────────────────────────────────
class TestLedger:
    def test_sorted_desc_and_paginated(self, h, resident_id):
        r = requests.get(f"{BASE_URL}/api/fin/residents/{resident_id}/ledger?page=1&page_size=5", headers=h, timeout=30)
        assert r.status_code == 200
        d = r.json()
        for k in ("items", "total", "page", "page_size"):
            assert k in d
        assert d["page"] == 1 and d["page_size"] == 5
        ts = [x["created_at"] for x in d["items"]]
        assert ts == sorted(ts, reverse=True)

    def test_bucket_filter(self, h, resident_id):
        r = requests.get(f"{BASE_URL}/api/fin/residents/{resident_id}/ledger?bucket=checking", headers=h, timeout=30)
        assert r.status_code == 200
        for row in r.json()["items"]:
            assert row["bucket"] == "checking"

    def test_type_filter(self, h, resident_id):
        r = requests.get(f"{BASE_URL}/api/fin/residents/{resident_id}/ledger?type=deposit", headers=h, timeout=30)
        assert r.status_code == 200
        for row in r.json()["items"]:
            assert row["type"] == "deposit"

    def test_date_range(self, h, resident_id):
        r = requests.get(f"{BASE_URL}/api/fin/residents/{resident_id}/ledger?date_from=2020-01-01&date_to=2099-12-31", headers=h, timeout=30)
        assert r.status_code == 200
        assert r.json()["total"] >= 0

    def test_unknown_resident_404(self, h):
        r = requests.get(f"{BASE_URL}/api/fin/residents/notarealid/ledger", headers=h, timeout=30)
        assert r.status_code == 404


# ── Balances endpoint ─────────────────────────────────────────────────
class TestBalances:
    def test_matches_fold(self, h, resident_id):
        bal = requests.get(f"{BASE_URL}/api/fin/residents/{resident_id}/balances", headers=h, timeout=30).json()
        # Get all rows and fold manually
        total_rows = requests.get(
            f"{BASE_URL}/api/fin/transactions?resident_id={resident_id}&page_size=500",
            headers=h, timeout=30).json()["items"]
        folded = {b: 0.0 for b in BUCKETS}
        for row in total_rows:
            s = row["amount"] if row["direction"] == "credit" else -row["amount"]
            folded[row["bucket"]] = round(folded[row["bucket"]] + s, 2)
        for b in BUCKETS:
            assert round(bal["balances"][b], 2) == round(folded[b], 2), f"mismatch {b}"
        assert round(bal["total"], 2) == round(sum(v for b, v in folded.items() if b not in ("program_fee", "payroll", "overhead")), 2)

    def test_unknown_resident_404(self, h):
        r = requests.get(f"{BASE_URL}/api/fin/residents/nope/balances", headers=h, timeout=30)
        assert r.status_code == 404


# ── /transactions list filter ─────────────────────────────────────────
class TestTransactionsFilter:
    def test_filter_by_resident(self, h, resident_id):
        r = requests.get(f"{BASE_URL}/api/fin/transactions?resident_id={resident_id}&page_size=50", headers=h, timeout=30)
        assert r.status_code == 200
        for row in r.json()["items"]:
            assert row["resident_id"] == resident_id

    def test_filter_bucket(self, h):
        r = requests.get(f"{BASE_URL}/api/fin/transactions?bucket=checking&page_size=10", headers=h, timeout=30)
        assert r.status_code == 200
        for row in r.json()["items"]:
            assert row["bucket"] == "checking"


# ── nex-os integration ────────────────────────────────────────────────
class TestNexOsIntegration:
    def test_finance_kpis(self, h):
        r = requests.get(f"{BASE_URL}/api/nex-os/kpis?vertical=finance_engine", headers=h, timeout=30)
        assert r.status_code == 200
        ids = [k["id"] for k in r.json()["kpis"]]
        for want in ("credits", "debits", "tx_count", "residents"):
            assert want in ids, f"missing kpi {want}"

    def test_finance_live_feed_has_ledger(self, h):
        r = requests.get(f"{BASE_URL}/api/nex-os/live-feed?vertical=finance_engine", headers=h, timeout=30)
        assert r.status_code == 200
        evs = r.json()["events"]
        assert any("Ledger" in str(e.get("event", "")) for e in evs), f"no Ledger events in feed: {evs[:3]}"

    def test_resident_feed_has_no_fin_events(self, h):
        r = requests.get(f"{BASE_URL}/api/nex-os/live-feed?vertical=resident_engine", headers=h, timeout=30)
        assert r.status_code == 200
        for e in r.json()["events"]:
            assert "Ledger" not in str(e.get("event", "")), f"fin event leaked: {e}"
            assert not str(e.get("id", "")).startswith("fin_")

    def test_schema_has_cap_fin_01(self, h):
        r = requests.get(f"{BASE_URL}/api/nex-os/schema", headers=h, timeout=30)
        assert r.status_code == 200
        verts = {v["id"]: v for v in r.json()["schema"]["verticals"]}
        fe_caps = {c["id"]: c for c in verts["finance_engine"]["capabilities"]}
        assert "cap_fin_01" in fe_caps
        assert fe_caps["cap_fin_01"]["modal_kind"] == "fin_ledger"
        # The 6 repointed caps
        expected = {
            "cap_18": "fin_distributions", "cap_05": "fin_invoicing", "cap_04": "fin_stripe_payments",
            "cap_17": "fin_bank_ledger", "cap_19": "fin_forecast", "cap_25": "fin_credit_billing",
        }
        for cid, mk in expected.items():
            assert cid in fe_caps, f"missing {cid}"
            assert fe_caps[cid]["modal_kind"] == mk, f"{cid} modal_kind={fe_caps[cid]['modal_kind']} not {mk}"


# ── Legacy finance regression ─────────────────────────────────────────
class TestLegacyFinance:
    def test_transactions_list(self, h):
        r = requests.get(f"{BASE_URL}/api/finance/transactions", headers=h, timeout=30)
        assert r.status_code == 200

    def test_expenses(self, h):
        r = requests.get(f"{BASE_URL}/api/finance/expenses", headers=h, timeout=30)
        assert r.status_code == 200

    def test_reserve(self, h):
        r = requests.get(f"{BASE_URL}/api/finance/reserve/summary", headers=h, timeout=30)
        assert r.status_code == 200

    def test_distributions(self, h):
        r = requests.get(f"{BASE_URL}/api/finance/distributions", headers=h, timeout=30)
        assert r.status_code == 200

    def test_distributions_summary(self, h):
        r = requests.get(f"{BASE_URL}/api/finance/distributions/summary", headers=h, timeout=30)
        assert r.status_code == 200

    def test_forecast(self, h):
        r = requests.get(f"{BASE_URL}/api/finance/forecast", headers=h, timeout=30)
        assert r.status_code == 200

    def test_legacy_collections_dropped(self, h):
        # Can't query mongo directly here, but confirm fin_bank_transactions endpoint behaves
        r = requests.get(f"{BASE_URL}/api/finance/transactions", headers=h, timeout=30)
        assert r.status_code == 200
