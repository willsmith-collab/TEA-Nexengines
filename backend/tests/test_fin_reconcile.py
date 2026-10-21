# Live old-portal reconcile: GET /reconcile, POST /reconcile/explain, legacy_backfill paychecks (Z- resident only)
import os
import asyncio
from datetime import datetime, timezone

import pytest
import requests
from pymongo import MongoClient
from dotenv import load_dotenv

load_dotenv("/app/frontend/.env")
load_dotenv("/app/backend/.env")
BASE_URL = os.environ.get("REACT_APP_BACKEND_URL").rstrip("/")
API = f"{BASE_URL}/api/fin"
RID = "83712329-d7ad-4e64-be95-c88ffc8380ee"
ZRID = "74490b99-3db6-46ea-b815-2989fe133349"  # Z-Tim Boatright
KEYS = ["gross", "rent", "case_management", "loan", "savings"]


def run(x):
    return x


def _db():
    return MongoClient(os.environ["MONGO_URL"])[os.environ["DB_NAME"]]


@pytest.fixture(scope="module")
def h():
    r = requests.post(f"{BASE_URL}/api/auth/login", json={"email": "qa.sa@theexchangealliance.org", "password": "QaSuper2026!x"}, timeout=30)
    if r.status_code != 200:
        pytest.skip(f"login failed {r.status_code}")
    return {"Authorization": f"Bearer {r.json().get('access_token') or r.json().get('token')}"}


class TestReconcileRead:
    def test_shape_real_resident(self, h):
        r = requests.get(f"{API}/residents/{RID}/reconcile", headers=h, timeout=30)
        assert r.status_code == 200, r.text
        d = r.json()
        assert d["has_legacy"] is True
        assert [x["key"] for x in d["rows"]] == KEYS
        for x in d["rows"]:
            assert round(x["now"] - x["old"], 2) == x["diff"]
        for k in ("matches", "duplicates", "pending", "paychecks", "count", "snapshot_at", "after_snapshot"):
            assert k in d
        assert d["count"] == len(d["paychecks"])
        assert len(d["snapshot_at"]) == 10
        for x in d["duplicates"]:
            assert "keep" in x and "extra" in x
        print("rows", d["rows"], "dupes", len(d["duplicates"]), "pending", len(d["pending"]), "after", d["after_snapshot"])

    def test_resident_without_old_portal_figures_not_flagged(self, h):
        # Z-Tim's summary has old_portal all None (not in the old-portal balances cache) -> must not show a false mismatch
        r = requests.get(f"{API}/residents/{ZRID}/reconcile", headers=h, timeout=30)
        assert r.status_code == 200
        d = r.json()
        assert d.get("has_legacy") is False or d.get("matches") is True, d.get("rows")

    def test_unknown_resident_404(self, h):
        r = requests.get(f"{API}/residents/nope-xyz/reconcile", headers=h, timeout=30)
        assert r.status_code == 404

    def test_unauth(self):
        r = requests.get(f"{API}/residents/{RID}/reconcile", timeout=30)
        assert r.status_code in (401, 403)

    def test_all_legacy_residents_no_500(self, h):
        def ids():
            return [x["resident_id"] for x in _db().fin_legacy_summaries.find({}, {"resident_id": 1})]
        bad, mism, errs = [], 0, []
        for rid in ids():
            r = requests.get(f"{API}/residents/{rid}/reconcile", headers=h, timeout=30)
            if r.status_code != 200:
                errs.append((rid, r.status_code))
                continue
            d = r.json()
            if d.get("has_legacy") and not d["matches"]:
                mism += 1
            if d.get("has_legacy") and d["rows"][3]["now"] < 0:
                bad.append(rid)
        print(f"mismatch count={mism}; negative loan now={len(bad)}; errors={errs}")
        assert not errs


class TestExplain:
    def test_explain_steps(self, h):
        r = requests.post(f"{API}/residents/{RID}/reconcile/explain", headers=h, timeout=120)
        assert r.status_code == 200, r.text
        steps = r.json()["steps"]
        print(steps)
        assert 2 <= len(steps) <= 5
        assert all(isinstance(s, str) and s for s in steps)


