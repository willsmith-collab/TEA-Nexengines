# Transactions page: SA edit (PATCH /finance/transactions/{id}), audit log, reserve sync, custom categories
import os
import uuid
import time
from datetime import datetime, timezone, timedelta

import jwt
import pytest
import requests
from pymongo import MongoClient
from dotenv import load_dotenv

load_dotenv("/app/frontend/.env")
load_dotenv("/app/backend/.env")
BASE_URL = os.environ.get("REACT_APP_BACKEND_URL").rstrip("/")
API = f"{BASE_URL}/api"
mdb = MongoClient(os.environ["MONGO_URL"])[os.environ["DB_NAME"]]
PARTNER_ID = "test-partner-txedit-0001"
PARTNER_EMAIL = "test.partner.txedit@theexchangealliance.org"


def _signin(ident, pin):
    r = requests.post(f"{API}/auth/sign-in", json={"identifier": ident, "pin": pin}, timeout=30)
    assert r.status_code == 200, r.text
    return {"Authorization": f"Bearer {r.json()['token']}"}


@pytest.fixture(scope="module")
def sa():
    return _signin("qa.sa@theexchangealliance.org", "246810")


@pytest.fixture(scope="module")
def staff():
    return _signin("test.staffdocs@theexchangealliance.org", "975310")


@pytest.fixture(scope="module")
def partner():
    # temp TEST_ user with role 'partner' (none exist in DB); token minted directly
    mdb.users.update_one({"id": PARTNER_ID}, {"$set": {"id": PARTNER_ID, "email": PARTNER_EMAIL, "name": "TEST_Partner TxEdit",
                                                       "role": "partner", "status": "active"}}, upsert=True)
    tok = jwt.encode({"sub": PARTNER_ID, "email": PARTNER_EMAIL, "type": "access", "iat": int(time.time()),
                      "exp": datetime.now(timezone.utc) + timedelta(hours=2)}, os.environ["JWT_SECRET"], algorithm="HS256")
    yield {"Authorization": f"Bearer {tok}"}
    mdb.users.delete_one({"id": PARTNER_ID})


@pytest.fixture(scope="module")
def tx(sa):
    r = requests.post(f"{API}/finance/transactions", headers=sa, json={"amount": 400, "direction": "in", "date": "2026-01-02",
                                                                         "name": "TEST_txedit income", "category": "other_income"})
    assert r.status_code == 200, r.text
    t = r.json()["transaction"]
    yield t
    requests.delete(f"{API}/finance/transactions/{t['id']}", headers=sa)


@pytest.fixture(scope="module", autouse=True)
def cleanup_cats():
    yield
    mdb.fin_tx_categories.delete_many({"label": {"$regex": "^TEST_PYT"}})


class TestPermissions:
    def test_partner_403(self, partner, tx):
        r = requests.patch(f"{API}/finance/transactions/{tx['id']}", headers=partner, json={"name": "TEST_x"})
        assert r.status_code == 403

    def test_staff_403(self, staff, tx):
        r = requests.patch(f"{API}/finance/transactions/{tx['id']}", headers=staff, json={"name": "TEST_x"})
        assert r.status_code == 403

    def test_partner_can_list(self, partner):
        r = requests.get(f"{API}/finance/transactions", headers=partner)
        assert r.status_code == 200

    def test_cat_partner_staff_403(self, partner, staff):
        for h in (partner, staff):
            r = requests.post(f"{API}/finance/transaction-categories", headers=h, json={"label": "TEST_PYT nope", "direction": "in"})
            assert r.status_code == 403


