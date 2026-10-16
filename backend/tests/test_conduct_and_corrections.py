"""Iteration 79: Resident Engine conduct ledger + Finance Engine paycheck ledger corrections.

Rules: NO writes on Quashawn (83712329-...). Mutation tests use another active resident and clean up.
"""
import os
import subprocess
import uuid

import pytest
import requests
from dotenv import load_dotenv
from pymongo import MongoClient

BASE_URL = os.environ["REACT_APP_BACKEND_URL"].rstrip("/")
API = f"{BASE_URL}/api"
ADMIN = {"email": "qa.sa@theexchangealliance.org", "password": "QaSuper2026!x"}
Q = "83712329-d7ad-4e64-be95-c88ffc8380ee"
Q_911 = "ee540d5f-69e8-4552-ac17-8988330ba2d1"
Q_INVOICE_FLAGGED = {"fd6f1b61-1380-4a8d-a0fd-60b5de951c26", "36947052-a08b-464c-a230-a28b3ce55339"}

load_dotenv("/app/backend/.env")
DB = MongoClient(os.environ["MONGO_URL"])[os.environ["DB_NAME"]]


@pytest.fixture(scope="module")
def h():
    r = requests.post(f"{API}/auth/login", json=ADMIN, timeout=30)
    assert r.status_code == 200, r.text
    return {"Authorization": f"Bearer {r.json()['token']}"}


@pytest.fixture(scope="module")
def other(h):
    r = requests.get(f"{API}/fin/residents?status=active", headers=h, timeout=30)
    for row in r.json()["residents"]:
        if row["id"] != Q:
            return row["id"]
    pytest.skip("no other resident")


@pytest.fixture(scope="module")
def staff_h(h):
    """Temporary non-SA staff user with case_manager permission; deleted on teardown."""
    email = f"test_cm_{uuid.uuid4().hex[:6]}@example.com"
    r = requests.post(f"{API}/console/users", headers=h, json={"name": "TEST CM", "email": email, "role": "staff",
                                                               "staff_permissions": ["case_manager"], "send_email": False}, timeout=30)
    if r.status_code != 201:
        pytest.skip(f"could not create staff user: {r.status_code} {r.text[:200]}")
    uid, pw = r.json()["user"]["id"], r.json()["temporary_password"]
    lg = requests.post(f"{API}/auth/login", json={"email": email, "password": pw}, timeout=30)
    if lg.status_code != 200:
        requests.delete(f"{API}/console/users/{uid}", headers=h, timeout=30)
        pytest.skip(f"staff login failed {lg.status_code}")
    yield {"Authorization": f"Bearer {lg.json()['token']}"}
    requests.delete(f"{API}/console/users/{uid}", headers=h, timeout=30)
    DB.users.delete_one({"id": uid})


# ---------- Conduct: Quashawn read-only ----------
class TestConductQuashawn:
    def test_summary(self, h):
        d = requests.get(f"{API}/re/conduct/residents/{Q}", headers=h, timeout=30).json()
        assert (d["score"], d["points"], d["count"], d["start_score"]) == (25, 75, 17, 100)
        assert len(d["incidents"]) == 21 and len(d["writeups"]) == 5
        sig = [e["signature_status"] for e in d["entries"]]
        assert sig.count("signed") == 5 and sig.count("not_required") == 12
        assert sum(1 for e in d["entries"] if e.get("document_id")) == 5
        assert {i["status"] for i in d["incidents"]} <= {"open", "resolved"}
        assert "_id" not in d["entries"][0]

    def test_running_score_newest_first(self, h):
        e = requests.get(f"{API}/re/conduct/residents/{Q}", headers=h, timeout=30).json()["entries"]
        assert e[-1]["score_before"] == 100 and e[0]["score_after"] == 25
        assert [x["incident_at"] for x in e] == sorted([x["incident_at"] for x in e], reverse=True)
        for a, b in zip(e, e[1:]):
            assert b["score_after"] == a["score_before"]


