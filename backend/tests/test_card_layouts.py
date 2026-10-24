# Card layouts API: GET/PUT /api/card-layouts/{board} (SA-only write, shared read)
import os
import pytest
import requests

BASE_URL = os.environ.get("REACT_APP_BACKEND_URL").rstrip("/")
BOARD = "test_layout_board"


def _token(identifier, pin):
    r = requests.post(f"{BASE_URL}/api/auth/sign-in", json={"identifier": identifier, "pin": pin})
    if r.status_code != 200:
        pytest.skip(f"sign-in failed for {identifier}: {r.status_code}")
    return r.json()["token"]


@pytest.fixture(scope="module")
def sa():
    s = requests.Session()
    s.headers["Authorization"] = f"Bearer {_token('qa.sa@theexchangealliance.org', '246810')}"
    yield s
    s.put(f"{BASE_URL}/api/card-layouts/{BOARD}", json={"order": [], "hidden": []})


@pytest.fixture(scope="module")
def partner():
    s = requests.Session()
    s.headers["Authorization"] = f"Bearer {_token('qa.partner@theexchangealliance.org', '123456')}"
    return s


def test_get_default_empty(sa):
    r = sa.get(f"{BASE_URL}/api/card-layouts/never_saved_board_xyz")
    assert r.status_code == 200
    assert r.json() == {"board": "never_saved_board_xyz", "order": [], "hidden": []}


def test_unauthenticated_get_rejected():
    r = requests.get(f"{BASE_URL}/api/card-layouts/{BOARD}")
    assert r.status_code in (401, 403)


def test_sa_put_and_persist(sa, partner):
    body = {"order": ["c", "a", "b"], "hidden": ["b"]}
    r = sa.put(f"{BASE_URL}/api/card-layouts/{BOARD}", json=body)
    assert r.status_code == 200
    d = r.json()
    assert d["order"] == ["c", "a", "b"] and d["hidden"] == ["b"] and "_id" not in d
    g = sa.get(f"{BASE_URL}/api/card-layouts/{BOARD}").json()
    assert g["order"] == ["c", "a", "b"] and g["hidden"] == ["b"] and "_id" not in g
    # partner sees same layout
    p = partner.get(f"{BASE_URL}/api/card-layouts/{BOARD}")
    assert p.status_code == 200
    assert p.json()["order"] == ["c", "a", "b"] and p.json()["hidden"] == ["b"]


def test_partner_put_forbidden(partner):
    r = partner.put(f"{BASE_URL}/api/card-layouts/{BOARD}", json={"order": ["x"], "hidden": []})
    assert r.status_code == 403


def test_invalid_board_422(sa):
    for bad in ["A", "Bad.Board", "has%20space", "UPPER_case"]:
        r = sa.get(f"{BASE_URL}/api/card-layouts/{bad}")
        assert r.status_code == 422, bad
        r = sa.put(f"{BASE_URL}/api/card-layouts/{bad}", json={"order": [], "hidden": []})
        assert r.status_code == 422, bad


def test_put_invalid_body_422(sa):
    r = sa.put(f"{BASE_URL}/api/card-layouts/{BOARD}", json={"order": "notalist"})
    assert r.status_code == 422


def test_reset_to_default(sa):
    r = sa.put(f"{BASE_URL}/api/card-layouts/{BOARD}", json={"order": [], "hidden": []})
    assert r.status_code == 200
    g = sa.get(f"{BASE_URL}/api/card-layouts/{BOARD}").json()
    assert g["order"] == [] and g["hidden"] == []
