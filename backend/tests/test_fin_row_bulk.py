# Iteration 121: SA group archive / delete for resident Financial tab money lists (ledger, savings, expense)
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
RID = "74490b99-3db6-46ea-b815-2989fe133349"  # Z-Tim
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
    db.fin_transactions.delete_many({"$or": [{"id": {"$in": CREATED["tx"]}}, {"reference_id": {"$in": sav}}, {"description": {"$regex": "^TEST_"}, "resident_id": RID}]})
    db.fin_savings_requests.delete_many({"id": {"$in": sav}})
    db.fin_resident_expenses.delete_many({"id": {"$in": CREATED["exp"]}})
    db.sys_deletion_log.delete_many({"kind": {"$regex": "^fin_row_"}, "row.resident_id": RID,
                                     "$or": [{"row.description": {"$regex": "^TEST_"}}, {"row.reason": {"$regex": "^TEST_"}}, {"row.note": {"$regex": "^TEST_"}}]})
    from pymongo import MongoClient as _M  # noqa
    rebuild = subprocess.run(["python3", "-c", f"import asyncio,os;from motor.motor_asyncio import AsyncIOMotorClient as C;from dotenv import load_dotenv;load_dotenv('.env');from finance_engine.row_admin import rebuild_balances as r;asyncio.run(r(C(os.environ['MONGO_URL'])[os.environ['DB_NAME']],'{RID}'))"],
                             cwd="/app/backend", capture_output=True, text=True)
    print("rebuild:", rebuild.returncode, rebuild.stderr[-300:])


def bal(H):
    return requests.get(f"{B}/fin/residents/{RID}/balances", headers=H).json()["balances"]


def post_tx(H, amt, bucket="checking", direction="credit"):
    r = requests.post(f"{B}/fin/transactions", headers=H, json={"resident_id": RID, "type": "deposit", "bucket": bucket, "amount": amt,
                                                                 "direction": direction, "description": f"TEST_bulk_{uuid.uuid4().hex[:5]}"})
    assert r.status_code == 201, r.text
    CREATED["tx"].append(r.json()["id"])
    return r.json()


def mk_expense(note="TEST_bexp"):
    xid = str(uuid.uuid4())
    db.fin_resident_expenses.insert_one({"id": xid, "resident_id": RID, "amount": 12.5, "category": "food", "note": note,
                                         "spent_on": "2026-01-10", "source": "life_pass_app", "created_at": "2026-01-10T00:00:00+00:00"})
    CREATED["exp"].append(xid)
    return xid


def mk_savings(H, amt=5):
    r = requests.post(f"{B}/fin/savings/requests", headers=H, json={"resident_id": RID, "request_type": "withdrawal", "amount": amt, "reason": "TEST_bsav"})
    if r.status_code == 422 and "request_type" in r.text:
        r = requests.post(f"{B}/fin/savings/requests", headers=H, json={"resident_id": RID, "request_type": "emergency", "amount": amt, "reason": "TEST_bsav"})
    assert r.status_code == 201, r.text
    CREATED["sav"].append(r.json()["id"])
    return r.json()["id"]


class TestBulkPermissions:
    def test_non_sa_forbidden(self, H, NH):
        t = post_tx(H, 2)
        r = requests.post(f"{B}/fin/rows/ledger/bulk-archive", headers=NH, json={"ids": [t["id"]], "reason": "x"})
        assert r.status_code == 403, r.text
        r = requests.post(f"{B}/fin/rows/ledger/bulk-delete", headers=NH, json={"ids": [t["id"]], "confirm": "DELETE"})
        assert r.status_code == 403, r.text
        r = requests.post(f"{B}/fin/rows/ledger/bulk-delete", headers=NH, json={"ids": [t["id"]]})
        print("non-SA bulk-delete w/o DELETE ->", r.status_code)
        assert r.status_code in (403, 422)
        assert db.fin_transactions.find_one({"id": t["id"]}) and not db.fin_transactions.find_one({"id": t["id"]}).get("archived")

    def test_validation(self, H):
        assert requests.post(f"{B}/fin/rows/ledger/bulk-archive", headers=H, json={"ids": []}).status_code == 422
        assert requests.post(f"{B}/fin/rows/bogus/bulk-archive", headers=H, json={"ids": ["a"]}).status_code == 404
        assert requests.post(f"{B}/fin/rows/ledger/bulk-archive", headers=H, json={"ids": [f"nope-{uuid.uuid4()}"]}).json()["archived"] == 0
        r = requests.post(f"{B}/fin/rows/bogus/bulk-delete", headers=H, json={"ids": ["a"], "confirm": "DELETE"})
        print("bogus kind bulk-delete ->", r.status_code, r.text[:100])
        assert r.status_code == 404


