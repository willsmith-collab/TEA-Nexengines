# LOC tile fix: /api/fin/residents/{rid}/balances.line_of_credit_total == /api/fin/flow/dues/{rid}.line_of_credit
import os
import time
from datetime import datetime, timezone

import pytest
import requests
from pymongo import MongoClient

BASE_URL = os.environ.get("REACT_APP_BACKEND_URL", "").rstrip("/")
if not BASE_URL:
    for ln in open("/app/frontend/.env"):
        if ln.startswith("REACT_APP_BACKEND_URL="):
            BASE_URL = ln.split("=", 1)[1].strip().rstrip("/")
ENV = dict(ln.strip().split("=", 1) for ln in open("/app/backend/.env") if "=" in ln and not ln.startswith("#"))
MONGO_URL, DB_NAME = ENV["MONGO_URL"].strip('"'), ENV["DB_NAME"].strip('"')
RID = "7e57ead0-0000-4000-8000-00000000a001"
TX = "TEST-locfix-1"


@pytest.fixture(scope="module")
def s():
    r = requests.post(f"{BASE_URL}/api/auth/sign-in", json={"identifier": "qa.sa@theexchangealliance.org", "pin": "246810"})
    if r.status_code != 200:
        pytest.skip(f"login failed {r.status_code}")
    tok = r.json().get("token") or r.json().get("access_token")
    ss = requests.Session()
    ss.headers.update({"Authorization": f"Bearer {tok}"})
    return ss


@pytest.fixture(scope="module")
def db():
    c = MongoClient(MONGO_URL)
    yield c[DB_NAME]
    c[DB_NAME].fin_transactions.delete_many({"id": TX})


def get_both(s, rid):
    t = time.time()
    b = s.get(f"{BASE_URL}/api/fin/residents/{rid}/balances")
    el = time.time() - t
    d = s.get(f"{BASE_URL}/api/fin/flow/dues/{rid}")
    assert b.status_code == 200, b.text
    assert d.status_code == 200, d.text
    return b.json(), d.json(), el


class TestLocTile:
    state = {}

    def test_baseline(self, s, db):
        db.fin_transactions.delete_many({"id": TX})
        b, d, el = get_both(s, RID)
        print("baseline", b["balances"].get("loan"), b["line_of_credit_total"], d["line_of_credit"], f"{el:.2f}s")
        assert "line_of_credit_total" in b
        assert b["line_of_credit_total"] == d["line_of_credit"]
        assert el < 1.5
        self.state["loan0"] = b["balances"].get("loan")
        self.state["loc0"] = b["line_of_credit_total"]

    def test_mismatch_simulated(self, s, db):
        db.fin_transactions.insert_one({"id": TX, "resident_id": RID, "bucket": "loan", "direction": "debit", "amount": 300,
                                        "type": "transfer", "reference_type": "week_loc", "description": "TEST loc mismatch",
                                        "created_at": datetime.now(timezone.utc).isoformat()})
        b, d, el = get_both(s, RID)
        print("after insert", b["balances"].get("loan"), b["line_of_credit_total"], d["line_of_credit"], f"{el:.2f}s")
        assert round(b["balances"]["loan"] - self.state["loan0"], 2) == -300
        assert b["line_of_credit_total"] == d["line_of_credit"]
        assert el < 1.5

    def test_cleanup_restores(self, s, db):
        db.fin_transactions.delete_many({"id": TX})
        assert db.fin_transactions.count_documents({"id": TX}) == 0
        b, d, _ = get_both(s, RID)
        assert b["balances"].get("loan") == self.state["loan0"]
        assert b["line_of_credit_total"] == d["line_of_credit"] == self.state["loc0"]


def test_real_residents_spotcheck(s, db):
    ids = [r["id"] for r in db.re_residents.find({"status": "active", "is_test": {"$ne": True}, "id": {"$ne": RID}}, {"_id": 0, "id": 1}).limit(3)]
    assert ids
    for rid in ids:
        b, d, el = get_both(s, rid)
        print(rid, b["balances"].get("loan"), b["line_of_credit_total"], d["line_of_credit"], f"{el:.2f}s")
        assert b["line_of_credit_total"] == d["line_of_credit"]
        assert el < 1.5


def test_inactive_resident_falls_back(s, db):
    r = db.re_residents.find_one({"status": {"$ne": "active"}, "is_test": {"$ne": True}}, {"_id": 0, "id": 1})
    if not r:
        pytest.skip("no inactive resident")
    b = s.get(f"{BASE_URL}/api/fin/residents/{r['id']}/balances")
    assert b.status_code == 200, b.text
    assert "line_of_credit_total" in b.json()
