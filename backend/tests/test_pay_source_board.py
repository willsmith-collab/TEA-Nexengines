# Iteration 238: Pay Source Board inside Paycheck Review (board/counts/metric, pins + audit, partner 403, remind guards)
# and Life Pass "Log paycheck" invoice prefill (locked gross/rent/CM, Cash-in-Hand -> Savings/Tithe only).
# SAFETY: only test-video-qa-0001 is pinned/reminded; the TEST labor invoice + paycheck are voided in teardown (never verified).
import os
from datetime import date

import pytest
import requests
from pymongo import MongoClient

B = os.environ["REACT_APP_BACKEND_URL"].rstrip("/") + "/api"
_env = dict(l.strip().split("=", 1) for l in open("/app/backend/.env") if "=" in l and not l.startswith("#"))
MDB = MongoClient(_env["MONGO_URL"].strip('"'))[_env["DB_NAME"].strip('"')]
RID = "test-video-qa-0001"
STATE = {}


def _sign(identifier, pin):
    r = requests.post(f"{B}/auth/sign-in", json={"identifier": identifier, "pin": pin})
    if r.status_code != 200:
        return None
    d = r.json()
    return {"Authorization": f"Bearer {d.get('token') or d.get('access_token')}"}


@pytest.fixture(scope="module")
def H():
    h = _sign("qa.sa@theexchangealliance.org", "246810")
    if not h:
        pytest.skip("SA sign-in failed")
    yield h
    # teardown: unpin, void TEST paycheck + invoice
    requests.post(f"{B}/fin/pay-source/pins/{RID}", headers=h, json={"mode": "auto"})
    for pid in STATE.get("paychecks", []):
        requests.patch(f"{B}/fin/paychecks/{pid}/void", headers=h, json={"notes": "TEST_ pay source qa cleanup"})
    if STATE.get("invoice_id"):
        open("/tmp/ps_test_invoice", "w").write(STATE["invoice_id"])
    if STATE.get("invoice_id") and not os.environ.get("KEEP_TEST_INVOICE"):
        requests.patch(f"{B}/fin/invoices/{STATE['invoice_id']}/void", headers=h, json={"void_reason": "TEST_ pay source qa cleanup"})


@pytest.fixture(scope="module")
def P():
    h = _sign("qa.partner@theexchangealliance.org", "123456")
    if not h:
        pytest.skip("Partner sign-in failed")
    return h


def board(H):
    r = requests.get(f"{B}/fin/pay-source", headers=H)
    assert r.status_code == 200, r.text
    return r.json()


def row(H, rid=RID):
    return next(x for x in board(H)["rows"] if x["resident_id"] == rid)


def token(H):
    r = requests.post(f"{B}/re/residents/{RID}/portal-token", headers=H)
    assert r.status_code in (200, 201), r.text
    return r.json()["token"]


# --- Board shape + counts ---
def test_unauth():
    assert requests.get(f"{B}/fin/pay-source").status_code in (401, 403)


def test_board_shape_and_counts(H):
    d = board(H)
    assert d["week"] == {"start": "2026-10-26", "end": "2026-11-01", "today": d["week"]["today"]}
    assert d["can_pin"] is True and d["can_remind"] is True
    rows = d["rows"]
    for g in ("invoiced", "self_logs", "unassigned"):
        assert d["counts"][g] == sum(1 for x in rows if x["group"] == g)
    assert d["counts"]["missing"] == sum(1 for x in rows if x["status"] == "missing")
    keys = {"resident_id", "name", "group", "pinned", "pin", "flags", "invoices", "invoice_total", "invoice_count", "last_paycheck",
            "week_paycheck", "status", "status_note", "pay_day", "pay_day_default", "working", "paused"}
    for x in rows:
        assert keys <= set(x), set(x) ^ keys
        assert x["status"] in ("paid", "to_verify", "expected", "missing", "not_expected", "none")
        for i in x["invoices"]:
            assert {"id", "invoice_number", "vendor_name", "amount", "pay_date", "status"} <= set(i)
    gone = {r["id"] for r in MDB.re_residents.find({"status": {"$in": ["archived", "exited", "graduated"]}}, {"id": 1})}
    assert not gone & {x["resident_id"] for x in rows}


