"""Focused check: GET /admin/users has_pin projection correctness."""
import os
import pytest
import requests
from dotenv import dotenv_values

fe = dotenv_values("/app/frontend/.env")
BASE_URL = (os.environ.get("REACT_APP_BACKEND_URL") or fe.get("REACT_APP_BACKEND_URL")).rstrip("/")
API = f"{BASE_URL}/api"
OWNER = ("william@nexengines.com", "qz4CDXZirHsKDuMM9mHoLg")
TMP_EMAIL = "qa-pin-probe@example.com"
TMP_PW = "PinProbe123"


def _login(e, p):
    return requests.post(f"{API}/auth/login", json={"email": e, "password": p}, timeout=30)


@pytest.fixture(scope="module")
def owner():
    r = _login(*OWNER)
    assert r.status_code == 200, r.text[:200]
    s = requests.Session()
    s.headers.update({"Authorization": f"Bearer {r.json()['token']}"})
    return s


def test_has_pin_true_after_pin_set(owner):
    # cleanup leftovers
    for u in owner.get(f"{API}/admin/users", timeout=30).json()["users"]:
        if u["email"] == TMP_EMAIL:
            owner.delete(f"{API}/admin/users/{u['id']}", timeout=30)

    cr = owner.post(f"{API}/admin/users", json={"name": "Pin Probe", "email": TMP_EMAIL, "password": TMP_PW}, timeout=30)
    assert cr.status_code == 200, cr.text[:200]
    uid = cr.json()["user"]["id"]
    try:
        tok = _login(TMP_EMAIL, TMP_PW).json()["token"]
        pr = requests.post(f"{API}/auth/pin/set", json={"pin": "123456"},
                           headers={"Authorization": f"Bearer {tok}"}, timeout=30)
        assert pr.status_code == 200, pr.text[:200]
        assert pr.json()["has_pin"] is True

        listed = owner.get(f"{API}/admin/users", timeout=30).json()["users"]
        row = [u for u in listed if u["id"] == uid][0]
        assert row["has_pin"] is True, "GET /admin/users has_pin is False even though pin_hash exists (pin_hash excluded by projection)"
    finally:
        owner.delete(f"{API}/admin/users/{uid}", timeout=30)