class TestEdit:
    def test_validation(self, sa, tx):
        r = requests.patch(f"{API}/finance/transactions/{tx['id']}", headers=sa, json={"name": "   "})
        assert r.status_code == 422
        r = requests.patch(f"{API}/finance/transactions/{tx['id']}", headers=sa, json={"category": "operating"})
        assert r.status_code == 422
        r = requests.patch(f"{API}/finance/transactions/{tx['id']}", headers=sa, json={"source": ""})
        assert r.status_code == 422
        r = requests.patch(f"{API}/finance/transactions/does-not-exist", headers=sa, json={"name": "TEST_x"})
        assert r.status_code == 404

    def test_edit_logs_and_reserve(self, sa, tx):
        hold = mdb.fin_reserve_movements.find_one({"source_tx_id": tx["id"], "type": "hold"})
        assert hold and hold["amount"] == 40.0
        body = {"name": "TEST_txedit income v2", "amount": 555.55, "source": "grant", "category": "consultation"}
        r = requests.patch(f"{API}/finance/transactions/{tx['id']}", headers=sa, json=body)
        assert r.status_code == 200, r.text
        d = r.json()
        assert d["name"] == body["name"] and d["amount"] == 555.55 and d["source"] == "grant" and d["category"] == "consultation"
        assert "_id" not in d
        hold = mdb.fin_reserve_movements.find_one({"source_tx_id": tx["id"], "type": "hold"})
        assert hold["amount"] in (55.55, 55.56) and hold["source_amount"] == 555.55
        a = mdb.sys_console_audit.find_one({"target_kind": "transaction", "target_id": tx["id"]}, sort=[("at", -1)])
        assert a and a["actor"]["email"] == "qa.sa@theexchangealliance.org" and a["at"]
        assert a["changes"]["amount"] == {"from": 400.0, "to": 555.55}
        assert a["changes"]["name"]["from"] == "TEST_txedit income"
        assert a["changes"]["source"] == {"from": "manual", "to": "grant"}
        assert a["changes"]["category"] == {"from": "Other Income", "to": "Consultation Fee"}
        # persisted via GET
        items = requests.get(f"{API}/finance/transactions?search=TEST_txedit", headers=sa).json()["items"]
        assert any(i["id"] == tx["id"] and i["amount"] == 555.55 for i in items)

    def test_noop_writes_no_audit(self, sa, tx):
        n = mdb.sys_console_audit.count_documents({"target_kind": "transaction", "target_id": tx["id"]})
        r = requests.patch(f"{API}/finance/transactions/{tx['id']}", headers=sa, json={"name": "TEST_txedit income v2", "amount": 555.55})
        assert r.status_code == 200
        assert mdb.sys_console_audit.count_documents({"target_kind": "transaction", "target_id": tx["id"]}) == n

    def test_audit_api_shows_entry(self, sa, tx):
        r = requests.get(f"{API}/console/audit?limit=300", headers=sa)
        assert r.status_code == 200
        assert any(e.get("target_id") == tx["id"] and e.get("target_kind") == "transaction" for e in r.json()["entries"])


class TestCategories:
    def test_create_dup_and_list(self, sa, tx):
        label = f"TEST_PYT Cat {uuid.uuid4().hex[:5]}"
        r = requests.post(f"{API}/finance/transaction-categories", headers=sa, json={"label": label, "direction": "in"})
        assert r.status_code == 201, r.text
        key = r.json()["key"]
        assert r.json()["direction"] == "in" and "_id" not in r.json()
        r2 = requests.post(f"{API}/finance/transaction-categories", headers=sa, json={"label": label.lower(), "direction": "out"})
        assert r2.status_code == 409
        r3 = requests.post(f"{API}/finance/transaction-categories", headers=sa, json={"label": "Operating", "direction": "out"})
        assert r3.status_code == 409
        r4 = requests.post(f"{API}/finance/transaction-categories", headers=sa, json={"label": "TEST_PYT bad", "direction": "x"})
        assert r4.status_code in (400, 422)
        g = requests.get(f"{API}/finance/transactions?limit=5", headers=sa).json()
        assert g["category_groups"]["in"][key] == label and key not in g["category_groups"]["out"]
        assert g["categories"][key] == label
        assert {"manual", "csv_import", "bill_pay"} <= set(g["sources"])
        # assign it to income tx works, to expense fails
        assert requests.patch(f"{API}/finance/transactions/{tx['id']}", headers=sa, json={"category": key}).status_code == 200
        assert requests.patch(f"{API}/finance/transactions/{tx['id']}", headers=sa, json={"category": key, "direction": "out"}).status_code == 422
