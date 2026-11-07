# SA-only paycheck Archive / Unarchive / Delete (iteration 324) — TEST resident only
import os
import random
import uuid

import pytest
import requests
from pymongo import MongoClient

BASE_URL = os.environ.get("REACT_APP_BACKEND_URL").rstrip("/")
RID = os.environ.get("T1_RID", "2cf21d2a-cc4a-4ff2-938f-9eeb471d7637")  # TEST_Fin Resident_d738f4 (archived test resident)
SA = {"identifier": "qa.sa@theexchangealliance.org", "pin": "246810"}
STAFF = {"identifier": "test.staffdocs@theexchangealliance.org", "pin": "975310"}
mdb = MongoClient(os.environ.get("MONGO_URL", "mongodb://localhost:27017"))[os.environ.get("DB_NAME", "test_database")]


def _login(creds):
    s = requests.Session()
    r = s.post(f"{BASE_URL}/api/auth/sign-in", json=creds)
    if r.status_code != 200:
        pytest.skip(f"login failed {creds['identifier']} {r.status_code}")
    s.headers["Authorization"] = f"Bearer {r.json()['token']}"
    return s


@pytest.fixture(scope="module")
def sa():
    return _login(SA)


@pytest.fixture(scope="module")
def staff():
    return _login(STAFF)


def _bal(sa):
    rs = sa.get(f"{BASE_URL}/api/fin/residents", params={"status": "all"}).json()["residents"]
    return next(r for r in rs if r["id"] == RID)["balances"]


def _new(sa, amt=None):
    amt = amt or round(random.uniform(20, 90), 2)
    day = random.randint(1, 27)
    rent = round(amt / 2, 2)
    body = {"entry": "paycheck_intake", "source": "outside_income", "resident_id": RID, "employer": "TEST_T1 Employer",
            "pay_period_start": f"2026-0{random.randint(1, 9)}-{day:02d}", "pay_period_end": f"2026-0{random.randint(1, 9)}-{day:02d}",
            "gross_amount": amt, "split": {"case_management": 0, "rent": 0, "checking": amt}, "notes": "TEST_T1",
            "client_token": f"TEST_T1-{uuid.uuid4()}"}
    body["pay_period_end"] = body["pay_period_start"]
    r = sa.post(f"{BASE_URL}/api/fin/paychecks", json=body)
    assert r.status_code == 201, r.text
    return r.json()


def _ledger(sa, pid):
    return sa.get(f"{BASE_URL}/api/fin/paychecks/{pid}/ledger").json()["rows"]


class TestPermissions:
    def test_staff_forbidden(self, sa, staff):
        pc = _new(sa)
        for path, body in (("archive", {"notes": "TEST_T1 staff try"}), ("delete", {"notes": "TEST_T1 staff try"}), ("unarchive", None)):
            r = staff.post(f"{BASE_URL}/api/fin/paychecks/{pc['id']}/{path}", json=body)
            assert r.status_code == 403, (path, r.status_code, r.text)
        sa.patch(f"{BASE_URL}/api/fin/paychecks/{pc['id']}/void", json={"notes": "TEST_T1 cleanup"})

    def test_short_note_422(self, sa):
        pc = _new(sa)
        r1 = sa.post(f"{BASE_URL}/api/fin/paychecks/{pc['id']}/archive", json={"notes": "abc"})
        r2 = sa.post(f"{BASE_URL}/api/fin/paychecks/{pc['id']}/delete", json={"notes": "ab 1"})
        sa.patch(f"{BASE_URL}/api/fin/paychecks/{pc['id']}/void", json={"notes": "TEST_T1 cleanup"})
        assert r1.status_code == 422, f"archive with 3-letter note returned {r1.status_code}"
        assert r2.status_code == 422, f"delete with 2-letter note returned {r2.status_code}"

    def test_empty_note_422(self, sa):
        pc = _new(sa)
        r = sa.post(f"{BASE_URL}/api/fin/paychecks/{pc['id']}/archive", json={"notes": "   "})
        assert r.status_code == 422
        assert sa.get(f"{BASE_URL}/api/fin/paychecks/{pc['id']}").json()["status"] == "pending_verification"
        sa.patch(f"{BASE_URL}/api/fin/paychecks/{pc['id']}/void", json={"notes": "TEST_T1 cleanup"})