def test_metric_matches_counts(H):
    r = requests.get(f"{B}/nex-os/capability-metrics", headers=H)
    assert r.status_code == 200
    m = r.json()["metrics"]["cap_fin_review"]["metric"]
    c = board(H)["counts"]
    assert m == f"{c['invoiced']} INVOICED · {c['self_logs']} SELF-LOGS · {c['missing']} MISSING", m


# --- Pins ---
def test_pin_flow_no_ledger_change(H):
    txn_before = MDB.fin_transactions.count_documents({"resident_id": RID})
    pc_before = MDB.fin_paychecks.count_documents({"resident_id": RID})
    bal_before = requests.get(f"{B}/lp/portal/resident/financials/v2", params={"token": token(H)}).json()["balances"]
    base = row(H)
    assert base["pinned"] is False

    r = requests.post(f"{B}/fin/pay-source/pins/{RID}", headers=H, json={"mode": "invoiced"})
    assert r.status_code == 200, r.text
    x = r.json()
    assert x["group"] == "invoiced" and x["pinned"] is True and x["pin"]["mode"] == "invoiced"
    assert x["pin"]["set_by"]["email"] == "qa.sa@theexchangealliance.org" and x["pin"]["set_at"]
    if not x["invoices"]:
        assert "no_invoice" in x["flags"]
    assert row(H)["group"] == "invoiced"

    r = requests.post(f"{B}/fin/pay-source/pins/{RID}", headers=H, json={"mode": "self_logs"})
    assert r.status_code == 200 and r.json()["group"] == "self_logs"

    r = requests.post(f"{B}/fin/pay-source/pins/{RID}", headers=H, json={"mode": "bogus"})
    assert r.status_code == 422

    r = requests.post(f"{B}/fin/pay-source/pins/{RID}", headers=H, json={"mode": "auto"})
    assert r.status_code == 200
    assert r.json()["pinned"] is False and r.json()["group"] == base["group"]
    assert MDB.fin_pay_source_pins.find_one({"resident_id": RID}) is None

    h = requests.get(f"{B}/fin/pay-source/pins/{RID}/history", headers=H).json()["history"]
    assert [(e["from"], e["to"]) for e in h[:3]] == [("self_logs", "auto"), ("invoiced", "self_logs"), ("auto", "invoiced")]
    a = requests.get(f"{B}/console/audit", headers=H, params={"kind": "pay_source_pin"}).json()["entries"]
    mine = [e for e in a if e["target_id"] == RID]
    assert mine and mine[0]["changes"]["pay_source"] == {"from": "self_logs", "to": "auto"}

    assert MDB.fin_transactions.count_documents({"resident_id": RID}) == txn_before
    assert MDB.fin_paychecks.count_documents({"resident_id": RID}) == pc_before
    bal_after = requests.get(f"{B}/lp/portal/resident/financials/v2", params={"token": token(H)}).json()["balances"]
    assert bal_after == bal_before


def test_pin_unknown_resident_404(H):
    assert requests.post(f"{B}/fin/pay-source/pins/TEST_nope", headers=H, json={"mode": "invoiced"}).status_code == 404


# --- Partner ---
def test_partner_forbidden(P):
    assert requests.get(f"{B}/fin/pay-source", headers=P).status_code == 403
    assert requests.post(f"{B}/fin/pay-source/pins/{RID}", headers=P, json={"mode": "invoiced"}).status_code == 403
    assert requests.post(f"{B}/fin/pay-source/{RID}/remind", headers=P).status_code == 403


# --- Remind guards (test resident only) ---
def test_remind_not_missing_409(H):
    assert row(H)["status"] != "missing"
    r = requests.post(f"{B}/fin/pay-source/{RID}/remind", headers=H)
    assert r.status_code == 409, r.text


def test_remind_no_phone_422(H):
    # temporarily make test resident "working" with a Monday pay day so it's missing this week; it has no phone
    res = MDB.re_residents.find_one({"id": RID}, {"_id": 0, "vocation": 1, "mobile_phone_enc": 1})
    assert not res.get("mobile_phone_enc")
    MDB.re_residents.update_one({"id": RID}, {"$set": {"vocation.readiness.status": "launch_verified"}})
    try:
        x = row(H)
        if x["status"] != "missing":
            pytest.skip(f"cannot make test resident missing (status {x['status']}, {x['status_note']})")
        r = requests.post(f"{B}/fin/pay-source/{RID}/remind", headers=H)
        assert r.status_code == 422, r.text
    finally:
        if "vocation" in res:
            MDB.re_residents.update_one({"id": RID}, {"$set": {"vocation": res["vocation"]}})
        else:
            MDB.re_residents.update_one({"id": RID}, {"$unset": {"vocation": 1}})


