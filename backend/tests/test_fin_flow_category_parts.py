# Finance Report category views: Rent/Cash parts, CM/Overhead parts, savings withdrawals in Savings, Check amount flags
import os
from collections import defaultdict
from datetime import date, timedelta
import pytest
import requests

BASE_URL = os.environ.get("REACT_APP_BACKEND_URL").rstrip("/")
WD = "Resident savings withdrawal paid"


@pytest.fixture(scope="module")
def client():
    s = requests.Session()
    r = s.post(f"{BASE_URL}/api/auth/sign-in", json={"identifier": "qa.sa@theexchangealliance.org", "pin": "246810"})
    if r.status_code != 200:
        pytest.skip(f"sign-in failed {r.status_code}")
    tok = r.json().get("token") or r.json().get("access_token")
    if tok:
        s.headers["Authorization"] = f"Bearer {tok}"
    return s


_cache = {}


def cat(client, key, month="all"):
    if (key, month) not in _cache:
        r = client.get(f"{BASE_URL}/api/fin/flow/category/{key}", params={"month": month}, timeout=90)
        assert r.status_code == 200, r.text[:300]
        _cache[(key, month)] = r.json()
    return _cache[(key, month)]


def fri(d):
    d = date.fromisoformat(d[:10])
    return d + timedelta(days=(4 - d.weekday()) % 7)


def check_flags(rows, pk, buckets, limit):
    week = defaultdict(float)
    for x in rows:
        if x["part"] == pk and not x.get("voided") and not x.get("void_of") and x.get("type") not in ("fee", "track"):
            wk = (x.get("resident_id"), fri(x.get("earned_date") or x["effective_date"]))
            x["_wk"] = wk
            week[wk] += x["amount"] if x["direction"] == "credit" else -x["amount"]
    bad = []
    for x in rows:
        wk = x.get("_wk")
        exp = bool(wk and ((x["direction"] == "credit" and x["amount"] > limit + 0.004) or week[wk] > limit + 0.004))
        if exp != bool(x.get("check_amount")):
            bad.append((x["id"], exp, x.get("check_amount")))
        if x.get("check_amount"):
            assert x["part"] == pk and x.get("check_reason", "").startswith(f"Over ${limit:,.0f}")
    return bad


def test_accounts_parts(client):
    d = cat(client, "accounts")
    assert d["parts"] == [{"key": "rent", "label": "Rent escrow", "limit": 175.0}, {"key": "cash", "label": "Cash in hand", "limit": None}]
    rows = d["transactions"]
    assert rows
    assert all(x.get("part") in ("rent", "cash") for x in rows)
    for x in rows:
        if x["part"] == "rent":
            assert (x.get("ledger_bucket") or x.get("bucket")) == "escrow", x["id"]
    assert not [x for x in rows if x.get("type_label") == WD]
    print("accounts rows", len(rows), "rent", sum(x["part"] == "rent" for x in rows))


def test_fees_parts(client):
    d = cat(client, "fees")
    assert d["parts"][0] == {"key": "cm", "label": "Case management", "limit": 125.0}
    assert d["parts"][1]["key"] == "overhead"
    rows = d["transactions"]
    assert all(x.get("part") in ("cm", "overhead") for x in rows)
    for x in rows:
        if x["part"] == "cm":
            assert (x.get("ledger_bucket") or x.get("bucket")) == "program_fee", x["id"]


def test_savings_has_withdrawals(client):
    d = cat(client, "savings")
    assert d["parts"] == []
    wd = [x for x in d["transactions"] if x.get("type_label") == WD]
    assert wd, "no savings withdrawal paid lines in savings"
    assert all(x["direction"] == "debit" for x in wd)
    assert not any("part" in x or x.get("check_amount") for x in d["transactions"])


def test_accounts_check_flags(client):
    rows = cat(client, "accounts")["transactions"]
    assert check_flags(rows, "rent", ("escrow",), 175.0) == []
    print("flagged rent", sum(bool(x.get("check_amount")) for x in rows))


def test_fees_check_flags(client):
    rows = cat(client, "fees")["transactions"]
    assert check_flags(rows, "cm", ("program_fee",), 125.0) == []
    print("flagged cm", sum(bool(x.get("check_amount")) for x in rows))


def test_flag_rows_without_resident(client):
    """Rows with no resident_id get grouped into one shared week bucket - report how many are flagged"""
    for k in ("accounts", "fees"):
        rows = cat(client, k)["transactions"]
        n = [x for x in rows if x.get("check_amount") and not x.get("resident_id")]
        print(k, "flagged without resident_id:", len(n), [(x["resident_name"], x["amount"], x["check_reason"]) for x in n[:5]])


@pytest.mark.parametrize("month", ["2026-05", "2026-09", "2026-10"])
def test_months_parts(client, month):
    for k in ("accounts", "fees"):
        d = cat(client, k, month)
        assert len(d["parts"]) == 2
        assert all("part" in x for x in d["transactions"])
    assert not [x for x in cat(client, "accounts", month)["transactions"] if x.get("type_label") == WD]


@pytest.mark.parametrize("month", ["all", "2026-05"])
def test_flow_regression(client, month):
    r = client.get(f"{BASE_URL}/api/fin/flow", params={"month": month}, timeout=90)
    assert r.status_code == 200
    j = r.json()
    assert "summary" in j and "categories" in j


def test_paychecks_vendor_status(client):
    rows = cat(client, "paychecks")["transactions"]
    assert all(x.get("vendor_status") in ("waiting", "received") for x in rows if not x.get("from_statement") and not x.get("from_vendor"))
