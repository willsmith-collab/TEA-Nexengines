"""Finance Engine Round 3 — fin_penalties end-to-end."""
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


def _ledger_for_ref(s, pid, rid=RID):
    r = s.get(f"{BASE}/api/fin/residents/{rid}/ledger?reference_type=fin_penalties&limit=5000", timeout=15)
    assert r.status_code == 200, r.text
    body = r.json()
    all_tx = body.get("transactions") or body.get("items") or []
    return [x for x in all_tx if x.get("reference_id") == pid]


# ---------- Validation ----------
class TestPenaltyValidation:
    def test_bad_type(self, s):
        r = s.post(f"{BASE}/api/fin/penalties", json={
            "resident_id": RID, "penalty_type": "bogus", "amount": 10, "reason": "TEST_FIN"})
        assert r.status_code == 422

    def test_zero_amount(self, s):
        r = s.post(f"{BASE}/api/fin/penalties", json={
            "resident_id": RID, "penalty_type": "demerit", "amount": 0, "reason": "TEST_FIN"})
        assert r.status_code == 422

    def test_negative_amount(self, s):
        r = s.post(f"{BASE}/api/fin/penalties", json={
            "resident_id": RID, "penalty_type": "demerit", "amount": -5, "reason": "TEST_FIN"})
        assert r.status_code == 422

    def test_blank_reason(self, s):
        r = s.post(f"{BASE}/api/fin/penalties", json={
            "resident_id": RID, "penalty_type": "demerit", "amount": 10, "reason": "   "})
        assert r.status_code == 422

    def test_unknown_resident(self, s):
        r = s.post(f"{BASE}/api/fin/penalties", json={
            "resident_id": "no-such-rid", "penalty_type": "demerit", "amount": 10, "reason": "TEST_FIN"})
        assert r.status_code == 404


# ---------- List filters ----------
class TestPenaltyListFilters:
    def test_bad_type_filter(self, s):
        r = s.get(f"{BASE}/api/fin/penalties?penalty_type=bogus")
        assert r.status_code == 422

    def test_bad_status_filter(self, s):
        r = s.get(f"{BASE}/api/fin/penalties?status=bogus")
        assert r.status_code == 422

    def test_get_404(self, s):
        r = s.get(f"{BASE}/api/fin/penalties/no-such-id")
        assert r.status_code == 404


# ---------- Create / Pay / Waive / Void ----------
class TestIssueAndLedger:
    def test_issue_posts_debit(self, s):
        bb = _balances(s)
        r = s.post(f"{BASE}/api/fin/penalties", json={
            "resident_id": RID, "penalty_type": "demerit", "amount": 25,
            "reason": "TEST_FIN late check-in"})
        assert r.status_code == 201, r.text
        d = r.json()
        assert d["status"] == "issued"
        assert d["voided"] is False
        assert d["penalty_type"] == "demerit"
        assert d["amount"] == 25.00
        assert d["ledger_txn_id"]
        assert d["engine_recommendation"] == "Finance Engine"
        pytest.pen_issue_id = d["id"]
        pytest.pen_issue_txn = d["ledger_txn_id"]

        # Verify GET single works
        g = s.get(f"{BASE}/api/fin/penalties/{d['id']}")
        assert g.status_code == 200 and g.json()["id"] == d["id"]

        # Verify ledger row
        rows = _ledger_for_ref(s, d["id"])
        assert len(rows) == 1
        row = rows[0]
        assert row["id"] == d["ledger_txn_id"]
        assert row["type"] == "penalty"
        assert row["bucket"] == "penalty"
        assert row["direction"] == "debit"
        assert row["amount"] == 25.00
        assert row["reference_type"] == "fin_penalties"
        assert row["reference_id"] == d["id"]
        assert row.get("voided") is False

        # balance change: penalty bucket moves by -25
        aa = _balances(s)
        assert round(bb["penalty"] - aa["penalty"], 2) == 25.00

    def test_list_filters_work(self, s):
        r = s.get(f"{BASE}/api/fin/penalties?resident_id={RID}&penalty_type=demerit&status=issued")
        assert r.status_code == 200
        ids = [p["id"] for p in r.json()["penalties"]]
        assert pytest.pen_issue_id in ids