# --- Life Pass prefill from invoice ---
def test_prefill_full_flow(H):
    tk = token(H)
    r = requests.get(f"{B}/lp/portal/resident/financials/paycheck-prefill", params={"token": tk})
    assert r.status_code == 200 and r.json()["prefill"] is None, r.text
    v = MDB.fin_vendors.find_one({"name": "ELKO POOL AND SPA"}, {"_id": 0, "id": 1})
    r = requests.post(f"{B}/fin/labor-invoices", headers=H, json={
        "vendor_id": v["id"], "period_start": "2026-10-19", "period_end": "2026-10-25", "invoice_date": "2026-10-27",
        "lines": [{"resident_id": RID, "reg_hours": 20, "ot_hours": 0, "pay_rate": 20, "bill_rate": 25}]})
    assert r.status_code == 201, r.text
    inv = r.json()
    STATE["invoice_id"] = inv["id"]
    line_id = inv["lines"][0]["id"]

    x = row(H)
    assert x["group"] == "invoiced" and x["invoice_count"] == 1 and x["invoices"][0]["id"] == inv["id"]
    assert x["invoice_total"] == 400.0 and x["invoices"][0]["vendor_name"] == "ELKO POOL AND SPA"

    p = requests.get(f"{B}/lp/portal/resident/financials/paycheck-prefill", params={"token": tk}).json()["prefill"]
    assert p and p["line_id"] == line_id and p["gross_amount"] == 400.0 and p["invoice_number"] == inv["invoice_number"]
    assert p["pay_period_start"] == "2026-10-19" and p["pay_period_end"] == "2026-10-25" and p["employer"] == "ELKO POOL AND SPA"
    assert p["split"]["rent"] == 175 and p["split"]["case_management"] == 125 and p["split"]["checking"] == 100
    assert set(p["locked"]) == {"gross_amount", "rent", "case_management"}

    url = f"{B}/lp/portal/resident/financials/paychecks"
    base = {"pay_period_start": "2026-10-19", "pay_period_end": "2026-10-25", "employer": "ELKO POOL AND SPA", "line_id": line_id}
    ok_split = {"rent": 175, "case_management": 125, "checking": 50, "savings": 30, "tithe": 20, "loan": 0}
    for gross, split in ((450, ok_split),
                         (400, {**ok_split, "rent": 150, "checking": 75}),
                         (400, {**ok_split, "case_management": 100, "checking": 75}),
                         (400, {**ok_split, "loan": 10, "checking": 40})):
        rr = requests.post(url, params={"token": tk}, json={**base, "gross_amount": gross, "split": split})
        assert rr.status_code == 422, (gross, split, rr.text)
    rr = requests.post(url, params={"token": tk}, json={**base, "gross_amount": 400, "split": {**ok_split, "checking": 60}})
    assert rr.status_code == 422, "unbalanced split must be rejected"

    txn_before = MDB.fin_transactions.count_documents({"resident_id": RID})
    rr = requests.post(url, params={"token": tk}, json={**base, "gross_amount": 400, "split": ok_split})
    assert rr.status_code == 201, rr.text
    pc = rr.json()["paycheck"]
    STATE.setdefault("paychecks", []).append(pc["id"])
    assert pc["status"] == "pending_verification"
    assert pc["source_info"]["line_id"] == line_id and pc["source_info"]["invoice_id"] == inv["id"]
    assert pc["split"]["savings"] == 30 and pc["split"]["tithe"] == 20 and pc["split"]["checking"] == 50
    db_pc = MDB.fin_paychecks.find_one({"id": pc["id"]})
    assert db_pc["source_app"] == "life_pass_app"
    assert MDB.fin_transactions.count_documents({"resident_id": RID}) == txn_before  # nothing posted until staff verify

    owed = requests.get(f"{B}/fin/paychecks-owed", headers=H).json()["owed"]
    assert line_id not in [o["line_id"] for o in owed]
    assert requests.get(f"{B}/lp/portal/resident/financials/paycheck-prefill", params={"token": tk}).json()["prefill"] is None
    rr = requests.post(url, params={"token": tk}, json={**base, "gross_amount": 400, "split": ok_split})
    assert rr.status_code == 409

    x = row(H)
    assert x["status"] == "to_verify", x
