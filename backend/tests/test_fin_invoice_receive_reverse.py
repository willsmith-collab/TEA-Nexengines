"""Iteration 82: employer payment receive + payment reversal on labor invoices. Uses TMPTEST copies only."""
import copy
import os
import uuid
from datetime import datetime, timedelta, timezone

import jwt
import pytest
import requests
from dotenv import dotenv_values
from pymongo import MongoClient

BASE_URL = os.environ["REACT_APP_BACKEND_URL"].rstrip("/")
ADMIN = {"email": "qa.sa@theexchangealliance.org", "password": "QaSuper2026!x"}
ENV = dotenv_values("/app/backend/.env")
DB = MongoClient(ENV["MONGO_URL"])[ENV["DB_NAME"]]
OVERPAID = ("68C62473", "B424DD66", "4A9CDD75")
TODAY = datetime.now(timezone.utc).strftime("%Y-%m-%d")


def _copy(src_query, tag):
    src = DB.fin_invoices.find_one(src_query, {"_id": 0})
    doc = copy.deepcopy(src)
    doc["id"] = str(uuid.uuid4())
    doc["invoice_number"] = f"TMPTEST{tag}{uuid.uuid4().hex[:4].upper()}"
    DB.fin_invoices.insert_one(dict(doc))
    return doc


@pytest.fixture(scope="module", autouse=True)
def cleanup():
    base = DB.fin_invoices.count_documents({"invoice_number": {"$not": {"$regex": "^TMPTEST"}}})
    snap = {n: DB.fin_invoices.find_one({"invoice_number": n}, {"_id": 0}) for n in OVERPAID}
    yield
    DB.fin_invoices.delete_many({"invoice_number": {"$regex": "^TMPTEST"}})
    assert DB.fin_invoices.count_documents({}) == base == 132
    for n in OVERPAID:
        assert DB.fin_invoices.find_one({"invoice_number": n}, {"_id": 0}) == snap[n]


@pytest.fixture(scope="module")
def h():
    r = requests.post(f"{BASE_URL}/api/auth/login", json=ADMIN, timeout=30)
    assert r.status_code == 200, r.text
    return {"Authorization": f"Bearer {r.json()['token']}"}


@pytest.fixture(scope="module")
def staff_h():
    u = DB.users.find_one({"role": {"$ne": "super_admin"}, "status": {"$ne": "disabled"}}, {"_id": 0, "id": 1, "email": 1})
    if not u:
        pytest.skip("no non-super account")
    tok = jwt.encode({"sub": u["id"], "email": u["email"], "type": "access",
                      "iat": int(datetime.now(timezone.utc).timestamp()),
                      "exp": datetime.now(timezone.utc) + timedelta(minutes=10)}, ENV["JWT_SECRET"], algorithm="HS256")
    return {"Authorization": f"Bearer {tok}"}


def _ftx():
    return DB.fin_transactions.count_documents({})


def _recv(h, iid, **kw):
    body = {"received_on": TODAY, "method": "check", "reference": "1234", "note": "TMPTEST note", **kw}
    return requests.post(f"{BASE_URL}/api/fin/invoices/{iid}/receive", json=body, headers=h, timeout=30)


def _rev(h, iid, idx, reason):
    return requests.post(f"{BASE_URL}/api/fin/invoices/{iid}/payments/{idx}/reverse", json={"reason": reason},
                         headers=h, timeout=30)