# ---------- Conduct: create/void on other resident ----------
class TestConductMutations:
    def test_validation(self, h, other):
        base = {"resident_id": other, "incident_at": "2026-01-05", "infraction_label": "TEST_x", "points": 5}
        assert requests.post(f"{API}/re/conduct", headers=h, json={**base, "infraction_label": "  "}, timeout=30).status_code == 422
        assert requests.post(f"{API}/re/conduct", headers=h, json={**base, "signature_status": "bogus"}, timeout=30).status_code == 422
        assert requests.post(f"{API}/re/conduct", headers=h, json={**base, "points": 0}, timeout=30).status_code == 422
        assert requests.post(f"{API}/re/conduct", headers=h, json={**base, "points": 26}, timeout=30).status_code == 422

    def test_record_void_cycle(self, h, other, staff_h):
        before = requests.get(f"{API}/re/conduct/residents/{other}", headers=h, timeout=30).json()
        r = requests.post(f"{API}/re/conduct", headers=h, json={"resident_id": other, "incident_at": "2026-01-05",
                          "infraction_label": "TEST_late", "tier_label": "Tier 1", "points": 7, "notes": "TEST",
                          "signature_status": "pending"}, timeout=30)
        assert r.status_code == 201, r.text
        did = r.json()["id"]
        try:
            mid = requests.get(f"{API}/re/conduct/residents/{other}", headers=h, timeout=30).json()
            assert mid["score"] == before["score"] - 7 and mid["count"] == before["count"] + 1
            assert any(x["id"] == did for x in mid["entries"])
            # non-SA cannot void
            assert requests.patch(f"{API}/re/conduct/{did}/void", headers=staff_h, json={"reason": "x"}, timeout=30).status_code == 403
            assert requests.patch(f"{API}/re/conduct/{did}/void", headers=h, json={"reason": " "}, timeout=30).status_code == 422
            assert requests.patch(f"{API}/re/conduct/{did}/void", headers=h, json={}, timeout=30).status_code == 422
        finally:
            v = requests.patch(f"{API}/re/conduct/{did}/void", headers=h, json={"reason": "TEST cleanup"}, timeout=30)
        assert v.status_code == 200 and v.json()["voided"] is True
        assert v.json()["history"][-1]["to"] == "voided"
        assert requests.patch(f"{API}/re/conduct/{did}/void", headers=h, json={"reason": "again"}, timeout=30).status_code == 409
        after = requests.get(f"{API}/re/conduct/residents/{other}", headers=h, timeout=30).json()
        assert after["score"] == before["score"] and after["count"] == before["count"]

    def test_staff_cm_can_record(self, staff_h, h, other):
        """case_manager staff may record if the resident is in scope (SA-scope may 404/403 otherwise)."""
        r = requests.post(f"{API}/re/conduct", headers=staff_h, json={"resident_id": other, "incident_at": "2026-01-05",
                          "infraction_label": "TEST_cm", "points": 1}, timeout=30)
        if r.status_code == 201:
            requests.patch(f"{API}/re/conduct/{r.json()['id']}/void", headers=h, json={"reason": "TEST cleanup"}, timeout=30)
        assert r.status_code in (201, 403, 404)


# ---------- Paycheck ledger: Quashawn read-only ----------
class TestQuashawnPaychecksReadOnly:
    def test_911_ledger(self, h):
        d = requests.get(f"{API}/fin/paychecks/{Q_911}/ledger", headers=h, timeout=30).json()
        assert len(d["rows"]) == 1
        row = d["rows"][0]
        assert (row["bucket"], row["direction"], row["amount"]) == ("savings", "credit", 46.88)
        assert "savings" in d["buckets"] and "_id" not in row and "legacy" not in row

    def test_911_locked_before_correction(self, h):
        pc = requests.get(f"{API}/fin/paychecks/{Q_911}", headers=h, timeout=30).json()
        assert pc["ledger_already_posted"] is True and not pc.get("ledger_corrected")
        assert requests.patch(f"{API}/fin/paychecks/{Q_911}", headers=h, json={"employer": "X", "reason": "probe"}, timeout=30).status_code == 409
        assert requests.patch(f"{API}/fin/paychecks/{Q_911}/void", headers=h, json={"notes": "probe"}, timeout=30).status_code == 409

    def test_invoice_flagged_notes(self, h):
        for pid in Q_INVOICE_FLAGGED:
            pc = requests.get(f"{API}/fin/paychecks/{pid}", headers=h, timeout=30).json()
            assert pc["status"] == "flagged"
            assert "work week" in pc["notes"]

    def test_invoice_flagged_notes_exact_prefix(self, h):
        for pid in Q_INVOICE_FLAGGED:
            pc = requests.get(f"{API}/fin/paychecks/{pid}", headers=h, timeout=30).json()
            assert pc["notes"].startswith("Likely duplicate: overlaps work week"), pc["notes"]


# ---------- Corrections on a fresh paycheck (other resident) ----------
def _new_pc(h, rid, gross=100.0):
    r = requests.post(f"{API}/fin/paychecks", headers=h, json={"resident_id": rid, "pay_period_start": "2026-01-01",
                      "pay_period_end": "2026-01-07", "employer": f"TEST_{uuid.uuid4().hex[:5]}", "gross_amount": gross,
                      "split": {"savings": 40, "checking": gross - 40}}, timeout=30)
    assert r.status_code == 201, r.text
    return r.json()["id"]


