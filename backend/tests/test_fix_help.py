# Fix-help: POST /api/fix/explain (AI fix steps, cache, auth) — iteration 102
import os
import uuid
import pytest
import requests

BASE_URL = os.environ.get("REACT_APP_BACKEND_URL").rstrip("/")
URL = f"{BASE_URL}/api/fix/explain"


@pytest.fixture(scope="module")
def token():
    r = requests.post(f"{BASE_URL}/api/auth/login", json={"email": "qa.sa@theexchangealliance.org", "password": "QaSuper2026!x"})
    if r.status_code != 200:
        pytest.skip("login failed")
    d = r.json()
    return d.get("token") or d.get("access_token")


@pytest.fixture(scope="module")
def payload():
    # unique details so first call is uncached (only ONE paid AI call per run)
    return {"code": "paycheck_flagged", "title": "This paycheck is flagged",
            "details": f"TEST_{uuid.uuid4().hex[:6]} Flag note: gross 500 but split adds to 450 · employer TEST"}


def test_no_auth_401(payload):
    r = requests.post(URL, json=payload)
    assert r.status_code == 401


def test_validation_422(token):
    r = requests.post(URL, json={"code": "x" * 81, "title": "t"}, headers={"Authorization": f"Bearer {token}"})
    assert r.status_code == 422
    r = requests.post(URL, json={"title": "t"}, headers={"Authorization": f"Bearer {token}"})
    assert r.status_code == 422


def test_explain_then_cached(token, payload):
    h = {"Authorization": f"Bearer {token}"}
    r = requests.post(URL, json=payload, headers=h, timeout=60)
    assert r.status_code == 200, r.text
    d = r.json()
    assert d["cached"] is False
    assert isinstance(d["steps"], list) and 3 <= len(d["steps"]) <= 6
    assert all(isinstance(s, str) and s.strip() for s in d["steps"])
    print("AI steps:", d["steps"])
    r2 = requests.post(URL, json=payload, headers=h, timeout=30)
    assert r2.status_code == 200
    d2 = r2.json()
    assert d2["cached"] is True
    assert d2["steps"] == d["steps"]
