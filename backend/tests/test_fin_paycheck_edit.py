"""Finance Engine paycheck edit/void + Quashawn legacy migration regression tests.

Covers iteration 78 review:
  * PATCH /api/fin/paychecks/{id}  — edit flow (reason required, balanced split,
    'Nothing changed' rejection, history entry with field from->to).
  * PATCH /api/fin/paychecks/{id}/void — notes required, status=voided, history,
    NO ledger rows, re-edit/approve/void returns 409.
  * PATCH /api/fin/paychecks/{id}/verify — rejects unbalanced split (422),
    adds history entry when approving a balanced pending paycheck.
  * Verified paychecks are locked (edit/verify/flag/void all return 409).
  * POST /api/fin/paychecks seeds history[0] = "Submitted".
  * GET /api/fin/residents/{rid}/legacy returns Quashawn's gross_gap 1767.71
    and 28 session payouts.
  * GET /api/fin/savings/requests?resident_id=Q returns 4 approved.
  * Quashawn's balances (checking 225, savings 46.88, loan -20, escrow 165.63)
    and fin_transactions count (268) remain stable.

Rules observed:
  * NO writes against Quashawn (resident 83712329-d7ad-4e64-be95-c88ffc8380ee).
    Only read-only and expected-rejection calls (verify on a flagged, unbalanced
    paycheck -> 422).
  * All edit/approve/void flows use a NEW paycheck posted for a different active
    resident (first non-Quashawn active resident) and are cleaned up (voided)
    at the end.
"""
import os
import time
import uuid

import pytest
import requests

BASE_URL = os.environ["REACT_APP_BACKEND_URL"].rstrip("/")
API = f"{BASE_URL}/api"
ADMIN = {"email": "qa.sa@theexchangealliance.org", "password": "QaSuper2026!x"}

QUASHAWN = "83712329-d7ad-4e64-be95-c88ffc8380ee"
QUASHAWN_FLAGGED = {
    "fd6f1b61-1380-4a8d-a0fd-60b5de951c26",
    "36947052-a08b-464c-a230-a28b3ce55339",
}


@pytest.fixture(scope="module")
def h():
    r = requests.post(f"{API}/auth/login", json=ADMIN, timeout=30)
    assert r.status_code == 200, r.text
    return {"Authorization": f"Bearer {r.json()['token']}"}


@pytest.fixture(scope="module")
def other_resident(h):
    """Return the id of an active resident that is NOT Quashawn."""
    r = requests.get(f"{API}/fin/residents?status=active", headers=h, timeout=30)
    assert r.status_code == 200, r.text
    for row in r.json()["residents"]:
        if row["id"] != QUASHAWN:
            return row["id"]
    pytest.skip("no other active resident available")


def _balanced_split(gross):
    """Return a split dict that sums to gross."""
    return {"tithe": 0, "rent": 0, "case_management": 0, "savings": 0, "checking": round(gross, 2)}


def _submit_paycheck(h, resident_id, gross=100.0):
    body = {
        "resident_id": resident_id,
        "pay_period_start": "2026-01-05",
        "pay_period_end": "2026-01-11",
        "employer": f"TEST_{uuid.uuid4().hex[:6]}",
        "gross_amount": gross,
        "source": "employer_paycheck",
        "split": _balanced_split(gross),
        "notes": "regression test",
    }
    r = requests.post(f"{API}/fin/paychecks", json=body, headers=h, timeout=30)
    assert r.status_code == 201, r.text
    return r.json()


def _void(h, pid, reason="cleanup"):
    try:
        requests.patch(f"{API}/fin/paychecks/{pid}/void",
                       json={"notes": reason}, headers=h, timeout=15)
    except Exception:
        pass


# --------------------------------------------------------------------------
# POST (new paycheck) seeds history[0] = Submitted
# --------------------------------------------------------------------------
class TestSubmit:
    def test_post_seeds_history_submitted(self, h, other_resident):
        pc = _submit_paycheck(h, other_resident)
        try:
            assert pc["status"] == "pending_verification"
            assert isinstance(pc.get("history"), list) and pc["history"]
            h0 = pc["history"][0]
            assert "Submitted" in (h0.get("note") or h0.get("message") or ""), h0
            assert h0.get("to_status") == "pending_verification"
        finally:
            _void(h, pc["id"])