class TestArchive:
    def test_archive_pending(self, sa):
        pc = _new(sa)
        r = sa.post(f"{BASE_URL}/api/fin/paychecks/{pc['id']}/archive", json={"notes": "TEST_T1 duplicate pending"})
        assert r.status_code == 200, r.text
        d = r.json()
        assert d["status"] == "voided" and d["archived"] is True
        assert _ledger(sa, pc["id"]) == []
        act = sa.get(f"{BASE_URL}/api/fin/paychecks", params={"resident_id": RID}).json()["paychecks"]
        assert pc["id"] not in [p["id"] for p in act]
        arc = sa.get(f"{BASE_URL}/api/fin/paychecks", params={"resident_id": RID, "view": "archived"}).json()["paychecks"]
        assert pc["id"] in [p["id"] for p in arc]
        # unarchive
        u = sa.post(f"{BASE_URL}/api/fin/paychecks/{pc['id']}/unarchive")
        assert u.status_code == 200
        assert u.json()["archived"] is False and u.json()["status"] == "voided"

    def test_archive_verified_no_cash_reverses(self, sa):
        before = _bal(sa)
        pc = _new(sa)
        v = sa.patch(f"{BASE_URL}/api/fin/paychecks/{pc['id']}/verify", json={"no_cash": True})
        assert v.status_code == 200 and v.json()["status"] == "verified", v.text
        mid = _bal(sa)
        assert round(mid["checking"] - before["checking"], 2) == pc["gross_amount"]
        assert not list(mdb.fin_cash_register.find({"ref": pc["id"]}))
        r = sa.post(f"{BASE_URL}/api/fin/paychecks/{pc['id']}/archive", json={"notes": "TEST_T1 duplicate verified"})
        assert r.status_code == 200, r.text
        assert r.json()["status"] == "voided" and r.json()["archived"] is True
        rows = _ledger(sa, pc["id"])
        rev = [x for x in rows if x.get("void_of")]
        orig = [x for x in rows if not x.get("void_of")]
        assert len(orig) >= 1 and len(rev) == len(orig)
        assert all(x.get("voided") for x in orig)
        after = _bal(sa)
        for k in before:
            assert round(after[k], 2) == round(before[k], 2), (k, before[k], after[k])
        # archive again → no double reversal
        r2 = sa.post(f"{BASE_URL}/api/fin/paychecks/{pc['id']}/archive", json={"notes": "TEST_T1 archive again"})
        assert r2.status_code == 200
        assert len([x for x in _ledger(sa, pc["id"]) if x.get("void_of")]) == len(orig)
        assert _bal(sa)["checking"] == after["checking"]

    def test_archive_404(self, sa):
        r = sa.post(f"{BASE_URL}/api/fin/paychecks/nope-{uuid.uuid4()}/archive", json={"notes": "TEST_T1 missing one"})
        assert r.status_code == 404