class TestWaiveFlow:
    def test_waive_blank_notes_422(self, s):
        # create a fresh one to waive
        c = s.post(f"{BASE}/api/fin/penalties", json={
            "resident_id": RID, "penalty_type": "restitution", "amount": 40,
            "reason": "TEST_FIN restitution"})
        assert c.status_code == 201
        pytest.pen_waive_id = c.json()["id"]
        pytest.pen_waive_txn = c.json()["ledger_txn_id"]
        bad = s.patch(f"{BASE}/api/fin/penalties/{pytest.pen_waive_id}/waive",
                      json={"review_notes": "   "})
        assert bad.status_code == 422

    def test_waive_posts_correction_credit(self, s):
        bb = _balances(s)
        r = s.patch(f"{BASE}/api/fin/penalties/{pytest.pen_waive_id}/waive",
                    json={"review_notes": "TEST_FIN waive"})
        assert r.status_code == 200, r.text
        d = r.json()
        assert d["status"] == "waived"
        assert d["correction_txn_id"]

        # original row voided:true
        all_rows = _ledger_for_ref(s, pytest.pen_waive_id)
        assert len(all_rows) == 2
        orig = next(x for x in all_rows if x["id"] == pytest.pen_waive_txn)
        corr = next(x for x in all_rows if x["id"] != pytest.pen_waive_txn)
        assert orig["voided"] is True
        assert corr["type"] == "correction"
        assert corr["bucket"] == "penalty"
        assert corr["direction"] == "credit"
        assert corr["amount"] == 40.00
        assert corr["void_of"] == pytest.pen_waive_txn
        assert corr["original_txn_id"] == pytest.pen_waive_txn
        assert corr["reference_type"] == "fin_penalties"

        # bucket back to pre-waive baseline for this penalty
        aa = _balances(s)
        assert round(aa["penalty"] - bb["penalty"], 2) == 40.00

    def test_second_action_409(self, s):
        r = s.patch(f"{BASE}/api/fin/penalties/{pytest.pen_waive_id}/waive",
                    json={"review_notes": "again"})
        assert r.status_code == 409
        r2 = s.patch(f"{BASE}/api/fin/penalties/{pytest.pen_waive_id}/pay", json={})
        assert r2.status_code == 409
        r3 = s.patch(f"{BASE}/api/fin/penalties/{pytest.pen_waive_id}/void",
                     json={"review_notes": "x"})
        assert r3.status_code == 409


class TestVoidFlow:
    def test_void_blank_notes_422(self, s):
        c = s.post(f"{BASE}/api/fin/penalties", json={
            "resident_id": RID, "penalty_type": "portal_breach", "amount": 15,
            "reason": "TEST_FIN breach"})
        pytest.pen_void_id = c.json()["id"]
        pytest.pen_void_txn = c.json()["ledger_txn_id"]
        r = s.patch(f"{BASE}/api/fin/penalties/{pytest.pen_void_id}/void",
                    json={"review_notes": "  "})
        assert r.status_code == 422

    def test_void_as_super_admin(self, s):
        bb = _balances(s)
        r = s.patch(f"{BASE}/api/fin/penalties/{pytest.pen_void_id}/void",
                    json={"review_notes": "TEST_FIN void"})
        assert r.status_code == 200, r.text
        d = r.json()
        assert d["status"] == "voided"
        assert d["voided"] is True
        assert d["correction_txn_id"]
        rows = _ledger_for_ref(s, pytest.pen_void_id)
        assert len(rows) == 2
        orig = next(x for x in rows if x["id"] == pytest.pen_void_txn)
        corr = next(x for x in rows if x["id"] != pytest.pen_void_txn)
        assert orig["voided"] is True
        assert corr["type"] == "correction"
        assert corr["direction"] == "credit"
        assert corr["bucket"] == "penalty"
        assert corr["void_of"] == pytest.pen_void_txn
        assert corr["original_txn_id"] == pytest.pen_void_txn
        aa = _balances(s)
        assert round(aa["penalty"] - bb["penalty"], 2) == 15.00


class TestPayFlow:
    def test_pay_posts_payment_credit(self, s):
        c = s.post(f"{BASE}/api/fin/penalties", json={
            "resident_id": RID, "penalty_type": "forfeiture", "amount": 60,
            "reason": "TEST_FIN forfeit"})
        pid = c.json()["id"]
        orig_txn = c.json()["ledger_txn_id"]
        pytest.pen_pay_id = pid
        bb = _balances(s)
        r = s.patch(f"{BASE}/api/fin/penalties/{pid}/pay", json={})
        assert r.status_code == 200, r.text
        d = r.json()
        assert d["status"] == "paid"
        assert d["payment_txn_id"]
        rows = _ledger_for_ref(s, pid)
        assert len(rows) == 2
        orig = next(x for x in rows if x["id"] == orig_txn)
        pay = next(x for x in rows if x["id"] != orig_txn)
        assert orig.get("voided") is False  # pay does NOT void original
        assert pay["type"] == "payment"
        assert pay["bucket"] == "penalty"
        assert pay["direction"] == "credit"
        assert pay["amount"] == 60.00
        assert pay["reference_type"] == "fin_penalties"
        aa = _balances(s)
        assert round(aa["penalty"] - bb["penalty"], 2) == 60.00

    def test_pay_then_waive_or_void_409(self, s):
        r = s.patch(f"{BASE}/api/fin/penalties/{pytest.pen_pay_id}/waive",
                    json={"review_notes": "x"})
        assert r.status_code == 409
        r2 = s.patch(f"{BASE}/api/fin/penalties/{pytest.pen_pay_id}/void",
                     json={"review_notes": "x"})
        assert r2.status_code == 409
        r3 = s.patch(f"{BASE}/api/fin/penalties/{pytest.pen_pay_id}/pay", json={})
        assert r3.status_code == 409


