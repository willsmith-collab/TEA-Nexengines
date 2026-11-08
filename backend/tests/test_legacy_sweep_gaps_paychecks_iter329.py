# Iteration 329: Old-portal sweep — Missing Week Alerts (gaps) + Old-Portal Paycheck Sweep/import
import os
import pytest
import requests
from pymongo import MongoClient
from dotenv import load_dotenv

load_dotenv("/app/backend/.env")
BASE_URL = os.environ.get("REACT_APP_BACKEND_URL").rstrip("/")
DB = MongoClient(os.environ.get("MONGO_URL"))[os.environ.get("DB_NAME")]
T = 200
PC_COLL = "resident_financial_literacy.paychecks"
PICK_NAME = "Davon Belle"  # small (100.00) paycheck, split sums to gross


def _sign(i, p):
    r = requests.post(f"{BASE_URL}/api/auth/sign-in", json={"identifier": i, "pin": p}, timeout=30)
    if r.status_code != 200:
        pytest.skip(f"sign-in failed for {i}: {r.status_code}")
    return {"Authorization": f"Bearer {r.json()['token']}"}


@pytest.fixture(scope="module")
def sa():
    return _sign("qa.sa@theexchangealliance.org", "246810")


@pytest.fixture(scope="module")
def staff():
    return _sign("test.t1sweep329@theexchangealliance.org", "975310")


@pytest.fixture(scope="module")
def pc_sweep(sa):
    r = requests.get(f"{BASE_URL}/api/fin/legacy-sweep/paychecks", headers=sa, timeout=T)
    assert r.status_code == 200, r.text
    return r.json()


# --- Missing Week Alerts (gaps) ---
class TestGaps:
    def test_sweep_has_gaps_shape(self, sa):
        d = requests.get(f"{BASE_URL}/api/fin/legacy-sweep", headers=sa, timeout=T).json()
        assert isinstance(d["old_total"], int) and isinstance(d["missing"], list)
        assert isinstance(d["gaps"], list) and d["gaps"]
        from datetime import date, timedelta
        for g in d["gaps"]:
            assert set(g) >= {"vendor_id", "vendor_name", "week_start", "week_end", "on_old_site"}
            ws = date.fromisoformat(g["week_start"])
            assert ws.weekday() == 6, f"week_start not Sunday: {g}"
            assert date.fromisoformat(g["week_end"]) == ws + timedelta(days=6)
            assert ws <= date(2026, 11, 1)

    def test_non_sa_403(self, staff):
        assert requests.get(f"{BASE_URL}/api/fin/legacy-sweep", headers=staff, timeout=T).status_code == 403
        r = requests.post(f"{BASE_URL}/api/fin/legacy-sweep/gaps/dismiss", headers=staff, json={"vendor_id": "x", "week": "2026-01-04"}, timeout=30)
        assert r.status_code == 403

    def test_dismiss_hides_gap_then_cleanup(self, sa):
        d = requests.get(f"{BASE_URL}/api/fin/legacy-sweep", headers=sa, timeout=T).json()
        g = d["gaps"][-1]
        key = {"vendor_id": g["vendor_id"], "week": g["week_start"]}
        assert DB.fin_invoice_gap_dismissals.count_documents(key) == 0
        try:
            r = requests.post(f"{BASE_URL}/api/fin/legacy-sweep/gaps/dismiss", headers=sa, json={**key, "note": "TEST_ no work"}, timeout=30)
            assert r.status_code == 200 and r.json() == {"ok": True}
            doc = DB.fin_invoice_gap_dismissals.find_one(key)
            assert doc and doc["note"] == "TEST_ no work"
            d2 = requests.get(f"{BASE_URL}/api/fin/legacy-sweep", headers=sa, timeout=T).json()
            assert not any(x["vendor_id"] == g["vendor_id"] and x["week_start"] == g["week_start"] for x in d2["gaps"])
            assert len(d2["gaps"]) == len(d["gaps"]) - 1
        finally:
            DB.fin_invoice_gap_dismissals.delete_one({**key, "note": "TEST_ no work"})