class TestBulkLedger:
    def test_bulk_archive_then_delete(self, H):
        before = bal(H)["checking"]
        a, b, c = post_tx(H, 10), post_tx(H, 20), post_tx(H, 1)
        assert bal(H)["checking"] == round(before + 31, 2)
        r = requests.post(f"{B}/fin/rows/ledger/bulk-archive", headers=H, json={"ids": [a["id"], b["id"]], "reason": "TEST_grp"})
        assert r.status_code == 200, r.text
        assert r.json()["archived"] == 2
        assert bal(H)["checking"] == round(before + 1, 2)
        for i in (a["id"], b["id"]):
            row = db.fin_transactions.find_one({"id": i})
            assert row["archived"] is True and row["excluded_from_balance"] is True and row["archive_reason"] == "TEST_grp"
        assert db.fin_transactions.find_one({"id": c["id"]})["balance_after"] == round(before + 1, 2)
        # skip already-archived
        r = requests.post(f"{B}/fin/rows/ledger/bulk-archive", headers=H, json={"ids": [a["id"], b["id"], c["id"]]})
        assert r.json()["archived"] == 1
        assert bal(H)["checking"] == before
        # delete needs DELETE
        assert requests.post(f"{B}/fin/rows/ledger/bulk-delete", headers=H, json={"ids": [a["id"]]}).status_code == 422
        assert requests.post(f"{B}/fin/rows/ledger/bulk-delete", headers=H, json={"ids": [a["id"]], "confirm": "delete"}).status_code == 422
        assert db.fin_transactions.find_one({"id": a["id"]})
        # unarchive c then bulk delete all three (+ a missing id)
        requests.post(f"{B}/fin/rows/ledger/{c['id']}/unarchive", headers=H, json={})
        assert bal(H)["checking"] == round(before + 1, 2)
        r = requests.post(f"{B}/fin/rows/ledger/bulk-delete", headers=H, json={"ids": [a["id"], b["id"], c["id"], f"nope-{uuid.uuid4()}"], "confirm": "DELETE"})
        assert r.status_code == 200, r.text
        assert r.json()["deleted"] == 3
        assert db.fin_transactions.count_documents({"id": {"$in": [a["id"], b["id"], c["id"]]}}) == 0
        assert db.sys_deletion_log.count_documents({"kind": "fin_row_ledger", "row.id": {"$in": [a["id"], b["id"], c["id"]]}}) == 3
        assert bal(H)["checking"] == before


class TestBulkSavings:
    def test_bulk_savings(self, H):
        post_tx(H, 40, bucket="savings")
        before = bal(H)["savings"]
        s1, s2 = mk_savings(H, 5), mk_savings(H, 7)
        assert requests.patch(f"{B}/fin/savings/requests/{s1}/approve", headers=H, json={}).status_code == 200
        assert bal(H)["savings"] == round(before - 5, 2)
        r = requests.post(f"{B}/fin/rows/savings/bulk-archive", headers=H, json={"ids": [s1, s2], "reason": "TEST_s"})
        assert r.status_code == 200 and r.json()["archived"] == 2
        assert bal(H)["savings"] == before
        assert all(t["excluded_from_balance"] for t in db.fin_transactions.find({"reference_id": s1}))
        lst = [x["id"] for x in requests.get(f"{B}/fin/savings/requests", headers=H, params={"resident_id": RID, "view": "archived"}).json()["requests"]]
        assert s1 in lst and s2 in lst
        r = requests.post(f"{B}/fin/rows/savings/bulk-delete", headers=H, json={"ids": [s1, s2], "confirm": "DELETE"})
        assert r.status_code == 200 and r.json()["deleted"] == 2
        assert db.fin_savings_requests.count_documents({"id": {"$in": [s1, s2]}}) == 0
        assert db.fin_transactions.count_documents({"reference_id": s1}) == 0
        assert db.sys_deletion_log.count_documents({"kind": "fin_row_savings", "row.id": {"$in": [s1, s2]}}) == 2
        assert bal(H)["savings"] == before


class TestBulkExpense:
    def test_bulk_expense(self, H):
        x1, x2 = mk_expense(), mk_expense()
        lst = lambda v: {x["id"] for x in requests.get(f"{B}/lp/residents/{RID}/financial/expenses", headers=H, params={"view": v}).json()["expenses"]}
        assert {x1, x2} <= lst("active")
        r = requests.post(f"{B}/fin/rows/expense/bulk-archive", headers=H, json={"ids": [x1, x2]})
        assert r.status_code == 200 and r.json()["archived"] == 2
        assert not ({x1, x2} & lst("active")) and {x1, x2} <= lst("archived")
        r = requests.post(f"{B}/fin/rows/expense/bulk-delete", headers=H, json={"ids": [x1, x2], "confirm": "DELETE"})
        assert r.status_code == 200 and r.json()["deleted"] == 2
        assert not ({x1, x2} & lst("all"))
        assert db.sys_deletion_log.count_documents({"kind": "fin_row_expense", "row.id": {"$in": [x1, x2]}}) == 2
