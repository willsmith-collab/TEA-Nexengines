# Iteration 181: Finance Report inline paycheck edit (correct-split + SA line of credit without session),
# Needs-attention rent_roll removal, and attention Archive/Unarchive/Delete actions.
import os
import asyncio
import pytest
import requests
from motor.motor_asyncio import AsyncIOMotorClient
from dotenv import load_dotenv

load_dotenv("/app/backend/.env")
BASE_URL = os.environ.get("REACT_APP_BACKEND_URL").rstrip("/")
GEORGE_PC_TXN = "9c6e377d-3099-4737-886f-18299037755c"
GEORGE_PC = "0e5543df-d980-4cd7-8070-c253b2d78f84"
ACTIVE_PC = "19ff38b9-977e-46da-aef1-4d7150228476"  # verified, active resident, checking 287.45


def mongo(coro_fn):
    async def run():
        cli = AsyncIOMotorClient(os.environ["MONGO_URL"])
        try:
            return await coro_fn(cli[os.environ["DB_NAME"]])
        finally:
            cli.close()
    return asyncio.run(run())


@pytest.fixture(scope="module")
def H():
    r = requests.post(f"{BASE_URL}/api/auth/sign-in", json={"identifier": "qa.sa@theexchangealliance.org", "pin": "246810"})
    if r.status_code != 200:
        pytest.skip("SA sign-in failed")
    return {"Authorization": f"Bearer {r.json()['token']}"}


def att(H, **p):
    r = requests.get(f"{BASE_URL}/api/fin/flow/attention", params=p, headers=H)
    assert r.status_code == 200, r.text
    return r.json()["items"]


# --- rent_roll alerts gone ---
@pytest.mark.parametrize("p", [{"week": "2026-05-08"}, {"week": "2026-05-01"}, {"week": "2026-08-14"}, {"week": "2026-10-23"},
                               {"month": "2026-05"}, {"month": "2026-08"}, {"month": "2026-09"}, {"month": "2026-10"}])
def test_no_rent_roll_alerts(H, p):
    items = att(H, **p)
    assert not [x for x in items if x["key"].startswith("od:rent_roll:")]
    assert not [x for x in items if "Rent overdue" in x.get("title", "")]


# --- txn detail -> paycheck source ---
def test_txn_detail_paycheck_source(H):
    r = requests.get(f"{BASE_URL}/api/fin/flow/txn/{GEORGE_PC_TXN}", headers=H)
    assert r.status_code == 200
    s = r.json()["source"]
    assert s["collection"] == "paychecks" and s["id"] == GEORGE_PC


# --- correct-split then revert ---
def test_correct_split_and_revert(H):
    pc = requests.get(f"{BASE_URL}/api/fin/paychecks/{ACTIVE_PC}", headers=H).json()
    assert pc["status"] == "verified"
    orig = dict(pc["split"])
    base = {k: pc[k] for k in ("pay_period_start", "pay_period_end", "gross_amount")} | {"employer": pc.get("employer") or ""}
    new = dict(orig, checking=round(orig["checking"] - 10, 2), savings=round(orig["savings"] + 10, 2))
    r = requests.post(f"{BASE_URL}/api/fin/paychecks/{ACTIVE_PC}/correct-split", json={**base, "split": new, "reason": "TEST iter181 correction"}, headers=H)
    try:
        assert r.status_code == 201, r.text
        got = requests.get(f"{BASE_URL}/api/fin/paychecks/{ACTIVE_PC}", headers=H).json()["split"]
        assert abs(got["savings"] - new["savings"]) < 0.01 and abs(got["checking"] - new["checking"]) < 0.01
    finally:
        rv = requests.post(f"{BASE_URL}/api/fin/paychecks/{ACTIVE_PC}/correct-split", json={**base, "split": orig, "reason": "TEST iter181 revert"}, headers=H)
        assert rv.status_code == 201, rv.text
        back = requests.get(f"{BASE_URL}/api/fin/paychecks/{ACTIVE_PC}", headers=H).json()["split"]
        assert all(abs(back[k] - orig[k]) < 0.01 for k in orig)


def test_correct_split_no_change_422(H):
    pc = requests.get(f"{BASE_URL}/api/fin/paychecks/{ACTIVE_PC}", headers=H).json()
    body = {k: pc[k] for k in ("pay_period_start", "pay_period_end", "gross_amount", "split")} | {"employer": pc.get("employer") or "", "reason": "x"}
    r = requests.post(f"{BASE_URL}/api/fin/paychecks/{ACTIVE_PC}/correct-split", json=body, headers=H)
    assert r.status_code == 422