# --- Receive employer payment ---
class TestReceive:
    def test_receive_success_no_ledger(self, h):
        inv = _copy({"flow": "receivable", "status": "approved", "invoice_number": {"$not": {"$regex": "^TMPTEST"}}}, "R")
        before = _ftx()
        r = _recv(h, inv["id"], received_on="2026-10-01", method="ach", reference="ACH-77")
        assert r.status_code == 200, r.text
        d = r.json()
        assert d["status"] == "paid"
        assert d["paid_amount"] == inv["total_amount"]
        assert d["balance_due"] == 0
        assert d["pay_date"] == "2026-10-01"
        p = d["payments"][-1]
        assert p["method"] == "ach" and p["reference"] == "ACH-77" and p["amount"] == inv["total_amount"]
        assert p["txn_ids"] == [] and p["received_on"] == "2026-10-01" and p["memo"] == "TMPTEST note"
        assert "document_path" not in d
        assert _ftx() == before
        g = requests.get(f"{BASE_URL}/api/fin/invoices/{inv['id']}", headers=h, timeout=30).json()
        g = g.get("invoice", g)
        assert g["status"] == "paid"
        # second receive -> 409 (now paid)
        assert _recv(h, inv["id"]).status_code == 409

    def test_receive_default_memo(self, h):
        inv = _copy({"flow": "receivable", "status": "approved", "invoice_number": {"$not": {"$regex": "^TMPTEST"}}}, "M")
        r = _recv(h, inv["id"], note="  ", reference="  ")
        assert r.status_code == 200
        p = r.json()["payments"][-1]
        assert p["memo"] == "Employer payment received" and p["reference"] == ""

    def test_receive_bad_method(self, h):
        inv = _copy({"flow": "receivable", "status": "approved", "invoice_number": {"$not": {"$regex": "^TMPTEST"}}}, "B")
        assert _recv(h, inv["id"], method="bitcoin").status_code == 422
        assert _recv(h, inv["id"], received_on="2099-01-01").status_code == 422
        assert _recv(h, inv["id"], received_on="").status_code == 422
        # invoice untouched
        assert DB.fin_invoices.find_one({"id": inv["id"]})["status"] == "approved"

    def test_receive_garbage_date(self, h):
        """Date is only length/lexically checked — '0000-00-00' style garbage should be rejected."""
        inv = _copy({"flow": "receivable", "status": "approved", "invoice_number": {"$not": {"$regex": "^TMPTEST"}}}, "G")
        for bad in ("2026-13-45", "2026-02-31", "1111111111"):
            r = _recv(h, inv["id"], received_on=bad)
            assert r.status_code == 422, f"garbage date {bad} accepted: {r.status_code}"

    def test_receive_payable_409(self, h):
        inv = _copy({"flow": "payable"}, "P")
        DB.fin_invoices.update_one({"id": inv["id"]}, {"$set": {"status": "approved"}})
        assert _recv(h, inv["id"]).status_code == 409

    def test_receive_paid_409(self, h):
        inv = _copy({"flow": "receivable", "status": "paid", "invoice_number": {"$not": {"$regex": "^TMPTEST"}}}, "D")
        assert _recv(h, inv["id"]).status_code == 409

    def test_receive_404(self, h):
        assert _recv(h, "nope-" + uuid.uuid4().hex).status_code == 404

    def test_receive_non_super_403(self, staff_h):
        inv = _copy({"flow": "receivable", "status": "approved", "invoice_number": {"$not": {"$regex": "^TMPTEST"}}}, "S")
        assert _recv(staff_h, inv["id"]).status_code == 403

    def test_receive_no_auth(self):
        inv = _copy({"flow": "receivable", "status": "approved", "invoice_number": {"$not": {"$regex": "^TMPTEST"}}}, "N")
        assert _recv({}, inv["id"]).status_code in (401, 403)


# --- Reverse payment ---
class TestReverse:
    def test_reverse_duplicate_on_overpaid_copy(self, h):
        inv = _copy({"invoice_number": "68C62473"}, "O")
        before = _ftx()
        assert _rev(h, inv["id"], 1, "   ").status_code == 422
        assert _rev(h, inv["id"], 5, "dup").status_code == 404
        assert _rev(h, inv["id"], -1, "dup").status_code == 404
        r = _rev(h, inv["id"], 1, "Duplicate receipt from migration")
        assert r.status_code == 200, r.text
        d = r.json()
        assert d["paid_amount"] == 85.0 and d["balance_due"] == 0 and d["status"] == "paid"
        p = d["payments"][1]
        assert p["reversed"] is True and p["reverse_reason"] == "Duplicate receipt from migration"
        assert p["reversed_by"]["email"] == ADMIN["email"] and p["reversed_at"]
        assert d["payments"][0].get("reversed") is not True
        assert _rev(h, inv["id"], 1, "again").status_code == 409
        assert _ftx() == before
        # reverse the remaining one -> flips to approved
        r = _rev(h, inv["id"], 0, "Test full reversal")
        assert r.status_code == 200
        d = r.json()
        assert d["paid_amount"] == 0 and d["status"] == "approved" and d["balance_due"] == 85.0

    def test_receive_then_reverse_roundtrip(self, h):
        inv = _copy({"flow": "receivable", "status": "approved", "invoice_number": {"$not": {"$regex": "^TMPTEST"}}}, "T")
        d = _recv(h, inv["id"]).json()
        idx = len(d["payments"]) - 1
        r = _rev(h, inv["id"], idx, "Check bounced")
        assert r.status_code == 200
        d = r.json()
        assert d["status"] == "approved" and d["paid_amount"] == 0
        # can be received again after reversal
        r = _recv(h, inv["id"], method="wire", reference="W1")
        assert r.status_code == 200 and r.json()["status"] == "paid"

    def test_reverse_missing_reason_field(self, h):
        inv = _copy({"invoice_number": "68C62473"}, "F")
        r = requests.post(f"{BASE_URL}/api/fin/invoices/{inv['id']}/payments/1/reverse", json={}, headers=h, timeout=30)
        assert r.status_code == 422

    def test_reverse_non_super_403(self, staff_h):
        inv = _copy({"invoice_number": "68C62473"}, "X")
        assert _rev(staff_h, inv["id"], 1, "dup").status_code == 403