class TestDelete:
    def test_delete_verified_no_cash(self, sa):
        before = _bal(sa)
        pc = _new(sa)
        assert sa.patch(f"{BASE_URL}/api/fin/paychecks/{pc['id']}/verify", json={"no_cash": True}).status_code == 200
        r = sa.post(f"{BASE_URL}/api/fin/paychecks/{pc['id']}/delete", json={"notes": "TEST_T1 delete duplicate"})
        assert r.status_code == 200, r.text
        assert r.json() == {"ok": True, "deleted": pc["id"]}
        assert sa.get(f"{BASE_URL}/api/fin/paychecks/{pc['id']}").status_code == 404
        log = mdb.fin_audit_log.find_one({"action": "paycheck_deleted", "paycheck_id": pc["id"]}, {"_id": 0})
        assert log and log["snapshot"]["id"] == pc["id"] and log["snapshot"]["status"] == "voided"
        assert log["note"] == "TEST_T1 delete duplicate"
        after = _bal(sa)
        for k in before:
            assert round(after[k], 2) == round(before[k], 2), (k, before[k], after[k])
        txns = list(mdb.fin_transactions.find({"reference_id": pc["id"]}, {"_id": 0}))
        assert len([t for t in txns if t.get("void_of")]) == len([t for t in txns if not t.get("void_of")]) >= 1

    def test_delete_pending_and_invoice_line_unlinked(self, sa):
        pc = _new(sa)
        lid = f"TEST_T1-line-{uuid.uuid4()}"
        mdb.fin_invoice_lines.insert_one({"id": lid, "invoice_id": "TEST_T1-none", "resident_id": RID, "paycheck_id": pc["id"], "line_pay": 1})
        try:
            r = sa.post(f"{BASE_URL}/api/fin/paychecks/{pc['id']}/delete", json={"notes": "TEST_T1 delete pending"})
            assert r.status_code == 200, r.text
            assert "paycheck_id" not in mdb.fin_invoice_lines.find_one({"id": lid})
            assert sa.get(f"{BASE_URL}/api/fin/paychecks/{pc['id']}").status_code == 404
        finally:
            mdb.fin_invoice_lines.delete_one({"id": lid})

    def test_delete_verified_with_petty_cash(self, sa):
        before = _bal(sa)
        accts = {a["id"]: a["balance"] for a in mdb.bank_accounts.find({}, {"_id": 0, "id": 1, "balance": 1})}
        pc = _new(sa, amt=round(random.uniform(5, 9), 2))
        v = sa.patch(f"{BASE_URL}/api/fin/paychecks/{pc['id']}/verify")
        assert v.status_code == 200, v.text
        reg = list(mdb.fin_cash_register.find({"ref": pc["id"]}, {"_id": 0}))
        assert reg, "normal verify posted no cash register rows"
        r = sa.post(f"{BASE_URL}/api/fin/paychecks/{pc['id']}/delete", json={"notes": "TEST_T1 delete with cash"})
        assert r.status_code == 200, r.text
        reg2 = list(mdb.fin_cash_register.find({"ref": pc["id"]}, {"_id": 0}))
        revs = [x for x in reg2 if x["kind"].endswith("_reversal")]
        assert len(revs) == len(reg), (reg, reg2)
        assert round(sum(x["amount"] for x in reg2), 2) == 0
        accts2 = {a["id"]: a["balance"] for a in mdb.bank_accounts.find({}, {"_id": 0, "id": 1, "balance": 1})}
        for k in {x["account_id"] for x in reg}:
            assert round(accts2[k], 2) == round(accts[k], 2), k
        after = _bal(sa)
        for k in before:
            assert round(after[k], 2) == round(before[k], 2), (k, before[k], after[k])

    def test_delete_archived_after_archive(self, sa):
        pc = _new(sa)
        assert sa.patch(f"{BASE_URL}/api/fin/paychecks/{pc['id']}/verify", json={"no_cash": True}).status_code == 200
        assert sa.post(f"{BASE_URL}/api/fin/paychecks/{pc['id']}/archive", json={"notes": "TEST_T1 archive first"}).status_code == 200
        n_rev = len([x for x in _ledger(sa, pc["id"]) if x.get("void_of")])
        assert sa.post(f"{BASE_URL}/api/fin/paychecks/{pc['id']}/delete", json={"notes": "TEST_T1 then delete"}).status_code == 200
        txns = list(mdb.fin_transactions.find({"reference_id": pc["id"], "void_of": {"$nin": [None, ""]}}))
        assert len(txns) == n_rev  # no second reversal
