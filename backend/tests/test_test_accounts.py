# Test accounts (re_residents.is_test): SA preview/counts/flag API, list filtering, single-record bypass, partner scope, totals.
# Expects the 4 Z- residents already FLAGGED (backfill done in iteration 245). Leaves them flagged.
import json
import os
import uuid
from datetime import datetime, timezone

import pytest
import requests
from pymongo import MongoClient

BASE = open("/app/frontend/.env").read().split("REACT_APP_BACKEND_URL=")[1].split()[0].rstrip("/")
ZIDS = ["a142a15d-3913-4c9c-820c-ed389613c8d9", "deca1816-c1e9-46b7-8105-fec506831842",
        "988b98c4-307f-495f-bda3-7bdfd2fc0680", "74490b99-3db6-46ea-b815-2989fe133349"]
PARTNER_ID = "327abddd-b35e-4ee8-b520-c01962ff7bc4"


def _env():
    out = {}
    for ln in open("/app/backend/.env"):
        if "=" in ln:
            k, v = ln.strip().split("=", 1)
            out[k] = v.strip('"')
    return out


E = _env()
mdb = MongoClient(E["MONGO_URL"])[E["DB_NAME"]]


def _login(ident, pin):
    s = requests.Session()
    r = s.post(f"{BASE}/api/auth/sign-in", json={"identifier": ident, "pin": pin}, timeout=60)
    assert r.status_code == 200, r.text
    s.headers["Authorization"] = f"Bearer {r.json()['token']}"
    return s


@pytest.fixture(scope="module")
def sa():
    return _login("qa.sa@theexchangealliance.org", "246810")


@pytest.fixture(scope="module")
def partner():
    return _login("qa.partner@theexchangealliance.org", "123456")


def _ids(body):
    return {x["id"] for x in body.get("residents", [])}


# --- preview / counts / RBAC
def test_preview_lists_4_candidates(sa):
    r = sa.get(f"{BASE}/api/re/test-accounts/preview")
    assert r.status_code == 200
    c = {x["name"]: x["ledger_rows"] for x in r.json()["candidates"]}
    assert c == {"Z-WILL SMITH": 64, "Z-Andrew McDonald": 25, "Z-Heather Alexander": 25, "Z-Tim Boatright": 30}
    assert r.json()["flagged"] == 4


@pytest.mark.parametrize("method,path", [("get", "/preview"), ("get", "/counts"), ("post", "/confirm"), ("patch", f"/{ZIDS[0]}")])
def test_non_sa_forbidden(partner, method, path):
    body = {"resident_ids": []} if method == "post" else {"is_test": False} if method == "patch" else None
    r = getattr(partner, method)(f"{BASE}/api/re/test-accounts{path}", json=body)
    assert r.status_code in (403, 404), r.text  # partner gate may 404 a resident id first
    assert mdb.re_residents.count_documents({"id": {"$in": ZIDS}, "is_test": True}) == 4


def test_counts_with_vs_real(sa):
    r = sa.get(f"{BASE}/api/re/test-accounts/counts")
    assert r.status_code == 200
    d = r.json()
    assert sorted(d["test_ids"]) == sorted(ZIDS)
    assert d["with_tests"]["Ledger rows"] - d["real_only"]["Ledger rows"] == 144
    assert d["with_tests"]["Residents active"] - d["real_only"]["Residents active"] == 4


def test_raw_ledger_untouched():
    assert mdb.fin_transactions.count_documents({"resident_id": {"$in": ZIDS}}) == 144


# --- list + include_tests
def test_list_excludes_and_sa_include(sa):
    off = sa.get(f"{BASE}/api/re/residents").json()
    on = sa.get(f"{BASE}/api/re/residents", params={"include_tests": "true"}).json()
    assert not (_ids(off) & set(ZIDS))
    assert set(ZIDS) <= _ids(on)
    assert all(x.get("is_test") for x in on["residents"] if x["id"] in ZIDS)


def test_non_sa_include_tests_ignored(partner):
    r = partner.get(f"{BASE}/api/re/residents", params={"include_tests": "true"})
    assert r.status_code == 200
    assert not (_ids(r.json()) & set(ZIDS))


# --- single-record bypass
@pytest.mark.parametrize("path", ["/api/re/residents/{z}", "/api/fin/residents/{z}/balances", "/api/fin/residents/{z}/ledger"])
def test_z_file_opens(sa, path):
    r = sa.get(f"{BASE}{path.format(z=ZIDS[0])}")
    assert r.status_code == 200, r.text
    if path.endswith("ledger"):
        assert r.json()["total"] == 64


# --- totals
def test_totals_exclude_z(sa):
    for p in ["/api/problems", "/api/fin/pay-source", "/api/sch/residents-picker", "/api/fin/residents", "/api/fin/recap"]:
        r = sa.get(f"{BASE}{p}", timeout=120)
        assert r.status_code == 200, p
        body = {k: v for k, v in r.json().items() if k != "cleared"}  # cleared[] lists the 'test account' audit records by design
        assert not any(z in json.dumps(body) for z in ZIDS), f"Z id leaked in {p}"


def test_problem_obsolete_records():
    assert mdb.sys_problem_obsolete.count_documents({"reason": "test account", "snapshot.resident_id": {"$in": ZIDS}}) >= 6


# --- partner scope: assigned Z resident still hidden
def test_partner_cannot_see_assigned_z(partner):
    aid = f"TEST_{uuid.uuid4()}"
    mdb.par_assignments.insert_one({"id": aid, "partner_id": PARTNER_ID, "resident_id": ZIDS[1], "status": "active",
                                    "created_at": datetime.now(timezone.utc).isoformat()})
    try:
        r = partner.get(f"{BASE}/api/re/residents")
        assert r.status_code == 200
        assert ZIDS[1] not in _ids(r.json())
        r2 = partner.get(f"{BASE}/api/re/residents/{ZIDS[1]}")
        assert r2.status_code in (403, 404)
    finally:
        mdb.par_assignments.delete_one({"id": aid})


# --- flag switch round-trip (ends flagged)
def test_unflag_then_reflag(sa):
    z = ZIDS[3]
    n0 = mdb.sys_console_audit.count_documents({"target_kind": "resident_test_flag", "target_id": z})
    try:
        r = sa.patch(f"{BASE}/api/re/test-accounts/{z}", json={"is_test": False})
        assert r.status_code == 200 and r.json()["is_test"] is False
        assert z in _ids(sa.get(f"{BASE}/api/re/residents").json())
        assert z in sa.get(f"{BASE}/api/sch/residents-picker").text
    finally:
        r = sa.patch(f"{BASE}/api/re/test-accounts/{z}", json={"is_test": True})
    assert r.status_code == 200 and r.json()["is_test"] is True
    assert z not in _ids(sa.get(f"{BASE}/api/re/residents").json())
    acts = [a["action"] for a in mdb.sys_console_audit.find({"target_kind": "resident_test_flag", "target_id": z}).sort("at", 1)][n0:]
    assert acts == ["unflag_test", "flag_test"]


def test_patch_404(sa):
    assert sa.patch(f"{BASE}/api/re/test-accounts/nope-xyz", json={"is_test": True}).status_code == 404
