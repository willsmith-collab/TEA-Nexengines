# Cash ledger (TEA-First Reliance ...1403 / Petty Cash), Prorated Safety Floor split, closeout payout auth, deposit regression
import os
import sys
import pytest
import requests
from dotenv import load_dotenv

load_dotenv("/app/frontend/.env")
load_dotenv("/app/backend/.env")
BASE_URL = os.environ.get("REACT_APP_BACKEND_URL").rstrip("/")
API = f"{BASE_URL}/api"
OPER = "acct-tea-first-reliance-1403"
PETTY = "acct-petty-cash-clearing"


@pytest.fixture(scope="module")
def sa():
    r = requests.post(f"{API}/auth/sign-in", json={"identifier": "qa.sa@theexchangealliance.org", "pin": "246810"}, timeout=30)
    if r.status_code != 200:
        pytest.skip(f"SA sign-in failed {r.status_code}")
    d = r.json()
    tok = d.get("token") or d.get("access_token")
    s = requests.Session()
    s.headers.update({"Authorization": f"Bearer {tok}"})
    return s


@pytest.fixture(scope="module")
def staff():
    # Mint an access token for an existing staff user (andrew.m, role staff) with the app's own JWT helper
    import jwt
    from datetime import datetime, timedelta, timezone
    tok = jwt.encode({"sub": "073dc3c9-1f35-4593-82c6-c030ea0b349d", "email": "andrew.m@theexchangealliance.com", "type": "access",
                      "iat": int(datetime.now(timezone.utc).timestamp()), "exp": datetime.now(timezone.utc) + timedelta(hours=1)},
                     os.environ["JWT_SECRET"], algorithm=os.environ.get("JWT_ALGO", "HS256"))
    s = requests.Session()
    s.headers.update({"Authorization": f"Bearer {tok}"})
    me = s.get(f"{API}/auth/me", timeout=30)
    if me.status_code != 200:
        pytest.skip(f"staff token not accepted {me.status_code}")
    return s


# Safety-floor split preview
@pytest.mark.parametrize("gross,rule,rent,cm,net", [
    (350, "safety_floor", 122.5, 122.5, 105.0),
    (600, "standard", 175.0, 125.0, 300.0),
    (428.56, "safety_floor", 150.0, 150.0, 128.56),
    (428.57, "standard", 175.0, 125.0, 128.57),
    (300, "safety_floor", 105.0, 105.0, 90.0),
])
def test_split_preview(sa, gross, rule, rent, cm, net):
    r = sa.get(f"{API}/fin/cash/split-preview", params={"gross": gross}, timeout=30)
    assert r.status_code == 200, r.text
    d = r.json()
    assert d["rule"] == rule
    assert d["rent"] == rent and d["case_management"] == cm and d["net"] == net
    assert d["threshold"] == 428.57


def test_waterfall_350_full_week(sa):
    res = sa.get(f"{API}/re/residents", params={"status": "active"}, timeout=60)
    assert res.status_code == 200
    items = res.json()
    items = items.get("items") or items.get("residents") or items if isinstance(items, dict) else items
    found = None
    for x in items[:60]:
        r = sa.get(f"{API}/fin/waterfall/{x['id']}", params={"amount": 350}, timeout=30)
        if r.status_code == 200 and r.json()["needs"]["case_management"] == 125 and r.json()["needs"]["rent"] == 175:
            found = r.json()
            break
    if not found:
        pytest.skip("no resident with full-week dues found")
    s = found["split"]
    assert s["case_management"] == 122.5 and s["rent"] == 122.5 and s["loan"] == 0 and s["checking"] == 105


def test_register_operating(sa):
    r = sa.get(f"{API}/fin/cash/register", timeout=30)
    assert r.status_code == 200
    d = r.json()
    assert d["account"]["id"] == OPER and d["account"]["balance"] == 1875
    assert any(x["kind"] == "opening_deposit" for x in d["rows"])
    assert all("_id" not in x and "key" not in x for x in d["rows"])


def test_register_petty(sa):
    r = sa.get(f"{API}/fin/cash/register", params={"account_id": PETTY}, timeout=30)
    assert r.status_code == 200
    d = r.json()
    assert d["account"]["balance"] == 2000
    assert any(x["kind"] == "imprest_open" for x in d["rows"])


def test_replenish_at_float(sa):
    r = sa.post(f"{API}/fin/cash/petty/replenish", json={}, timeout=30)
    assert r.status_code == 422
    assert "already at its $2,000.00 float" in r.text


def test_staff_forbidden(staff):
    assert staff.get(f"{API}/fin/cash/register", timeout=30).status_code == 403
    assert staff.post(f"{API}/fin/closeout/2026-10/payout/does-not-matter", timeout=30).status_code == 403
    assert staff.post(f"{API}/fin/cash/petty/replenish", json={}, timeout=30).status_code == 403
    assert staff.get(f"{API}/fin/cash/register", params={"account_id": PETTY}, timeout=30).status_code == 403


def test_unauth_forbidden():
    assert requests.get(f"{API}/fin/cash/register", timeout=30).status_code in (401, 403)


def test_temp_bank_deposit_writes_register(sa):
    c = sa.post(f"{API}/finance/bank-accounts", json={"nickname": "TEST_TempDeposit", "institution": "TEST Bank", "last4": "9999", "opening_balance": 100}, timeout=30)
    assert c.status_code in (200, 201), c.text
    aid = c.json().get("id") or (c.json().get("account") or {}).get("id")
    try:
        d = sa.post(f"{API}/finance/bank-accounts/{aid}/deposit", json={"amount": 25.5, "memo": "TEST_dep"}, timeout=30)
        assert d.status_code in (200, 201), d.text
        reg = sa.get(f"{API}/fin/cash/register", params={"account_id": aid}, timeout=30).json()
        assert reg["account"]["balance"] == 125.5
        rows = [x for x in reg["rows"] if x["kind"] == "manual_deposit"]
        assert len(rows) == 1 and rows[0]["amount"] == 25.5 and rows[0]["balance_after"] == 125.5
    finally:
        sa.delete(f"{API}/finance/bank-accounts/{aid}", timeout=30)
