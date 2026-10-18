# Iteration 118: SA row tools on resident Financial tab — edit / archive / unarchive / hard delete for ledger, savings, expense rows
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
    db.sys_deletion_log.delete_many({"kind": {"$regex": "^fin_row_"}, "row.resident_id": RID, "by": {"$exists": True}, "at": {"$exists": True},
                                     "$or": [{"row.description": {"$regex": "^TEST_"}}, {"row.reason": {"$regex": "^TEST_"}}, {"row.note": {"$regex": "^TEST_"}}]})


def bal(H):
    return requests.get(f"{B}/fin/residents/{RID}/balances", headers=H).json()["balances"]


def ledger(H, view="active"):
    return requests.get(f"{B}/fin/residents/{RID}/ledger", headers=H, params={"view": view, "page_size": 200}).json()["items"]


def post_tx(H, amt, bucket="checking", direction="credit"):
    r = requests.post(f"{B}/fin/transactions", headers=H, json={"resident_id": RID, "type": "deposit", "bucket": bucket, "amount": amt,
                                                                 "direction": direction, "description": f"TEST_row_{uuid.uuid4().hex[:5]}"})
    assert r.status_code == 201, r.text
    CREATED["tx"].append(r.json()["id"])
    return r.json()


def mk_expense(note="TEST_exp"):
    xid = str(uuid.uuid4())
    db.fin_resident_expenses.insert_one({"id": xid, "resident_id": RID, "amount": 12.5, "category": "food", "note": note,
                                         "spent_on": "2026-01-10", "source": "life_pass_app", "created_at": "2026-01-10T00:00:00+00:00"})
    CREATED["exp"].append(xid)
    return xid


class TestPermissions:
    def test_non_sa_forbidden_all_verbs(self, H, NH):
        t = post_tx(H, 5)
        assert requests.patch(f"{B}/fin/rows/ledger/{t['id']}", headers=NH, json={"amount": 6}).status_code == 403
        assert requests.post(f"{B}/fin/rows/ledger/{t['id']}/archive", headers=NH, json={}).status_code == 403
        assert requests.post(f"{B}/fin/rows/ledger/{t['id']}/unarchive", headers=NH, json={}).status_code == 403
        assert requests.delete(f"{B}/fin/rows/ledger/{t['id']}", headers=NH, params={"confirm": "DELETE"}).status_code == 403
        assert db.fin_transactions.find_one({"id": t["id"]})["amount"] == 5

    def test_unknown_kind_and_missing(self, H):
        assert requests.patch(f"{B}/fin/rows/paycheckz/abc", headers=H, json={"amount": 1}).status_code == 404
        assert requests.patch(f"{B}/fin/rows/ledger/nope-{uuid.uuid4()}", headers=H, json={"amount": 1}).status_code == 404


class TestLedger:
    def test_edit_rebuilds_balance(self, H):
        before = bal(H)["checking"]
        t1 = post_tx(H, 10)
        t2 = post_tx(H, 3)
        assert bal(H)["checking"] == round(before + 13, 2)
        r = requests.patch(f"{B}/fin/rows/ledger/{t1['id']}", headers=H, json={"amount": 20, "description": "TEST_edited"})
        assert r.status_code == 200, r.text
        d = r.json()
        assert d["amount"] == 20 and d["description"] == "TEST_edited"
        assert d["edit_history"][-1]["before"]["amount"] == 10
        assert bal(H)["checking"] == round(before + 23, 2)
        row2 = db.fin_transactions.find_one({"id": t2["id"]})
        assert row2["balance_after"] == round(before + 23, 2)
        # direction flip
        r = requests.patch(f"{B}/fin/rows/ledger/{t1['id']}", headers=H, json={"direction": "debit"})
        assert r.status_code == 200
        assert bal(H)["checking"] == round(before - 17, 2)
        assert requests.patch(f"{B}/fin/rows/ledger/{t1['id']}", headers=H, json={"direction": "sideways"}).status_code == 422
        assert requests.patch(f"{B}/fin/rows/ledger/{t1['id']}", headers=H, json={}).status_code == 422
        assert requests.patch(f"{B}/fin/rows/ledger/{t1['id']}", headers=H, json={"reason": "not allowed field"}).status_code == 422
        assert requests.patch(f"{B}/fin/rows/ledger/{t1['id']}", headers=H, json={"amount": -5}).status_code == 422

    def test_archive_unarchive_views(self, H):
        before = bal(H)["checking"]
        t = post_tx(H, 7)
        assert bal(H)["checking"] == round(before + 7, 2)
        r = requests.post(f"{B}/fin/rows/ledger/{t['id']}/archive", headers=H, json={"reason": "TEST_dup"})
        assert r.status_code == 200
        assert bal(H)["checking"] == before
        assert t["id"] not in [x["id"] for x in ledger(H)]
        arch = [x for x in ledger(H, "archived") if x["id"] == t["id"]]
        assert arch and arch[0]["archive_reason"] == "TEST_dup" and arch[0]["excluded_from_balance"] is True
        assert t["id"] in [x["id"] for x in ledger(H, "all")]
        assert requests.post(f"{B}/fin/rows/ledger/{t['id']}/unarchive", headers=H, json={}).status_code == 200
        assert bal(H)["checking"] == round(before + 7, 2)
        assert t["id"] in [x["id"] for x in ledger(H)]
        assert t["id"] not in [x["id"] for x in ledger(H, "archived")]

    def test_hard_delete(self, H):
        before = bal(H)["checking"]
        t = post_tx(H, 4)
        assert requests.delete(f"{B}/fin/rows/ledger/{t['id']}", headers=H).status_code == 422
        assert requests.delete(f"{B}/fin/rows/ledger/{t['id']}", headers=H, params={"confirm": "delete"}).status_code == 422
        assert db.fin_transactions.find_one({"id": t["id"]})
        r = requests.delete(f"{B}/fin/rows/ledger/{t['id']}", headers=H, params={"confirm": "DELETE"})
        assert r.status_code == 200
        assert db.fin_transactions.find_one({"id": t["id"]}) is None
        assert db.sys_deletion_log.find_one({"kind": "fin_row_ledger", "row.id": t["id"]})
        assert bal(H)["checking"] == before
        assert requests.delete(f"{B}/fin/rows/ledger/{t['id']}", headers=H, params={"confirm": "DELETE"}).status_code == 404