# --- Old-portal paycheck sweep ---
class TestPaycheckSweep:
    def test_counts(self, pc_sweep):
        d = pc_sweep
        assert d["old_total"] == 494 and d["deleted_on_old"] == 167 and d["imported"] == 315
        assert len(d["missing"]) == 16
        assert sum(1 for x in d["missing"] if x["already_here"]) == 1
        here = [x for x in d["missing"] if x["already_here"]][0]
        assert here["resident_name"] == "Charisse Farris"
        assert sum(1 for x in d["missing"] if x["resident_name"] is None) == 2
        assert d["really_missing"] == 13

    def test_row_shape(self, pc_sweep):
        for x in pc_sweep["missing"]:
            assert set(x) >= {"id", "resident_id", "resident_name", "week", "gross", "employer", "kind", "split", "on_invoice", "already_here"}

    def test_split_sums_to_gross(self, pc_sweep):
        bad = [(x["resident_name"], x["week"], x["gross"], round(sum(x["split"].values()), 2))
               for x in pc_sweep["missing"] if abs(sum(x["split"].values()) - x["gross"]) > 0.005]
        assert not bad, f"split != gross: {bad}"

    def test_non_sa_403(self, staff):
        assert requests.get(f"{BASE_URL}/api/fin/legacy-sweep/paychecks", headers=staff, timeout=T).status_code == 403
        assert requests.post(f"{BASE_URL}/api/fin/legacy-sweep/paychecks/import", headers=staff, json={"ids": ["x"]}, timeout=T).status_code == 403

    def test_unknown_resident_409(self, sa, pc_sweep):
        x = next(x for x in pc_sweep["missing"] if x["resident_name"] is None)
        r = requests.post(f"{BASE_URL}/api/fin/legacy-sweep/paychecks/import", headers=sa, json={"ids": [x["id"]]}, timeout=T)
        assert r.status_code == 409 and "resident" in r.json()["detail"]
        assert DB.fin_paychecks.count_documents({"legacy.source_id": x["id"]}) == 0

    def test_bogus_id_409(self, sa):
        r = requests.post(f"{BASE_URL}/api/fin/legacy-sweep/paychecks/import", headers=sa, json={"ids": ["TEST_nope"]}, timeout=T)
        assert r.status_code == 409

    def test_import_verify_delete(self, sa, pc_sweep):
        x = next(x for x in pc_sweep["missing"] if x["resident_name"] == PICK_NAME and not x["already_here"])
        pid = None
        try:
            r = requests.post(f"{BASE_URL}/api/fin/legacy-sweep/paychecks/import", headers=sa, json={"ids": [x["id"]]}, timeout=T)
            assert r.status_code == 200, r.text
            assert r.json()["imported"] == [x["week"][:10]]
            doc = DB.fin_paychecks.find_one({"legacy.source_id": x["id"]}, {"_id": 0})
            pid = doc["id"]
            print("imported pid", pid)
            assert doc["status"] == "pending_verification"
            assert doc["legacy"]["collection"] == PC_COLL
            assert doc["for_week"] == x["week"][:10] and doc["pay_period_end"] == x["week"][:10]
            assert doc["resident_id"] == x["resident_id"]
            assert abs(sum(doc["split"].values()) - doc["gross_amount"]) < 0.005
            # visible via API
            lst = requests.get(f"{BASE_URL}/api/fin/paychecks", headers=sa, params={"resident_id": x["resident_id"]}, timeout=60).json()
            assert any(p["id"] == pid for p in lst["paychecks"])
            # sweep no longer lists it; re-import 409
            d2 = requests.get(f"{BASE_URL}/api/fin/legacy-sweep/paychecks", headers=sa, timeout=T).json()
            assert not any(m["id"] == x["id"] for m in d2["missing"]) and d2["imported"] == 316
            r2 = requests.post(f"{BASE_URL}/api/fin/legacy-sweep/paychecks/import", headers=sa, json={"ids": [x["id"]]}, timeout=T)
            assert r2.status_code == 409
            # approve (historical correction: no bank/petty cash)
            v = requests.patch(f"{BASE_URL}/api/fin/paychecks/{pid}/verify", headers=sa, json={"note": "TEST_ legacy sweep approve", "no_cash": True}, timeout=60)
            print("verify", v.status_code, v.text[:300])
            assert v.status_code == 200, v.text
            assert DB.fin_paychecks.find_one({"id": pid})["status"] == "verified"
        finally:
            if pid:
                dr = requests.post(f"{BASE_URL}/api/fin/paychecks/{pid}/delete", headers=sa, json={"notes": "TEST_ cleanup legacy sweep test"}, timeout=60)
                print("delete", dr.status_code, dr.text[:200])
                n = DB.fin_transactions.delete_many({"reference_id": pid}).deleted_count
                print("ledger rows removed", n)
            DB.fin_paychecks.delete_many({"legacy.source_id": x["id"], "legacy.collection": PC_COLL})
            d3 = requests.get(f"{BASE_URL}/api/fin/legacy-sweep/paychecks", headers=sa, timeout=T).json()
            assert any(m["id"] == x["id"] for m in d3["missing"])
