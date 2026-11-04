# Historical correction (no_cash) paychecks + register 'Remove — Correction Entry' (iteration 308)
import os
import asyncio
import pytest
import requests
from motor.motor_asyncio import AsyncIOMotorClient
from dotenv import load_dotenv

load_dotenv('/app/backend/.env')
BASE_URL = os.environ.get('REACT_APP_BACKEND_URL').rstrip('/')
API = f"{BASE_URL}/api"
RID = "5ce83c84-1d8b-4ac1-9df5-59031d1645f6"
OP, PETTY = "acct-tea-first-reliance-1403", "acct-petty-cash-clearing"
STATE = {}
CREATED = []  # paycheck ids (cleanup done by /tmp cleanup script)


def q(coro_fn):
    async def run():
        cli = AsyncIOMotorClient(os.environ['MONGO_URL'])
        try:
            return await coro_fn(cli[os.environ['DB_NAME']])
        finally:
            cli.close()
    return asyncio.run(run())


def bal(acct):
    return q(lambda db: db.bank_accounts.find_one({"id": acct}, {"_id": 0, "balance": 1}))["balance"]


def sign_in(ident, pin):
    r = requests.post(f"{API}/auth/sign-in", json={"identifier": ident, "pin": pin})
    if r.status_code != 200:
        pytest.skip(f"sign-in failed {ident}: {r.status_code} {r.text[:200]}")
    d = r.json()
    tok = d.get("token") or d.get("access_token")
    s = requests.Session()
    s.headers.update({"Authorization": f"Bearer {tok}"})
    return s


@pytest.fixture(scope="module")
def sa():
    return sign_in("qa.sa@theexchangealliance.org", "246810")


@pytest.fixture(scope="module")
def staff():
    return sign_in("test.staffdocs@theexchangealliance.org", "975310")


def body(gross, start, end, **kw):
    return {"resident_id": RID, "pay_period_start": start, "pay_period_end": end, "employer": "TEST_Employer NoCash",
            "gross_amount": gross, "source": "employer_paycheck",
            "split": {"case_management": 125, "rent": 175, "loan": 0, "savings": 0, "checking": round(gross - 300, 2)},
            "notes": "TEST_ iter308", **kw}


def test_staff_submit_no_cash_403(staff):
    r = staff.post(f"{API}/fin/paychecks", json=body(401, "2026-10-26", "2026-10-30", no_cash=True))
    assert r.status_code == 403, r.text


def test_sa_submit_no_cash_201(sa):
    STATE["b0"], STATE["p0"] = bal(OP), bal(PETTY)
    r = sa.post(f"{API}/fin/paychecks", json=body(402, "2026-10-19", "2026-10-23", no_cash=True))
    assert r.status_code == 201, r.text
    d = r.json()
    CREATED.append(d["id"])
    assert d["no_cash"] is True
    assert d["status"] == "pending_verification"
    STATE["nc"] = d["id"]
    print("waterfall", d.get("waterfall", {}).get("breaks"), "invoice_pending", d.get("invoice_pending"))


def test_staff_verify_no_cash_403(staff):
    r = staff.patch(f"{API}/fin/paychecks/{STATE['nc']}/verify", json={"no_cash": True})
    assert r.status_code == 403, r.text


def test_sa_verify_no_cash_ledger_only(sa):
    pid = STATE["nc"]
    r = sa.patch(f"{API}/fin/paychecks/{pid}/verify", json={"no_cash": True})
    assert r.status_code == 200, r.text
    d = r.json()
    assert d["status"] == "verified" and d["no_cash"] is True
    assert any("historical correction, no cash movement" in (h.get("note") or h.get("notes") or str(h)) for h in d["history"])
    n_txn = q(lambda db: db.fin_transactions.count_documents({"reference_id": pid}))
    assert n_txn >= 2, n_txn
    n_reg = q(lambda db: db.fin_cash_register.count_documents({"ref": pid}))
    assert n_reg == 0, n_reg
    assert bal(OP) == STATE["b0"] and bal(PETTY) == STATE["p0"]


