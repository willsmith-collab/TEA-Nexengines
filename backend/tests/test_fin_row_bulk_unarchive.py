# Iteration 122: SA bulk-unarchive (ledger/savings/expense) + bulk-archive acts only on given ids. Uses test resident Z-WILL only.
import os
import subprocess
import uuid

import pytest
import requests
from dotenv import load_dotenv
from pymongo import MongoClient

load_dotenv("/app/frontend/.env")
load_dotenv("/app/backend/.env")
B = os.environ["REACT_APP_BACKEND_URL"].rstrip("/") + "/api"
RID = "a142a15d-3913-4c9c-820c-ed389613c8d9"  # Z-WILL SMITH
db = MongoClient(os.environ["MONGO_URL"])[os.environ["DB_NAME"]]
CREATED = {"tx": [], "sav": [], "exp": []}


@pytest.fixture(scope="module")
def H():
    r = requests.post(f"{B}/auth/login", json={"email": "qa.sa@theexchangealliance.org", "password": "QaSuper2026!x"})
    if r.status_code != 200:
        pytest.skip("SA login failed")
    d = r.json()
    return {"Authorization": f"Bearer {d.get('token') or d.get('access_token')}"}


@pytest.fixture(scope="module")
def NH():
    tok = subprocess.run(["python3", "-c", "from server import create_access_token; print(create_access_token('34b698b8-6cfc-4315-878b-fcc251d7c31c','heather@theexchangealliance.com'))"],
                         cwd="/app/backend", capture_output=True, text=True).stdout.strip().splitlines()[-1]
    return {"Authorization": f"Bearer {tok}"}


@pytest.fixture(scope="module", autouse=True)
def cleanup():
    yield
    sav = CREATED["sav"]
    db.fin_transactions.delete_many({"$or": [{"id": {"$in": CREATED["tx"]}}, {"reference_id": {"$in": sav}}]})
    db.fin_savings_requests.delete_many({"id": {"$in": sav}})
    db.fin_resident_expenses.delete_many({"id": {"$in": CREATED["exp"]}})
    subprocess.run(["python3", "-c", f"import asyncio,os;from motor.motor_asyncio import AsyncIOMotorClient as C;from dotenv import load_dotenv;load_dotenv('.env');from finance_engine.row_admin import rebuild_balances as r;asyncio.run(r(C(os.environ['MONGO_URL'])[os.environ['DB_NAME']],'{RID}'))"],
                   cwd="/app/backend", capture_output=True, text=True)


def bal(H):
    return requests.get(f"{B}/fin/residents/{RID}/balances", headers=H).json()["balances"]


def post_tx(H, amt, bucket="checking"):
    r = requests.post(f"{B}/fin/transactions", headers=H, json={"resident_id": RID, "type": "deposit", "bucket": bucket, "amount": amt,
                                                                 "direction": "credit", "description": f"TEST_bu_{uuid.uuid4().hex[:5]}"})
    assert r.status_code == 201, r.text
    CREATED["tx"].append(r.json()["id"])
    return r.json()["id"]


def mk_expense():
    xid = str(uuid.uuid4())
    db.fin_resident_expenses.insert_one({"id": xid, "resident_id": RID, "amount": 3.5, "category": "food", "note": "TEST_bu_exp",
                                         "spent_on": "2026-01-10", "source": "life_pass_app", "created_at": "2026-01-10T00:00:00+00:00"})
    CREATED["exp"].append(xid)
    return xid


def mk_savings(H, amt):
    r = requests.post(f"{B}/fin/savings/requests", headers=H, json={"resident_id": RID, "request_type": "withdrawal", "amount": amt, "reason": "TEST_bu_sav"})
    if r.status_code != 201:
        r = requests.post(f"{B}/fin/savings/requests", headers=H, json={"resident_id": RID, "request_type": "emergency", "amount": amt, "reason": "TEST_bu_sav"})
    assert r.status_code == 201, r.text
    CREATED["sav"].append(r.json()["id"])
    return r.json()["id"]


class TestPermsValidation:
    def test_non_sa_403(self, H, NH):
        a = post_tx(H, 1)
        requests.post(f"{B}/fin/rows/ledger/bulk-archive", headers=H, json={"ids": [a]})
        r = requests.post(f"{B}/fin/rows/ledger/bulk-unarchive", headers=NH, json={"ids": [a]})
        assert r.status_code == 403, r.text
        assert db.fin_transactions.find_one({"id": a})["archived"] is True
        assert requests.post(f"{B}/fin/rows/ledger/bulk-unarchive", headers=H, json={"ids": [a]}).json()["unarchived"] == 1

    def test_unknown_kind_and_empty(self, H):
        assert requests.post(f"{B}/fin/rows/bogus/bulk-unarchive", headers=H, json={"ids": ["x"]}).status_code == 404
        assert requests.post(f"{B}/fin/rows/ledger/bulk-unarchive", headers=H, json={"ids": []}).status_code == 422
        assert requests.post(f"{B}/fin/rows/ledger/bulk-unarchive", headers=H, json={"ids": [f"nope-{uuid.uuid4()}"]}).json()["unarchived"] == 0

    def test_no_auth_401(self):
        assert requests.post(f"{B}/fin/rows/ledger/bulk-unarchive", json={"ids": ["x"]}).status_code in (401, 403)