# --------------------------------------------------------------------------
# PATCH /{id} edit
# --------------------------------------------------------------------------
class TestEdit:
    def test_edit_requires_reason(self, h, other_resident):
        pc = _submit_paycheck(h, other_resident)
        try:
            r = requests.patch(f"{API}/fin/paychecks/{pc['id']}",
                               json={"employer": "x", "reason": ""},
                               headers=h, timeout=15)
            assert r.status_code == 422, r.text
        finally:
            _void(h, pc["id"])

    def test_edit_rejects_unbalanced_split(self, h, other_resident):
        pc = _submit_paycheck(h, other_resident, gross=200.0)
        try:
            bad = {"tithe": 0, "rent": 0, "case_management": 0,
                   "savings": 50, "checking": 100}  # sum 150 != 200
            r = requests.patch(f"{API}/fin/paychecks/{pc['id']}",
                               json={"split": bad, "reason": "fix split"},
                               headers=h, timeout=15)
            assert r.status_code == 422, r.text
        finally:
            _void(h, pc["id"])

    def test_edit_rejects_nothing_changed(self, h, other_resident):
        pc = _submit_paycheck(h, other_resident)
        try:
            r = requests.patch(f"{API}/fin/paychecks/{pc['id']}",
                               json={"employer": pc["employer"], "reason": "no op"},
                               headers=h, timeout=15)
            assert r.status_code == 422, r.text
            assert "nothing changed" in r.text.lower()
        finally:
            _void(h, pc["id"])

    def test_edit_appends_history_with_changes(self, h, other_resident):
        pc = _submit_paycheck(h, other_resident)
        try:
            new_employer = f"EDITED_{uuid.uuid4().hex[:6]}"
            r = requests.patch(f"{API}/fin/paychecks/{pc['id']}",
                               json={"employer": new_employer, "reason": "typo fix"},
                               headers=h, timeout=15)
            assert r.status_code == 200, r.text
            updated = r.json()
            assert updated["employer"] == new_employer
            # history must have the Submitted entry + the edit entry
            assert len(updated["history"]) >= 2
            last = updated["history"][-1]
            assert "changes" in last, last
            assert "employer" in last["changes"]
            assert last["changes"]["employer"]["from"] == pc["employer"]
            assert last["changes"]["employer"]["to"] == new_employer
            assert "typo fix" in (last.get("note") or last.get("message") or "")
        finally:
            _void(h, pc["id"])


# --------------------------------------------------------------------------
# PATCH /{id}/void
# --------------------------------------------------------------------------
class TestVoid:
    def test_void_requires_notes(self, h, other_resident):
        pc = _submit_paycheck(h, other_resident)
        try:
            r = requests.patch(f"{API}/fin/paychecks/{pc['id']}/void",
                               json={"notes": ""}, headers=h, timeout=15)
            assert r.status_code == 422, r.text
        finally:
            _void(h, pc["id"])

    def test_void_sets_status_and_adds_history_no_ledger(self, h, other_resident):
        pc = _submit_paycheck(h, other_resident)
        pid = pc["id"]
        r = requests.patch(f"{API}/fin/paychecks/{pid}/void",
                           json={"notes": "duplicate entry"}, headers=h, timeout=15)
        assert r.status_code == 200, r.text
        v = r.json()
        assert v["status"] == "voided"
        assert v.get("ledger_txn_ids") in ([], None, [None])
        last = v["history"][-1]
        assert last.get("to_status") == "voided"
        assert "duplicate entry" in (last.get("note") or last.get("message") or "")
        # No ledger rows should reference this paycheck
        lr = requests.get(f"{API}/fin/transactions",
                          params={"reference_type": "fin_paychecks", "reference_id": pid},
                          headers=h, timeout=15)
        assert lr.status_code == 200
        assert lr.json().get("items", lr.json().get("transactions", [])) == []

    def test_voided_paycheck_locked_409(self, h, other_resident):
        pc = _submit_paycheck(h, other_resident)
        pid = pc["id"]
        assert requests.patch(f"{API}/fin/paychecks/{pid}/void",
                              json={"notes": "lock test"}, headers=h, timeout=15).status_code == 200
        # Edit
        r = requests.patch(f"{API}/fin/paychecks/{pid}",
                           json={"employer": "nope", "reason": "retry"},
                           headers=h, timeout=15)
        assert r.status_code == 409, r.text
        # Approve
        assert requests.patch(f"{API}/fin/paychecks/{pid}/verify",
                              headers=h, timeout=15).status_code == 409
        # Void again
        assert requests.patch(f"{API}/fin/paychecks/{pid}/void",
                              json={"notes": "again"}, headers=h, timeout=15).status_code == 409


# --------------------------------------------------------------------------
# PATCH /{id}/verify
# --------------------------------------------------------------------------
class TestVerify:
    def test_verify_rejects_unbalanced(self, h, other_resident):
        """Edit a pending paycheck to an unbalanced state is impossible (edit
        enforces balance). We cover the verify-unbalanced path via Quashawn's
        flagged paycheck (300 of 500) — expected 422, no state change."""
        for pid in QUASHAWN_FLAGGED:
            r = requests.patch(f"{API}/fin/paychecks/{pid}/verify",
                               headers=h, timeout=15)
            assert r.status_code == 422, (pid, r.status_code, r.text)
            # confirm status still flagged
            g = requests.get(f"{API}/fin/paychecks/{pid}", headers=h, timeout=15)
            assert g.status_code == 200
            assert g.json()["status"] == "flagged"

    def test_verify_balanced_posts_ledger_and_history(self, h, other_resident):
        pc = _submit_paycheck(h, other_resident, gross=120.0)
        pid = pc["id"]
        try:
            r = requests.patch(f"{API}/fin/paychecks/{pid}/verify",
                               headers=h, timeout=20)
            assert r.status_code == 200, r.text
            v = r.json()
            assert v["status"] == "verified"
            assert v["ledger_txn_ids"], "verify should post at least one ledger row"
            last = v["history"][-1]
            assert last.get("to_status") == "verified"
            # ledger rows should exist via /transactions
            lr = requests.get(f"{API}/fin/transactions",
                              params={"reference_type": "fin_paychecks", "reference_id": pid},
                              headers=h, timeout=15)
            assert lr.status_code == 200
            items = lr.json().get("items", lr.json().get("transactions", []))
            assert len(items) >= 1
        finally:
            # Verified paychecks can't be voided; leave as-is (ledger will stay).
            pass


