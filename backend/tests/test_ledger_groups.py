# Ledger groups filter (rent_cm / savings / ncn / corrections, comma-combined) — read-only
import os
import re
import pytest
import requests

BASE_URL = os.environ.get("REACT_APP_BACKEND_URL").rstrip("/")
RID = "633fe15a-af7d-45e1-9a2a-22ea0b2dc7c8"
NCN_RE = re.compile(r"\bncn\b|no[\s-]?call", re.I)


@pytest.fixture(scope="module")
def s():
    r = requests.post(f"{BASE_URL}/api/auth/sign-in", json={"identifier": "qa.sa@theexchangealliance.org", "pin": "246810"})
    if r.status_code != 200:
        pytest.skip(f"auth failed {r.status_code}")
    tok = r.json().get("token") or r.json().get("access_token")
    ss = requests.Session()
    ss.headers["Authorization"] = f"Bearer {tok}"
    return ss


def led(s, **p):
    p.setdefault("page_size", 200)
    r = s.get(f"{BASE_URL}/api/fin/residents/{RID}/ledger", params=p)
    assert r.status_code == 200, r.text
    return r.json()


def test_all_rows(s):
    assert led(s)["total"] == 102


@pytest.mark.parametrize("g,n", [("rent_cm", 21), ("savings", 9), ("ncn", 3), ("corrections", 21)])
def test_group_counts(s, g, n):
    assert led(s, groups=g)["total"] == n


def test_rent_cm_rows(s):
    assert all(t["bucket"] in ("escrow", "program_fee") for t in led(s, groups="rent_cm")["items"])


def test_savings_rows(s):
    assert all(t["bucket"] == "savings" or t["type"] in ("savings_deposit", "savings_withdrawal") for t in led(s, groups="savings")["items"])


def test_ncn_rows(s):
    assert all(t["bucket"] == "penalty" or t["type"] == "penalty" or NCN_RE.search(t.get("description") or "") for t in led(s, groups="ncn")["items"])


def test_corrections_rows(s):
    assert all(t["type"] in ("correction", "adjustment", "paycheck_correction") for t in led(s, groups="corrections")["items"])


def test_union(s):
    a = {t["id"] for t in led(s, groups="rent_cm")["items"]}
    b = {t["id"] for t in led(s, groups="corrections")["items"]}
    d = led(s, groups="rent_cm,corrections")
    assert d["total"] == 42 and {t["id"] for t in d["items"]} == a | b


def test_all_four(s):
    ids = set()
    for g in ("rent_cm", "savings", "ncn", "corrections"):
        ids |= {t["id"] for t in led(s, groups=g)["items"]}
    assert led(s, groups="rent_cm,savings,ncn,corrections")["total"] == len(ids)


def test_unknown_group_ignored(s):
    assert led(s, groups="bogus")["total"] == 102
    assert led(s, groups="ncn,bogus")["total"] == 3


def test_groups_with_bucket_and_dates(s):
    assert led(s, groups="rent_cm", bucket="escrow")["total"] <= 21
    assert led(s, groups="corrections", date_from="2099-01-01")["total"] == 0


def test_paging_and_source_counts(s):
    d = led(s, groups="rent_cm,corrections", page=2, page_size=25)
    assert d["page"] == 2 and len(d["items"]) == 17
    assert d["source_counts"]["old"] + d["source_counts"]["new"] == 42


def test_unauth():
    assert requests.get(f"{BASE_URL}/api/fin/residents/{RID}/ledger?groups=ncn").status_code in (401, 403)