class TestLedger:
    def test_archive_only_given_then_unarchive_subset(self, H):
        before = bal(H)["checking"]
        a, b, c, d = post_tx(H, 10), post_tx(H, 20), post_tx(H, 30), post_tx(H, 0.5)
        assert bal(H)["checking"] == round(before + 60.5, 2)
        r = requests.post(f"{B}/fin/rows/ledger/bulk-archive", headers=H, json={"ids": [a, b, c], "reason": "TEST_r"})
        assert r.json()["archived"] == 3
        assert not db.fin_transactions.find_one({"id": d}).get("archived")  # untouched
        assert bal(H)["checking"] == round(before + 0.5, 2)
        # unarchive only a + c; also pass active d (should be skipped)
        r = requests.post(f"{B}/fin/rows/ledger/bulk-unarchive", headers=H, json={"ids": [a, c, d]})
        assert r.status_code == 200 and r.json() == {"ok": True, "unarchived": 2}
        assert bal(H)["checking"] == round(before + 40.5, 2)
        ra, rb = db.fin_transactions.find_one({"id": a}), db.fin_transactions.find_one({"id": b})
        assert ra["archived"] is False and ra["excluded_from_balance"] is False and "archive_reason" not in ra and "row_archived" not in ra
        assert rb["archived"] is True and rb["excluded_from_balance"] is True
        # balance_after rebuilt on the latest row
        assert db.fin_transactions.find_one({"id": d})["balance_after"] == round(before + 40.5, 2)
        # archived view lists only b among ours
        arch = {t["id"] for t in requests.get(f"{B}/fin/residents/{RID}/ledger", headers=H, params={"view": "archived", "page_size": 200}).json().get("items", [])}
        assert b in arch and a not in arch and c not in arch
        # repeat unarchive is idempotent
        assert requests.post(f"{B}/fin/rows/ledger/bulk-unarchive", headers=H, json={"ids": [a, c]}).json()["unarchived"] == 0
        requests.post(f"{B}/fin/rows/ledger/bulk-unarchive", headers=H, json={"ids": [b]})
        assert bal(H)["checking"] == round(before + 60.5, 2)


class TestSavings:
    def test_savings_unarchive_restores_linked_tx(self, H):
        post_tx(H, 30, bucket="savings")
        before = bal(H)["savings"]
        s1, s2 = mk_savings(H, 4), mk_savings(H, 6)
        assert requests.patch(f"{B}/fin/savings/requests/{s1}/approve", headers=H, json={}).status_code == 200
        assert bal(H)["savings"] == round(before - 4, 2)
        assert requests.post(f"{B}/fin/rows/savings/bulk-archive", headers=H, json={"ids": [s1, s2]}).json()["archived"] == 2
        assert bal(H)["savings"] == before
        r = requests.post(f"{B}/fin/rows/savings/bulk-unarchive", headers=H, json={"ids": [s1]})
        assert r.json()["unarchived"] == 1
        assert bal(H)["savings"] == round(before - 4, 2)
        assert all(not t.get("excluded_from_balance") for t in db.fin_transactions.find({"reference_id": s1}))
        assert db.fin_savings_requests.find_one({"id": s2})["archived"] is True


class TestExpense:
    def test_expense_unarchive_subset(self, H):
        x1, x2, x3 = mk_expense(), mk_expense(), mk_expense()
        lst = lambda v: {x["id"] for x in requests.get(f"{B}/lp/residents/{RID}/financial/expenses", headers=H, params={"view": v}).json()["expenses"]}
        assert requests.post(f"{B}/fin/rows/expense/bulk-archive", headers=H, json={"ids": [x1, x2]}).json()["archived"] == 2
        assert x3 in lst("active") and {x1, x2} <= lst("archived")
        assert requests.post(f"{B}/fin/rows/expense/bulk-unarchive", headers=H, json={"ids": [x2]}).json()["unarchived"] == 1
        act, arc = lst("active"), lst("archived")
        assert {x2, x3} <= act and x1 in arc and x2 not in arc