def test_control_verify_posts_cash(sa):
    r = sa.post(f"{API}/fin/paychecks", json=body(403, "2026-10-12", "2026-10-16"))
    assert r.status_code == 201, r.text
    pid = r.json()["id"]
    CREATED.append(pid)
    STATE["ctl"] = pid
    assert not r.json().get("no_cash")
    b0, p0 = bal(OP), bal(PETTY)
    r = sa.patch(f"{API}/fin/paychecks/{pid}/verify", json={})
    assert r.status_code == 200, r.text
    rows = q(lambda db: db.fin_cash_register.find({"ref": pid}, {"_id": 0}).to_list(10))
    kinds = {x["kind"]: x for x in rows}
    assert "check_deposit" in kinds and "cash_back" in kinds, kinds.keys()
    assert kinds["check_deposit"]["amount"] == 403 and kinds["check_deposit"]["account_id"] == OP
    assert kinds["cash_back"]["amount"] == -103 and kinds["cash_back"]["account_id"] == PETTY
    assert round(bal(OP) - b0, 2) == 403 and round(bal(PETTY) - p0, 2) == -103
    STATE["dep_row"], STATE["cb_row"], STATE["b_before_ctl"] = kinds["check_deposit"]["id"], kinds["cash_back"]["id"], b0
    STATE["p_before_ctl"] = p0


def test_non_sa_remove_403(staff):
    r = staff.post(f"{API}/fin/cash/register/{STATE['dep_row']}/remove-correction")
    assert r.status_code == 403, r.text


def test_remove_correction_check_deposit(sa):
    rid = STATE["dep_row"]
    r = sa.post(f"{API}/fin/cash/register/{rid}/remove-correction")
    assert r.status_code == 200, r.text
    assert r.json() == {"removed": 1, "amount": 403.0}
    row = q(lambda db: db.fin_cash_register.find_one({"id": rid}, {"_id": 0}))
    assert row["archived"] is True and row["removed_by"]["email"] == "qa.sa@theexchangealliance.org"
    assert bal(OP) == STATE["b_before_ctl"]
    # balance_after rebuilt: newest visible row balance_after == account balance
    g = sa.get(f"{API}/fin/cash/register", params={"account_id": OP}).json()
    assert all(x["id"] != rid for x in g["rows"])
    assert g["rows"][0]["balance_after"] == g["account"]["balance"], (g["rows"][0], g["account"]["balance"])
    a = q(lambda db: db.sys_console_audit.find_one({"action": "correction_entry_removed", "changes.rows.id": rid}, {"_id": 0}))
    assert a and a["actor"]["email"] == "qa.sa@theexchangealliance.org"
    tb = a["changes"]["triggered_by"]
    assert tb["paycheck_id"] == STATE["ctl"] and tb["employer"] == "TEST_Employer NoCash" and tb["period"] == "2026-10-12→2026-10-16"
    assert "logged_by" in tb and "approved_by" in tb and tb["approved_by"]
    print("triggered_by", tb)


def test_remove_again_404(sa):
    r = sa.post(f"{API}/fin/cash/register/{STATE['dep_row']}/remove-correction")
    assert r.status_code == 404, r.text


def test_remove_manual_kinds_404(sa):
    ids = q(lambda db: db.fin_cash_register.find({"kind": {"$in": ["manual_deposit", "petty_replenish", "bill_payment"]}, "archived": {"$ne": True}}, {"_id": 0, "id": 1, "kind": 1}).to_list(50))
    seen = {}
    for x in ids:
        seen.setdefault(x["kind"], x["id"])
    assert seen, "no manual rows found"
    for k, i in seen.items():
        r = sa.post(f"{API}/fin/cash/register/{i}/remove-correction")
        assert r.status_code == 404, (k, r.text)
    print("checked kinds", list(seen))


def test_void_after_remove_does_not_reverse_archived(sa):
    """Voiding the control paycheck after its check_deposit was removed should NOT post a −403 reversal on ...1403."""
    b0 = bal(OP)
    r = sa.post(f"{API}/fin/paychecks/{STATE['ctl']}/void-posted", json={"notes": "TEST_ cleanup void iter308"})
    print("void", r.status_code, r.text[:300])
    rows = q(lambda db: db.fin_cash_register.find({"ref": STATE["ctl"]}, {"_id": 0, "kind": 1, "amount": 1, "account_id": 1, "archived": 1}).to_list(10))
    print("rows after void", rows)
    STATE["void_status"] = r.status_code
    assert r.status_code == 200
    assert bal(OP) == b0, f"...1403 moved {round(bal(OP) - b0, 2)} on void even though the deposit was removed"