class TestBalanceChain:
    def test_balance_after_chains(self, s):
        # Pull full ledger for all penalty rows we created and verify balance_after monotonically chains.
        r = s.get(f"{BASE}/api/fin/residents/{RID}/ledger?reference_type=fin_penalties&limit=5000")
        assert r.status_code == 200
        body = r.json()
        rows = body.get("transactions") or body.get("items") or []
        # Only our Round-3 test rows (reference_type=fin_penalties) — penalty bucket
        rows = [x for x in rows if x["bucket"] == "penalty"]
        # Chronological
        rows.sort(key=lambda x: x["created_at"])
        for i, row in enumerate(rows):
            assert "balance_after" in row
            if i > 0:
                prev = rows[i-1]["balance_after"]
                delta = row["amount"] if row["direction"] == "credit" else -row["amount"]
                assert round(prev + delta, 2) == row["balance_after"], (
                    f"chain broken at row {i}: prev={prev} delta={delta} got={row['balance_after']}")


class TestSummary:
    def test_summary_shape(self, s):
        r = s.get(f"{BASE}/api/fin/penalties/summary")
        assert r.status_code == 200, r.text
        body = r.json()
        assert "by_type" in body and "totals" in body
        for t in ("demerit", "portal_breach", "restitution", "forfeiture"):
            assert t in body["by_type"]
            for st in ("issued", "paid", "waived", "voided"):
                assert st in body["by_type"][t]
                assert "count" in body["by_type"][t][st]
                assert "amount" in body["by_type"][t][st]
        # Our test created: 1 demerit issued, 1 restitution waived, 1 portal_breach voided, 1 forfeiture paid
        assert body["by_type"]["demerit"]["issued"]["count"] >= 1
        assert body["by_type"]["restitution"]["waived"]["count"] >= 1
        assert body["by_type"]["portal_breach"]["voided"]["count"] >= 1
        assert body["by_type"]["forfeiture"]["paid"]["count"] >= 1
        # totals sum
        for st in ("issued", "paid", "waived", "voided"):
            sum_count = sum(body["by_type"][t][st]["count"] for t in ("demerit", "portal_breach", "restitution", "forfeiture"))
            assert body["totals"][st]["count"] == sum_count


class TestStaffRoleRestrictions:
    """Create a staff user and confirm void + summary are super-admin-only."""

    @pytest.fixture(scope="class")
    def staff_sess(self, s):
        email = "test_fin_r3_staff@example.com"
        pw = "StaffPass123!"
        # List and find/delete existing
        existing = s.get(f"{BASE}/api/admin/users").json().get("users", [])
        for u in existing:
            if u.get("email") == email:
                s.delete(f"{BASE}/api/admin/users/{u['id']}")
                break
        c = s.post(f"{BASE}/api/admin/users", json={"email": email, "password": pw, "name": "TEST_FIN staff"})
        if c.status_code not in (200, 201):
            pytest.skip(f"Cannot create staff user: {c.status_code} {c.text}")
        uid = c.json()["user"]["id"]

        ns = requests.Session()
        lr = ns.post(f"{BASE}/api/auth/login", json={"email": email, "password": pw}, timeout=15)
        if lr.status_code != 200:
            s.delete(f"{BASE}/api/admin/users/{uid}")
            pytest.skip(f"Staff login failed: {lr.text}")
        tok = lr.json().get("access_token") or lr.json().get("token")
        ns.headers.update({"Authorization": f"Bearer {tok}", "Content-Type": "application/json"})
        yield ns
        # Teardown: delete staff user
        s.delete(f"{BASE}/api/admin/users/{uid}")

    def test_staff_cannot_void(self, s, staff_sess):
        c = s.post(f"{BASE}/api/fin/penalties", json={
            "resident_id": RID, "penalty_type": "demerit", "amount": 5,
            "reason": "TEST_FIN staff-void-check"})
        assert c.status_code == 201
        pid = c.json()["id"]
        r = staff_sess.patch(f"{BASE}/api/fin/penalties/{pid}/void",
                             json={"review_notes": "attempt"})
        assert r.status_code == 403, r.text
        # Cleanup: waive it so staff path leaves no issued row dangling
        s.patch(f"{BASE}/api/fin/penalties/{pid}/waive", json={"review_notes": "TEST_FIN cleanup"})

    def test_staff_cannot_summary(self, staff_sess):
        r = staff_sess.get(f"{BASE}/api/fin/penalties/summary")
        assert r.status_code == 403

    def test_staff_can_issue_pay_waive(self, s, staff_sess):
        c = staff_sess.post(f"{BASE}/api/fin/penalties", json={
            "resident_id": RID, "penalty_type": "demerit", "amount": 3,
            "reason": "TEST_FIN staff-issued"})
        assert c.status_code == 201
        pid = c.json()["id"]
        p = staff_sess.patch(f"{BASE}/api/fin/penalties/{pid}/pay", json={})
        assert p.status_code == 200
        assert p.json()["status"] == "paid"


class TestRegression:
    def test_residents_still_work(self, s):
        r = s.get(f"{BASE}/api/fin/residents")
        assert r.status_code == 200 and "residents" in r.json()
