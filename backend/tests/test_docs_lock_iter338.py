"""Iter338: 'Lock access until signed' on library docs — PATCH persistence, locks_access/locked counts on /docs/me, /docs/resident; SA exemption.
Run with fixture: python3 tests/lock_fixture_iter338.py make ; pytest tests/test_docs_lock_iter338.py -p no:xdist -o addopts='' ; ... rm"""
import os

import pytest
import requests

BASE = os.environ.get("REACT_APP_BACKEND_URL") or open("/app/frontend/.env").read().split("REACT_APP_BACKEND_URL=")[1].split()[0]
BASE = BASE.rstrip("/") + "/api"
STAFF_LIB = "5f521e6b-641c-47bc-a3c9-51b191dcfa03"
RES_LIB = "7ef88b99-4077-454a-a54a-1dc5bf662d9c"


def login(ident, pin):
    r = requests.post(f"{BASE}/auth/sign-in", json={"identifier": ident, "pin": pin}, timeout=30)
    assert r.status_code == 200, r.text
    d = r.json()
    return d.get("token") or d.get("access_token")


@pytest.fixture(scope="module")
def sa():
    return {"Authorization": f"Bearer {login('qa.sa@theexchangealliance.org', '246810')}"}


@pytest.fixture(scope="module")
def staff():
    return {"Authorization": f"Bearer {login('test.iter338.staff@theexchangealliance.org', '975310')}"}


@pytest.fixture(scope="module")
def rtok():
    return open("/tmp/iter338_token").read().strip()


@pytest.fixture(scope="module", autouse=True)
def unlock_after(sa):
    yield
    for lid in (STAFF_LIB, RES_LIB):
        requests.patch(f"{BASE}/docs/library/{lid}", json={"lock_access": False}, headers=sa, timeout=30)


def lib_row(sa, lid):
    rows = requests.get(f"{BASE}/docs/library", headers=sa, timeout=30).json()
    rows = rows.get("library") or rows.get("documents") or rows.get("items") or rows if isinstance(rows, dict) else rows
    return next(x for x in rows if x["id"] == lid)


# Library: lock toggle persists
def test_patch_lock_persists(sa):
    r = requests.patch(f"{BASE}/docs/library/{STAFF_LIB}", json={"lock_access": True}, headers=sa, timeout=30)
    assert r.status_code == 200 and r.json()["lock_access"] is True
    assert lib_row(sa, STAFF_LIB)["lock_access"] is True


def test_staff_locked_count(staff):
    d = requests.get(f"{BASE}/docs/me", headers=staff, timeout=30).json()
    row = next(x for x in d["documents"] if x["library_id"] == STAFF_LIB)
    assert row["status"] == "pending" and row["locks_access"] is True
    assert d["locked"] == 1
    others = [x for x in d["documents"] if x["library_id"] != STAFF_LIB]
    assert all(x["locks_access"] is False for x in others)


def test_staff_cannot_toggle(staff):
    r = requests.patch(f"{BASE}/docs/library/{STAFF_LIB}", json={"lock_access": False}, headers=staff, timeout=30)
    assert r.status_code == 403


def test_sa_never_locked(sa):
    d = requests.get(f"{BASE}/docs/me", headers=sa, timeout=30).json()
    assert d["locked"] == 0


def test_resident_locked_count(sa, rtok):
    requests.patch(f"{BASE}/docs/library/{RES_LIB}", json={"lock_access": True}, headers=sa, timeout=30)
    d = requests.get(f"{BASE}/docs/resident", params={"token": rtok}, timeout=30).json()
    row = next(x for x in d["documents"] if x["library_id"] == RES_LIB)
    assert row["locks_access"] is True and d["locked"] == 1
    f = requests.get(f"{BASE}/docs/resident/{row['id']}/form", params={"token": rtok}, timeout=30)
    assert f.status_code == 200 and len(f.json()["fields"]) > 0


def test_unlock_persists(sa, staff):
    r = requests.patch(f"{BASE}/docs/library/{STAFF_LIB}", json={"lock_access": False}, headers=sa, timeout=30)
    assert r.status_code == 200 and r.json()["lock_access"] is False
    assert lib_row(sa, STAFF_LIB)["lock_access"] is False
    assert requests.get(f"{BASE}/docs/me", headers=staff, timeout=30).json()["locked"] == 0


def test_partner_requires_auth():
    assert requests.get(f"{BASE}/docs/partner", timeout=30).status_code in (401, 403)