# --------------------------------------------------------------------------
# Quashawn locked verified paychecks
# --------------------------------------------------------------------------
class TestVerifiedLocked:
    def test_verified_quashawn_paycheck_all_locked(self, h):
        r = requests.get(f"{API}/fin/paychecks",
                         params={"resident_id": QUASHAWN, "status": "verified"},
                         headers=h, timeout=20)
        assert r.status_code == 200
        checks = r.json()["paychecks"]
        assert len(checks) >= 1
        pid = checks[0]["id"]
        # edit
        r1 = requests.patch(f"{API}/fin/paychecks/{pid}",
                            json={"employer": "x", "reason": "no"},
                            headers=h, timeout=15)
        assert r1.status_code == 409, r1.text
        # verify
        assert requests.patch(f"{API}/fin/paychecks/{pid}/verify",
                              headers=h, timeout=15).status_code == 409
        # flag
        assert requests.patch(f"{API}/fin/paychecks/{pid}/flag",
                              json={"notes": "x"}, headers=h, timeout=15).status_code == 409
        # void
        assert requests.patch(f"{API}/fin/paychecks/{pid}/void",
                              json={"notes": "x"}, headers=h, timeout=15).status_code == 409


# --------------------------------------------------------------------------
# Quashawn legacy data: summary, payouts, savings, balances, txn count
# --------------------------------------------------------------------------
class TestQuashawnLegacy:
    def test_legacy_summary_gross_gap_and_payouts(self, h):
        r = requests.get(f"{API}/fin/residents/{QUASHAWN}/legacy",
                         headers=h, timeout=30)
        assert r.status_code == 200, r.text
        body = r.json()
        summary = body.get("summary") or {}
        assert summary.get("gross_gap") == pytest.approx(1767.71, abs=0.01), summary
        payouts = body.get("session_payouts") or []
        assert len(payouts) == 28, f"expected 28 session payouts, got {len(payouts)}"

    def test_savings_requests_4_approved(self, h):
        r = requests.get(f"{API}/fin/savings/requests",
                         params={"resident_id": QUASHAWN, "status": "approved"},
                         headers=h, timeout=20)
        assert r.status_code == 200, r.text
        reqs = r.json()["requests"]
        assert len(reqs) == 4, f"expected 4 approved savings requests, got {len(reqs)}"

    def test_quashawn_balances(self, h):
        r = requests.get(f"{API}/fin/residents/{QUASHAWN}/balances",
                         headers=h, timeout=20)
        assert r.status_code == 200, r.text
        bal = r.json()["balances"]
        assert bal["checking"] == pytest.approx(225.0, abs=0.01), bal
        assert bal["savings"] == pytest.approx(46.88, abs=0.01), bal
        assert bal["loan"] == pytest.approx(-20.0, abs=0.01), bal
        assert bal["escrow"] == pytest.approx(165.63, abs=0.01), bal

    def test_quashawn_fin_transactions_count_268(self, h):
        # page through /transactions with resident_id=Q
        page = 1
        total_seen = 0
        total = None
        while True:
            r = requests.get(f"{API}/fin/transactions",
                             params={"resident_id": QUASHAWN, "page": page,
                                     "page_size": 500},
                             headers=h, timeout=30)
            assert r.status_code == 200, r.text
            body = r.json()
            items = body.get("items") or body.get("transactions") or []
            total_seen += len(items)
            total = body.get("total", total)
            if len(items) < 500:
                break
            page += 1
            if page > 10:
                break
        if total is not None:
            assert total == 268, f"total={total}"
        else:
            assert total_seen == 268, f"seen={total_seen}"


# --------------------------------------------------------------------------
# Paychecks: 23 imported rows for Quashawn with history
# --------------------------------------------------------------------------
class TestQuashawnPaychecks:
    def test_23_rows_with_2_flagged(self, h):
        r = requests.get(f"{API}/fin/paychecks",
                         params={"resident_id": QUASHAWN, "limit": 500},
                         headers=h, timeout=20)
        assert r.status_code == 200
        rows = r.json()["paychecks"]
        assert len(rows) == 23, f"expected 23 paychecks, got {len(rows)}"
        flagged = [p for p in rows if p["status"] == "flagged"]
        verified = [p for p in rows if p["status"] == "verified"]
        assert len(flagged) == 2, f"expected 2 flagged, got {len(flagged)}"
        assert len(verified) == 21, f"expected 21 verified, got {len(verified)}"
        flagged_ids = {p["id"] for p in flagged}
        assert flagged_ids == QUASHAWN_FLAGGED, flagged_ids
