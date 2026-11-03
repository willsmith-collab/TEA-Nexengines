# Iteration 299: (A) 35% floor dues, (C) Transactions account/source dropdown + ledger sync
import os
import pytest
import requests

BASE_URL = os.environ.get("REACT_APP_BACKEND_URL").rstrip("/")
KELSEA = "337a37cc-17aa-4dcb-a3ec-31d0059af512"


@pytest.fixture(scope="module")
def s():
    r = requests.post(f"{BASE_URL}/api/auth/sign-in", json={"identifier": "qa.sa@theexchangealliance.org", "pin": "246810"})
    if r.status_code != 200:
        pytest.skip(f"login failed {r.status_code} {r.text[:200]}")
    d = r.json()
    tok = d.get("token") or d.get("access_token")
    ses = requests.Session()
    ses.headers.update({"Authorization": f"Bearer {tok}"})
    return ses


# (A) 35% rule — read-only
def test_floor_week_dues(s):
    r = s.get(f"{BASE_URL}/api/fin/flow/dues/{KELSEA}")
    assert r.status_code == 200, r.text[:300]
    d = r.json()
    weeks = d.get("weeks_detail") or []
    w = next((x for x in weeks if x.get("week_ending") == "2026-11-06"), None)
    assert w, f"no 2026-11-06 week: {[x.get('week_ending') for x in weeks]}"
    print("floor week:", w)
    assert w.get("floor") is True
    assert w.get("rent_due") == 86.45 and w.get("cm_due") == 86.45
    assert w.get("week_rent_owed") == 0 and w.get("week_cm_owed") == 0
    std = [x for x in weeks if not x.get("floor")]
    assert std and all(x.get("rent_due") == 175 and x.get("cm_due") == 125 for x in std), [(x.get("week_ending"), x.get("rent_due"), x.get("cm_due")) for x in std]
    print("line_of_credit:", d.get("line_of_credit"))
    assert d.get("line_of_credit") == 1200.0


def _reg(s, acct):
    r = s.get(f"{BASE_URL}/api/fin/cash/register", params={"account_id": acct})
    assert r.status_code == 200, r.text[:300]
    d = r.json()
    return d.get("rows") or d.get("items") or d.get("register") or (d if isinstance(d, list) else [])


# (C) Transactions accounts/sources + ledger sync
def test_transactions_meta(s):
    r = s.get(f"{BASE_URL}/api/finance/transactions", params={"limit": 5})
    assert r.status_code == 200
    d = r.json()
    labels = [a["label"] for a in d["accounts"]]
    print("accounts:", d["accounts"])
    print("sources:", d["sources"])
    assert "TEA-First Reliance ...1403" in labels
    assert "Citizens Operating ...5039" in labels
    assert "Petty Cash Clearing" in labels
    assert set(d["sources"].values()) >= {"Manual entry", "Bank deposit", "Check", "Cash", "Bill payment", "CSV import", "Employer payment", "Transfer"}


def test_tx_account_ledger_flow(s):
    d = s.get(f"{BASE_URL}/api/finance/transactions", params={"limit": 1}).json()
    acct = next(a["id"] for a in d["accounts"] if a["label"] == "Citizens Operating ...5039")
    r = s.post(f"{BASE_URL}/api/finance/transactions", json={"amount": 12.34, "direction": "out", "name": "TEST_ledger tx", "date": "2026-11-02", "category": None})
    assert r.status_code == 200, r.text[:300]
    tx = r.json()["transaction"]
    tid = tx["id"]
    try:
        # bogus account
        r = s.patch(f"{BASE_URL}/api/finance/transactions/{tid}", json={"account": "acct-bogus-xyz"})
        assert r.status_code == 422, r.text[:200]
        # bogus source
        r = s.patch(f"{BASE_URL}/api/finance/transactions/{tid}", json={"source": "bogus_src"})
        assert r.status_code == 422, r.text[:200]
        # valid source
        r = s.patch(f"{BASE_URL}/api/finance/transactions/{tid}", json={"source": "check"})
        assert r.status_code == 200 and r.json()["source"] == "check"
        bal0 = s.get(f"{BASE_URL}/api/fin/cash/register", params={"account_id": acct}).json()["account"]["balance"]
        r = s.patch(f"{BASE_URL}/api/finance/transactions/{tid}", json={"account": acct})
        assert r.status_code == 200, r.text[:300]
        assert r.json()["account"] == acct and r.json().get("ledger_ref")
        rows = [x for x in _reg(s, acct) if x.get("transaction_id") == tid or tid in str(x.get("ref"))]
        print("after account set:", [(x["kind"], x["amount"]) for x in rows])
        assert any(x["kind"] == "manual_tx" and x["amount"] == -12.34 for x in rows)
        # amount edit
        r = s.patch(f"{BASE_URL}/api/finance/transactions/{tid}", json={"amount": 20})
        assert r.status_code == 200
        rows = [x for x in _reg(s, acct) if tid in str(x.get("ref"))]
        kinds = [(x["kind"], x["amount"]) for x in rows]
        print("after amount edit:", kinds)
        assert ("manual_tx_reversal", 12.34) in kinds and ("manual_tx", -20.0) in kinds
        # delete
        r = s.delete(f"{BASE_URL}/api/finance/transactions/{tid}")
        assert r.status_code == 200
        rows = [x for x in _reg(s, acct) if tid in str(x.get("ref"))]
        kinds = [(x["kind"], x["amount"]) for x in rows]
        bal1 = s.get(f"{BASE_URL}/api/fin/cash/register", params={"account_id": acct}).json()["account"]["balance"]
        print("after delete:", kinds, "bal0", bal0, "bal1", bal1)
        assert round(sum(a for _, a in kinds), 2) == 0
        assert round(bal1, 2) == round(bal0, 2)
    finally:
        s.delete(f"{BASE_URL}/api/finance/transactions/{tid}")
        print("TID", tid)
