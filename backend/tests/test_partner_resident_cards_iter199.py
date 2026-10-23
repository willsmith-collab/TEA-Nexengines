# Iter199: partner filtering of /re/residents/{rid}/cards and new /partner-finance endpoint
import os
import subprocess
import sys

import pytest
import requests

BASE_URL = os.environ.get("REACT_APP_BACKEND_URL").rstrip("/")
FIX = os.path.join(os.path.dirname(__file__), "ui_resident_cards_fixture.py")
RID = "ab858666-bdfe-4aba-bad9-601994d201ba"
PROFILE = {"profile", "phase", "calendar", "checkins", "documents"}
PILLAR = {"vocation", "roadmap", "lifeskills", "reviews"}
NEVER = {"notes", "memos", "archive"}


def fx(*a):
    subprocess.run([sys.executable, FIX, *a], check=True, capture_output=True)


def tok(ident, pin):
    r = requests.post(f"{BASE_URL}/api/auth/sign-in", json={"identifier": ident, "pin": pin})
    assert r.status_code == 200, r.text
    return {"Authorization": f"Bearer {r.json()['token']}"}


@pytest.fixture(scope="module")
def sa():
    return tok("qa.sa@theexchangealliance.org", "246810")


@pytest.fixture(scope="module")
def partner():
    return tok("qa.partner@theexchangealliance.org", "123456")


@pytest.fixture(scope="module")
def other_rid(sa):
    r = requests.get(f"{BASE_URL}/api/re/residents", headers=sa)
    data = r.json()
    items = data if isinstance(data, list) else data.get("items") or data.get("residents") or []
    ids = [x["id"] for x in items if x.get("id") != RID]
    assert ids
    return ids[0]


@pytest.fixture(autouse=True, scope="module")
def assign():
    fx("teardown")
    fx("setup")
    yield
    fx("teardown")


def cards(h, rid=RID):
    return requests.get(f"{BASE_URL}/api/re/residents/{rid}/cards", headers=h)


# SA regression: all 13 keys
def test_sa_all_13(sa):
    r = cards(sa)
    assert r.status_code == 200
    assert set(r.json()) == PROFILE | PILLAR | NEVER | {"financial"}


# Partner with type defaults (profile + pillar, no finance)
def test_partner_defaults(partner):
    fx("clear")
    r = cards(partner)
    assert r.status_code == 200, r.text
    assert set(r.json()) == PROFILE | PILLAR


def test_partner_finance_403_without_perm(partner):
    fx("clear")
    r = requests.get(f"{BASE_URL}/api/re/residents/{RID}/partner-finance", headers=partner)
    assert r.status_code == 403


# Grant finance, deny profile -> filtered 200
def test_partner_finance_no_profile(partner):
    fx("clear")
    fx("grant", "view_resident_finance")
    fx("deny", "view_resident_profile")
    r = cards(partner)
    assert r.status_code == 200, r.text
    keys = set(r.json())
    assert keys == PILLAR | {"financial"}
    assert not keys & NEVER


def test_partner_finance_200(partner, sa):
    fx("clear")
    fx("grant", "view_resident_finance")
    r = requests.get(f"{BASE_URL}/api/re/residents/{RID}/partner-finance", headers=partner)
    assert r.status_code == 200, r.text
    d = r.json()
    assert set(d["balances"]) >= {"checking", "savings", "loan"}
    assert isinstance(d["recent"], list)
    assert all("_id" not in x for x in d["recent"])
    assert abs(d["balances"]["savings"]) > 0
    sa_fin = cards(sa).json()["financial"]["stat"]
    assert sa_fin == f"${d['balances']['savings']:,.0f}"


def test_partner_deny_pillar_and_profile_only_finance(partner):
    fx("clear")
    fx("grant", "view_resident_finance")
    fx("deny", "view_resident_profile")
    fx("deny", "view_resident_pillar")
    r = cards(partner)
    assert r.status_code == 200
    assert set(r.json()) == {"financial"}
    fx("clear")


def test_unassigned_404(partner, other_rid):
    fx("clear")
    fx("grant", "view_resident_finance")
    assert cards(partner, other_rid).status_code == 404
    r = requests.get(f"{BASE_URL}/api/re/residents/{other_rid}/partner-finance", headers=partner)
    assert r.status_code == 404
    fx("clear")


def test_sa_partner_finance_not_partner(sa):
    # SA hitting partner-finance: documents current behaviour
    r = requests.get(f"{BASE_URL}/api/re/residents/{RID}/partner-finance", headers=sa)
    print("SA partner-finance status", r.status_code)
    assert r.status_code in (200, 403, 404)


def test_unauth():
    assert requests.get(f"{BASE_URL}/api/re/residents/{RID}/cards").status_code in (401, 403)
    assert requests.get(f"{BASE_URL}/api/re/residents/{RID}/partner-finance").status_code in (401, 403)