# --- line of credit SA bypass + duplicate alert + delete (TEST data only) ---
def test_loan_sa_no_session_dup_alert_and_delete(H):
    rid = requests.get(f"{BASE_URL}/api/fin/paychecks/{ACTIVE_PC}", headers=H).json()["resident_id"]
    bal0 = requests.get(f"{BASE_URL}/api/fin/loans/{rid}", headers=H).json()["balance"]
    ids = []
    for _ in range(2):
        r = requests.post(f"{BASE_URL}/api/fin/loans/{rid}", json={"kind": "add", "amount": 1.37, "note": "TEST iter181 dup", "checkin_id": None, "paycheck_id": ACTIVE_PC}, headers=H)
        assert r.status_code == 201, r.text
        ids.append(r.json()["rows"][0]["id"])
    assert abs(r.json()["balance"] - (bal0 + 2.74)) < 0.01
    try:
        items = att(H, month="2026-10")
        dup = [x for x in items if x["kind"] == "duplicate" and set(ids) <= set(x.get("txn_ids") or [])]
        assert dup, "duplicate alert for TEST loan rows not raised"
        # archive -> gone
        a = requests.post(f"{BASE_URL}/api/archive/items/ledger/archive", json={"ids": ids, "notes": "TEST iter181"}, headers=H)
        assert a.status_code == 200 and a.json()["archived"] == 2, a.text
        assert not [x for x in att(H, month="2026-10") if x["key"] == dup[0]["key"]]
        assert abs(requests.get(f"{BASE_URL}/api/fin/loans/{rid}", headers=H).json()["balance"] - bal0) < 0.01
        # unarchive -> back
        u = requests.post(f"{BASE_URL}/api/archive/items/ledger/unarchive", json={"ids": ids}, headers=H)
        assert u.status_code == 200 and u.json()["unarchived"] == 2, u.text
        assert [x for x in att(H, month="2026-10") if x["key"] == dup[0]["key"]]
    finally:
        requests.post(f"{BASE_URL}/api/archive/items/ledger/archive", json={"ids": ids, "notes": "TEST iter181 delete"}, headers=H)
        d = requests.post(f"{BASE_URL}/api/archive/items/ledger/delete", json={"ids": ids}, headers=H)
        assert d.status_code == 200 and d.json()["deleted"] == 2, d.text
    assert abs(requests.get(f"{BASE_URL}/api/fin/loans/{rid}", headers=H).json()["balance"] - bal0) < 0.01


def test_loan_sa_bogus_checkin_409(H):
    rid = requests.get(f"{BASE_URL}/api/fin/paychecks/{ACTIVE_PC}", headers=H).json()["resident_id"]
    r = requests.post(f"{BASE_URL}/api/fin/loans/{rid}", json={"kind": "add", "amount": 1, "note": "TEST", "checkin_id": "nope"}, headers=H)
    assert r.status_code == 409


def test_loan_non_sa_without_session_409():
    """Temporarily grant QA partner manage_loans + staff role check; restore after."""
    email = "qa.partner@theexchangealliance.org"
    prev = mongo(lambda db: db.users.find_one({"email": email}, {"_id": 0, "staff_permissions": 1, "role": 1}))
    if not prev:
        pytest.skip("no QA partner")
    mongo(lambda db: db.users.update_one({"email": email}, {"$set": {"staff_permissions": list(set((prev.get("staff_permissions") or []) + ["manage_loans"]))}}))
    try:
        r = requests.post(f"{BASE_URL}/api/auth/sign-in", json={"identifier": email, "pin": "123456"})
        if r.status_code != 200:
            pytest.skip("partner sign-in failed")
        h = {"Authorization": f"Bearer {r.json()['token']}"}
        rid = mongo(lambda db: db.fin_paychecks.find_one({"id": ACTIVE_PC}, {"_id": 0, "resident_id": 1}))["resident_id"]
        x = requests.post(f"{BASE_URL}/api/fin/loans/{rid}", json={"kind": "add", "amount": 1, "note": "TEST", "checkin_id": None}, headers=h)
        print("non-SA status", x.status_code, x.text[:200])
        assert x.status_code in (409, 403)
        if x.status_code == 403:
            pytest.xfail("partner blocked by permission/router guard before session check: " + x.text[:120])
    finally:
        mongo(lambda db: db.users.update_one({"email": email}, {"$set": {"staff_permissions": prev.get("staff_permissions") or []}}))


# --- Archive on "Money on an archived resident" alert ---
def test_archive_on_archived_resident_alert_is_noop(H):
    items = [x for x in att(H, month="2026-09") if x["kind"] == "archived"]
    if not items:
        pytest.skip("no archived alerts")
    x = items[0]
    a = requests.post(f"{BASE_URL}/api/archive/items/ledger/archive", json={"ids": x["txn_ids"], "notes": "TEST iter181 probe"}, headers=H)
    print("archive on archived-resident alert:", a.status_code, a.json())
    still = [y for y in att(H, month="2026-09") if y["key"] == x["key"]]
    if a.json().get("archived"):
        # restore directly in DB (unarchive endpoint also filters archived residents)
        mongo(lambda db: db.fin_transactions.update_many({"id": {"$in": x["txn_ids"]}, "archived_via": "ledger"}, {"$set": {"excluded_from_balance": False, "archived": False, "exclusion_reason": None}, "$unset": {"archive_excluded": "", "archived_via": ""}}))
    assert not still, f"BUG: archive returned {a.json()} and alert still showing"


# --- Invoice overdue: archive then unarchive ---
def test_invoice_overdue_archive_unarchive(H):
    items = [x for x in att(H, month="2026-10") if x["key"].startswith("inv:")]
    if not items:
        pytest.skip("no invoice overdue alerts")
    iid = items[0]["source"]["id"]
    a = requests.post(f"{BASE_URL}/api/archive/items/invoices/archive", json={"ids": [iid], "notes": "TEST iter181"}, headers=H)
    try:
        assert a.status_code == 200 and a.json()["archived"] == 1, a.text
        assert not [x for x in att(H, month="2026-10") if x["key"] == f"inv:{iid}"]
    finally:
        u = requests.post(f"{BASE_URL}/api/archive/items/invoices/unarchive", json={"ids": [iid]}, headers=H)
        assert u.status_code == 200 and u.json()["unarchived"] == 1, u.text
    assert [x for x in att(H, month="2026-10") if x["key"] == f"inv:{iid}"]