class TestCorrections:
    def test_validation_and_success_on_verified(self, h, other, staff_h):
        pid = _new_pc(h, other)
        v = requests.patch(f"{API}/fin/paychecks/{pid}/verify", headers=h, timeout=30)
        assert v.status_code == 200 and v.json()["status"] == "verified"
        led = requests.get(f"{API}/fin/paychecks/{pid}/ledger", headers=h, timeout=30).json()["rows"]
        assert len(led) == 2
        sav = next(x for x in led if x["bucket"] == "savings")
        url = f"{API}/fin/paychecks/{pid}/corrections"
        ok = {"reason": "TEST fix", "entries": [{"bucket": "savings", "direction": "debit", "amount": 40, "original_txn_id": sav["id"]}]}
        assert requests.post(url, headers=staff_h, json=ok, timeout=30).status_code == 403
        assert requests.post(url, headers=h, json={**ok, "reason": " "}, timeout=30).status_code == 422
        assert requests.post(url, headers=h, json={"reason": "r", "entries": [{"bucket": "nope", "direction": "debit", "amount": 1}]}, timeout=30).status_code == 422
        assert requests.post(url, headers=h, json={"reason": "r", "entries": [{"bucket": "savings", "direction": "up", "amount": 1}]}, timeout=30).status_code == 422
        assert requests.post(url, headers=h, json={"reason": "r", "entries": [{"bucket": "savings", "direction": "debit", "amount": 1, "original_txn_id": "not-linked"}]}, timeout=30).status_code == 422
        assert requests.post(url, headers=h, json={"reason": "r", "entries": []}, timeout=30).status_code == 422
        r = requests.post(url, headers=h, json=ok, timeout=30)
        assert r.status_code == 201, r.text
        rows = r.json()["rows"]
        assert rows[0]["type"] == "correction" and rows[0]["reference_type"] == "paycheck_correction"
        assert rows[0]["original_txn_id"] == sav["id"] and rows[0]["direction"] == "debit"
        pc = requests.get(f"{API}/fin/paychecks/{pid}", headers=h, timeout=30).json()
        assert pc["ledger_corrected"] is True and rows[0]["id"] in pc["correction_txn_ids"]
        assert "Ledger correction" in pc["history"][-1]["note"]
        led2 = requests.get(f"{API}/fin/paychecks/{pid}/ledger", headers=h, timeout=30).json()["rows"]
        assert len(led2) == 3

    def test_void_after_correction_on_already_posted(self, h, other):
        pid = _new_pc(h, other)
        DB.fin_paychecks.update_one({"id": pid}, {"$set": {"ledger_already_posted": True}})  # simulate a legacy import
        assert requests.patch(f"{API}/fin/paychecks/{pid}/void", headers=h, json={"notes": "TEST"}, timeout=30).status_code == 409
        r = requests.post(f"{API}/fin/paychecks/{pid}/corrections", headers=h,
                          json={"reason": "TEST", "entries": [{"bucket": "checking", "direction": "debit", "amount": 1}]}, timeout=30)
        assert r.status_code == 201, r.text
        v = requests.patch(f"{API}/fin/paychecks/{pid}/void", headers=h, json={"notes": "TEST cleanup"}, timeout=30)
        assert v.status_code == 200 and v.json()["status"] == "voided"
        # voided -> correction 409
        r2 = requests.post(f"{API}/fin/paychecks/{pid}/corrections", headers=h,
                           json={"reason": "TEST", "entries": [{"bucket": "checking", "direction": "credit", "amount": 1}]}, timeout=30)
        assert r2.status_code == 409


# ---------- Script ----------
class TestDupesScript:
    def test_report(self):
        out = subprocess.run(["python3", "legacy_paycheck_dupes.py"], cwd="/app/backend/scripts", capture_output=True, text=True, timeout=120)
        assert "13 flagged across 8 residents" in out.stdout, out.stdout + out.stderr
        assert "**13 likely duplicates across 8 residents.**" in open("/app/memory/paycheck_duplicate_report.md").read()

    def test_quashawn(self):
        import json
        out = subprocess.run(["python3", "legacy_paycheck_dupes.py", Q], cwd="/app/backend/scripts", capture_output=True, text=True, timeout=120)
        flags = json.loads(out.stdout)
        assert len(flags) == 2 and all(v.startswith("Likely duplicate: overlaps work week") for v in flags.values())