class TestSavings:
    def test_savings_full_cycle(self, H):
        post_tx(H, 50, bucket="savings")
        before = bal(H)
        r = requests.post(f"{B}/fin/savings/requests", headers=H, json={"resident_id": RID, "request_type": "withdrawal", "amount": 15, "reason": "TEST_sav"})
        if r.status_code == 422 and "request_type" in r.text:
            r = requests.post(f"{B}/fin/savings/requests", headers=H, json={"resident_id": RID, "request_type": "emergency", "amount": 15, "reason": "TEST_sav"})
        assert r.status_code == 201, r.text
        sid = r.json()["id"]
        CREATED["sav"].append(sid)
        ap = requests.patch(f"{B}/fin/savings/requests/{sid}/approve", headers=H, json={})
        assert ap.status_code == 200, ap.text
        after_ap = bal(H)
        assert after_ap["savings"] == round(before["savings"] - 15, 2)
        # edit
        assert requests.patch(f"{B}/fin/rows/savings/{sid}", headers=H, json={"amount": 16}).status_code == 422  # approved amount is locked
        e = requests.patch(f"{B}/fin/rows/savings/{sid}", headers=H, json={"reason": "TEST_sav2"})
        assert e.status_code == 200 and e.json()["reason"] == "TEST_sav2"
        assert e.json()["edit_history"]
        # archive -> linked tx excluded
        assert requests.post(f"{B}/fin/rows/savings/{sid}/archive", headers=H, json={"reason": "TEST_x"}).status_code == 200
        assert bal(H)["savings"] == before["savings"]
        assert all(t["excluded_from_balance"] for t in db.fin_transactions.find({"reference_id": sid}))
        lst = lambda v: [x["id"] for x in requests.get(f"{B}/fin/savings/requests", headers=H, params={"resident_id": RID, "view": v}).json()["requests"]]
        assert sid not in lst("active") and sid in lst("archived") and sid in lst("all")
        # unarchive restores
        assert requests.post(f"{B}/fin/rows/savings/{sid}/unarchive", headers=H, json={}).status_code == 200
        assert bal(H)["savings"] == round(before["savings"] - 15, 2)
        assert sid in lst("active")
        # delete
        assert requests.delete(f"{B}/fin/rows/savings/{sid}", headers=H).status_code == 422
        assert requests.delete(f"{B}/fin/rows/savings/{sid}", headers=H, params={"confirm": "DELETE"}).status_code == 200
        assert db.fin_savings_requests.find_one({"id": sid}) is None
        assert db.fin_transactions.count_documents({"reference_id": sid}) == 0
        assert db.sys_deletion_log.find_one({"kind": "fin_row_savings", "row.id": sid})
        assert bal(H)["savings"] == before["savings"]


class TestExpense:
    def test_expense_full_cycle(self, H):
        xid = mk_expense()
        lst = lambda v: [x for x in requests.get(f"{B}/lp/residents/{RID}/financial/expenses", headers=H, params={"view": v}).json()["expenses"] if x["id"] == xid]
        assert lst("active")
        e = requests.patch(f"{B}/fin/rows/expense/{xid}", headers=H, json={"amount": 9, "category": "phone", "note": "TEST_exp2", "spent_on": "2026-01-11"})
        assert e.status_code == 200, e.text
        d = e.json()
        assert (d["amount"], d["category"], d["note"], d["spent_on"]) == (9, "phone", "TEST_exp2", "2026-01-11")
        assert requests.post(f"{B}/fin/rows/expense/{xid}/archive", headers=H, json={"reason": "TEST"}).status_code == 200
        assert not lst("active") and lst("archived") and lst("all")
        assert requests.post(f"{B}/fin/rows/expense/{xid}/unarchive", headers=H, json={}).status_code == 200
        assert lst("active") and not lst("archived")
        assert requests.delete(f"{B}/fin/rows/expense/{xid}", headers=H, params={"confirm": "DELETE"}).status_code == 200
        assert not lst("all")
        assert db.fin_resident_expenses.find_one({"id": xid}) is None

    def test_expense_validation_gaps(self, H):
        """Report-only: category/spent_on are not validated by PATCH (portal POST does validate)."""
        xid = mk_expense()
        r1 = requests.patch(f"{B}/fin/rows/expense/{xid}", headers=H, json={"category": "TEST_bogus"})
        r2 = requests.patch(f"{B}/fin/rows/expense/{xid}", headers=H, json={"spent_on": "not-a-date"})
        print("bogus category ->", r1.status_code, "| bad spent_on ->", r2.status_code)
        requests.delete(f"{B}/fin/rows/expense/{xid}", headers=H, params={"confirm": "DELETE"})
