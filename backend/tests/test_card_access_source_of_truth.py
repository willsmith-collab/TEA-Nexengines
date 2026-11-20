# Access Matrix = source of truth: card holders (staff/partner) reach SA-gated card routes; view-only → 403 on writes; non-holders → 403.
# Read-only: write probes send invalid bodies so a passing auth check returns 422 and never creates a record.
import os
import time

import jwt
import pytest
import requests
from dotenv import dotenv_values

BASE_URL = os.environ.get("REACT_APP_BACKEND_URL") or dotenv_values("/app/frontend/.env").get("REACT_APP_BACKEND_URL")
BASE_URL = BASE_URL.rstrip("/")
SECRET = dotenv_values("/app/backend/.env")["JWT_SECRET"]

USERS = {
    "andrew": ("073dc3c9-1f35-4593-82c6-c030ea0b349d", "andrew.m@theexchangealliance.com"),  # staff, edit
    "tim": ("8d3ed901-98a3-48dc-8547-e6bb43ef1aae", "tim.b@hoh2life.com"),  # staff, view
    "joe": ("par-a2359c5d-2abc-4ca1-bc82-74096c2dd096", "a2359c5d-2abc-4ca1-bc82-74096c2dd096@partner.desk"),  # partner desk, edit
    "adam": ("par-355712ac-7a92-4444-89e8-312d0ebeae1d", "355712ac-7a92-4444-89e8-312d0ebeae1d@partner.desk"),  # partner, no par_01
}


def tok(name):
    uid, email = USERS[name]
    now = int(time.time())
    return jwt.encode({"sub": uid, "email": email, "type": "access", "iat": now - 5, "exp": now + 3600}, SECRET, "HS256")


def call(name, method, path, **kw):
    return requests.request(method, f"{BASE_URL}{path}", headers={"Authorization": f"Bearer {tok(name)}"}, timeout=30, **kw)


READS = ["/api/par/partners", "/api/par/stats", "/api/par/assignments", "/api/par/sponsorships", "/api/fin/recap",
         "/api/fin/director-credits", "/api/fin/payroll", "/api/fin/agency-distributions"]


@pytest.mark.parametrize("who", ["andrew", "tim", "joe"])
@pytest.mark.parametrize("path", READS)
def test_holder_reads_ok(who, path):
    r = call(who, "GET", path)
    assert r.status_code == 200, f"{who} {path} -> {r.status_code} {r.text[:120]}"
    assert isinstance(r.json(), dict)


def test_org_ledger_edit_holder_ok():
    r = call("andrew", "GET", "/api/fin/org-ledger")
    assert r.status_code == 200 and "months" in r.json()


def test_org_ledger_non_holder_denied():
    assert call("tim", "GET", "/api/fin/org-ledger").status_code == 403


@pytest.mark.parametrize("path", ["/api/par/partners", "/api/par/sponsorships", "/api/fin/director-credits", "/api/fin/payroll", "/api/fin/agency-distributions"])
def test_view_only_write_403(path):
    r = call("tim", "POST", path, json={"__invalid": 1})
    assert r.status_code == 403 and r.json()["detail"] == "Read only on this card"


def test_edit_holder_write_passes_auth():
    r = call("andrew", "POST", "/api/par/partners", json={"__invalid": 1})
    assert r.status_code == 422  # past auth; validation stops it, nothing created


@pytest.mark.parametrize("path", ["/api/par/partners", "/api/par/sponsorships"])
def test_non_holder_denied(path):
    r = call("adam", "GET", path)
    assert r.status_code == 403 and "access to this card" in r.json()["detail"]