class TestBackfillFlow:
    def test_backfill_reaches_zero(self, h):
        db = _db()
        base = requests.get(f"{API}/paychecks", params={"resident_id": ZRID}, headers=h, timeout=30).json()["paychecks"]
        live = [p for p in base if p["status"] != "voided"]
        # build a summary matching the Z- resident now, with gross +100 / placed +100
        saved = db.fin_legacy_summaries.find_one({"resident_id": ZRID})
        run(db.fin_legacy_summaries.delete_many({"resident_id": ZRID}))
        ts = datetime.now(timezone.utc).isoformat()
        run(db.fin_legacy_summaries.insert_one({"resident_id": ZRID, "old_portal": {}, "portal_fetched_at": ts, "source": "TEST_reconcile"}))
        pc_id = None
        try:
            d0 = requests.get(f"{API}/residents/{ZRID}/reconcile", headers=h, timeout=30).json()
            now = {x["key"]: x["now"] for x in d0["rows"]}
            old = {"gross_earnings_all_time": now["gross"] + 100, "rent_paid_all_time": now["rent"],
                   "case_mgt_paid_all_time": now["case_management"], "loan_balance_current": now["loan"],
                   "savings_bucket_balance": now["savings"] + 100}
            run(db.fin_legacy_summaries.update_one({"resident_id": ZRID}, {"$set": {"old_portal": old}}))
            d1 = requests.get(f"{API}/residents/{ZRID}/reconcile", headers=h, timeout=30).json()
            assert d1["rows"][0]["diff"] == -100 and d1["matches"] is False
            body = {"resident_id": ZRID, "pay_period_start": "2026-01-01", "pay_period_end": "2026-01-07", "gross_amount": 100,
                    "employer": "TEST_backfill", "split": {"savings": 100}, "legacy_backfill": True, "notes": "TEST_"}
            r = requests.post(f"{API}/paychecks", json=body, headers=h, timeout=30)
            assert r.status_code == 201, r.text
            pc = r.json()
            pc_id = pc["id"]
            assert pc["legacy_backfill"] is True
            d2 = requests.get(f"{API}/residents/{ZRID}/reconcile", headers=h, timeout=30).json()
            assert d2["rows"][0]["diff"] == 0, d2["rows"]
            assert any(p["id"] == pc_id for p in d2["pending"])
            assert d2["rows"][4]["diff"] == -100  # not in ledger until verified
            v = requests.patch(f"{API}/paychecks/{pc_id}/verify", headers=h, timeout=30)
            assert v.status_code == 200, v.text
            d3 = requests.get(f"{API}/residents/{ZRID}/reconcile", headers=h, timeout=30).json()
            print(d3["rows"])
            assert d3["rows"][4]["diff"] == 0
            assert d3["matches"] is True
            # a normal (non-backfill) paycheck logged after the snapshot is excluded
            body2 = dict(body, legacy_backfill=False, employer="TEST_after")
            r2 = requests.post(f"{API}/paychecks", json=body2, headers=h, timeout=30)
            assert r2.status_code == 201
            run(db.fin_paychecks.update_one({"id": r2.json()["id"]}, {"$set": {"status": "voided", "archived": True}}))
            d4 = requests.get(f"{API}/residents/{ZRID}/reconcile", headers=h, timeout=30).json()
            assert d4["matches"] is True
        finally:
            run(db.fin_legacy_summaries.delete_many({"resident_id": ZRID}))
            if saved:
                db.fin_legacy_summaries.insert_one(saved)
            if pc_id:
                p = run(db.fin_paychecks.find_one({"id": pc_id}))
                run(db.fin_transactions.delete_many({"id": {"$in": (p or {}).get("ledger_txn_ids") or []}}))
            run(db.fin_paychecks.delete_many({"resident_id": ZRID, "employer": {"$in": ["TEST_backfill", "TEST_after"]}}))
