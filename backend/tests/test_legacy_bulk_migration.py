"""READ-ONLY regression for legacy bulk resident migration (preview DB). No writes."""
import os

import pytest
import requests

BASE_URL = os.environ.get("REACT_APP_BACKEND_URL").rstrip("/")
API = f"{BASE_URL}/api"
RIDS = {
    "Angelia Glover": "a4195c8f-68e3-4dc6-924d-c19a6caef538",
    "James Shaw": "ab858666-bdfe-4aba-bad9-601994d201ba",
    "Robert Jefferson Smith Jr.": "856289bf-a21d-477a-9850-b9c61459bfe6",
    "Danny Harris": "4d12bc20-bfca-4642-9f1a-5266ddd7ebd3",
    "David Lutey": "e22b84ff-64f9-4ced-90cb-c468ad9275f1",
}


@pytest.fixture(scope="module")
def s():
    r = requests.post(f"{API}/auth/login", json={"email": "qa.sa@theexchangealliance.org", "password": "QaSuper2026!x"}, timeout=30)
    assert r.status_code == 200, r.text
    ss = requests.Session()
    ss.headers.update({"Authorization": f"Bearer {r.json()['token']}"})
    return ss


# --- residents roster ---
def test_active_residents(s):
    r = s.get(f"{API}/re/residents", params={"status": "active"}, timeout=30)
    assert r.status_code == 200
    d = r.json()
    assert d["count"] == 38 and len(d["residents"]) == 38
    names = {f"{x['first_name']} {x['last_name']}" for x in d["residents"]}
    for n in RIDS:
        assert n in names, n
    assert all("_id" not in x for x in d["residents"])


def test_exited_residents(s):
    r = s.get(f"{API}/re/residents", params={"status": "exited"}, timeout=30)
    assert r.status_code == 200 and r.json()["count"] == 90


@pytest.mark.parametrize("name", list(RIDS))
def test_resident_detail(s, name):
    r = s.get(f"{API}/re/residents/{RIDS[name]}", timeout=30)
    assert r.status_code == 200, r.text
    assert r.json().get("id", r.json().get("resident", {}).get("id")) == RIDS[name]


# --- pillar summary ---
@pytest.mark.parametrize("name", list(RIDS))
def test_pillar_summary(s, name):
    r = s.get(f"{API}/re/residents/{RIDS[name]}/pillar-summary", timeout=30)
    assert r.status_code == 200, r.text
    d = r.json()
    for k in ("participant_state", "assignments", "homework", "touchpoints"):
        assert k in d
    assert isinstance(d["assignments"], list)
    print(name, "assignments", len(d["assignments"]), "touchpoints", len(d["touchpoints"]))


# --- finance balances ---
@pytest.mark.parametrize("name", list(RIDS))
def test_balances(s, name):
    r = s.get(f"{API}/fin/residents/{RIDS[name]}/balances", timeout=30)
    assert r.status_code == 200, r.text
    d = r.json()
    assert isinstance(d["balances"], dict) and isinstance(d["total"], (int, float))
    print(name, d["balances"], d["total"])


# --- pillar board ---
def test_pillar_board(s):
    r = s.get(f"{API}/re/pillar-board", timeout=60)
    assert r.status_code == 200
    d = r.json()
    assert len(d["rows"]) == 38
    c = d["counts"]
    print("counts", c)
    assert sum(1 for x in d["rows"] if x["touchpoint_due"]) == c["touchpoint_due"]
    assert c["touchpoint_due"] >= 30


# --- paychecks flagged ---
def test_flagged_paychecks(s):
    r = s.get(f"{API}/fin/paychecks", params={"status": "flagged"}, timeout=30)
    assert r.status_code == 200
    pcs = r.json()["paychecks"]
    assert len(pcs) == 14
    print("flagged residents", len({p["resident_id"] for p in pcs}))


# --- landlord invoices ---
def test_invoices(s):
    r = s.get(f"{API}/fin/invoices", timeout=60)
    assert r.status_code == 200
    assert len(r.json()["invoices"]) == 136
    assert s.get(f"{API}/fin/invoices/summary", timeout=30).status_code == 200


def test_no_auth():
    assert requests.get(f"{API}/re/pillar-board", timeout=30).status_code in (401, 403)
