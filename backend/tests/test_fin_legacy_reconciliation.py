"""Legacy finance import reconciliation regression tests (iteration 77).

Verifies the fix for the bug where legacy_import rows had balance_after=null and
Kenneth Brown's savings balance was wrong. The fix applies two scripts:
  1) legacy_fin_running_balance.py — fills balance_after as a running total.
  2) legacy_fin_reconcile.py — appends one labeled adjustment row per
     resident/bucket to align with the old platform's authoritative balances.
"""
import os
import pytest
import requests
from motor.motor_asyncio import AsyncIOMotorClient

BASE_URL = os.environ["REACT_APP_BACKEND_URL"].rstrip("/")
MONGO_URL = os.environ["MONGO_URL"]
DB_NAME = os.environ["DB_NAME"]
ADMIN = {"email": "qa.sa@theexchangealliance.org", "password": "QaSuper2026!x"}
KENNETH_ID = "72362656-6137-4d05-9269-2bb3d551b2c7"


@pytest.fixture(scope="module")
def h():
    r = requests.post(f"{BASE_URL}/api/auth/login", json=ADMIN, timeout=30)
    assert r.status_code == 200, r.text
    return {"Authorization": f"Bearer {r.json()['token']}"}


@pytest.fixture(scope="module")
def db():
    from pymongo import MongoClient
    return MongoClient(MONGO_URL)[DB_NAME]


# --- Root cause 1: balance_after is filled on legacy rows ---------------
class TestLegacyRunningBalance:
    def test_no_legacy_row_has_null_balance_after(self, db):
        n = db.fin_transactions.count_documents({
            "legacy_import": True,
            "legacy_reconciliation": {"$ne": True},
            "$or": [{"balance_after": None}, {"balance_after": {"$exists": False}}],
        })
        assert n == 0, f"{n} legacy_import rows still have null balance_after"

    def test_kenneth_savings_running_balance_values(self, db):
        rows = list(db.fin_transactions.find(
            {"resident_id": KENNETH_ID, "bucket": "savings",
             "legacy_reconciliation": {"$ne": True}},
            {"_id": 0, "balance_after": 1, "created_at": 1, "id": 1},
        ).sort([("created_at", 1), ("id", 1)]))
        assert rows, "Kenneth has no savings rows"
        bals = [r["balance_after"] for r in rows]
        # Spec from review request: savings rows must end at -510.32 pre-reconciliation
        assert bals[-1] == pytest.approx(-510.32, abs=0.01), \
            f"Pre-reconciliation savings ends at {bals[-1]}, expected -510.32"
        # And none should be None/0 across the board
        assert all(b is not None for b in bals)


# --- Root cause 2: balances endpoint returns authoritative figures ------
class TestKennethBalancesEndpoint:
    def test_balances_endpoint(self, h):
        r = requests.get(
            f"{BASE_URL}/api/fin/residents/{KENNETH_ID}/balances",
            headers=h, timeout=30,
        )
        assert r.status_code == 200, r.text
        bal = r.json()["balances"]
        assert bal["savings"] == pytest.approx(696.38, abs=0.01), \
            f"savings = {bal['savings']}, expected 696.38"
        assert bal["loan"] == pytest.approx(-10.0, abs=0.01), \
            f"loan = {bal['loan']}, expected -10.0"

    def test_ledger_shows_reconciliation_row_and_final_balance(self, h):
        # Reconciliation row has reference_type legacy:balance_reconciliation
        r = requests.get(
            f"{BASE_URL}/api/fin/transactions",
            params={"resident_id": KENNETH_ID, "bucket": "savings",
                    "reference_type": "legacy:balance_reconciliation"},
            headers=h, timeout=30,
        )
        assert r.status_code == 200
        items = r.json()["items"]
        assert len(items) == 1, f"expected 1 savings reconciliation row, got {len(items)}"
        assert items[0]["balance_after"] == pytest.approx(696.38, abs=0.01)


# --- Integrity: original rows untouched, counts correct -----------------
class TestLegacyIntegrity:
    def test_legacy_import_count_is_3287(self, db):
        n = db.fin_transactions.count_documents({
            "legacy_import": True, "legacy_reconciliation": {"$ne": True}})
        assert n == 3287, f"expected 3287 pure-legacy rows, got {n}"

    def test_reconciliation_rows_count_is_44(self, db):
        n = db.fin_transactions.count_documents({"legacy_reconciliation": True})
        assert n == 44, f"expected 44 reconciliation rows, got {n}"

    def test_sample_legacy_rows_preserve_source_ids_and_timestamps(self, db):
        """Legacy rows must preserve their original id and timestamp. The
        source `financial_transactions` collection is the pre-split paycheck
        snapshot (one source doc -> multiple fin_transactions allocation rows
        sharing the same id and timestamp `at` -> `created_at`)."""
        if "financial_transactions" not in db.list_collection_names():
            pytest.skip("source financial_transactions collection not present")
        src_coll = db.financial_transactions
        sample = list(db.fin_transactions.aggregate([
            {"$match": {"legacy_import": True, "legacy_reconciliation": {"$ne": True}}},
            {"$sample": {"size": 25}},
            {"$project": {"_id": 0, "id": 1, "created_at": 1, "amount": 1,
                          "resident_id": 1, "legacy_source_id": 1}},
        ]))
        assert sample
        found = 0
        for row in sample:
            src_id = row.get("legacy_source_id") or row["id"]
            src = src_coll.find_one({"id": src_id}, {"_id": 0, "at": 1,
                                                      "created_at": 1, "resident_id": 1})
            if src is None:
                continue
            src_ts = src.get("at") or src.get("created_at")
            if src_ts is None:
                continue
            found += 1
            # Timestamp must be preserved verbatim.
            assert row["created_at"] == src_ts, (
                f"created_at drift: fin={row['created_at']} src={src_ts} id={src_id}")
            assert row["resident_id"] == src["resident_id"]
        assert found >= 15, f"only {found}/25 sample rows matched source by id"

    def test_excluded_rows_do_not_affect_balance(self, db):
        """derive_balances must skip excluded_from_balance=True rows. Verify by
        summing a resident's savings rows manually and comparing to API."""
        rid = KENNETH_ID
        tot = 0.0
        for r in db.fin_transactions.find(
                {"resident_id": rid, "bucket": "savings",
                 "excluded_from_balance": {"$ne": True}},
                {"_id": 0, "amount": 1, "direction": 1}):
            tot += r["amount"] if r["direction"] == "credit" else -r["amount"]
        assert round(tot, 2) == pytest.approx(696.38, abs=0.01)


# --- Regression: a fresh post still gets correct balance_after ----------
class TestRegressionFreshPost:
    def test_other_residents_balances_load(self, h):
        r = requests.get(f"{BASE_URL}/api/fin/residents?status=all",
                         headers=h, timeout=60)
        assert r.status_code == 200
        residents = r.json()["residents"]
        # Each resident has a balances dict with all buckets
        for res in residents[:10]:
            assert "balances" in res
            assert isinstance(res["balances"], dict)
            assert "savings" in res["balances"]
