# Problems Inbox: GET /api/problems (live, self-clearing) + cap_ops_problems desktop metric
import os

import pytest
import requests

BASE_URL = os.environ.get("REACT_APP_BACKEND_URL").rstrip("/")
API = f"{BASE_URL}/api"
CODES = {"paycheck_duplicate", "paycheck_flagged", "clearinghouse_flagged", "invoice_overpaid", "checkout_overdue",
         "pillar_review", "pillar_overdue", "conduct_low", "agreement_unsigned", "no_pin"}


@pytest.fixture(scope="module")
def H():
    r = requests.post(f"{API}/auth/login", json={"email": "qa.sa@theexchangealliance.org", "password": "QaSuper2026!x"})
    if r.status_code != 200:
        pytest.skip(f"login failed {r.status_code}")
    return {"Authorization": f"Bearer {r.json()['token']}"}


def probs(H):
    r = requests.get(f"{API}/problems", headers=H)
    assert r.status_code == 200, r.text
    return r.json()


@pytest.fixture(scope="module")
def rid(H):
    r = requests.post(f"{API}/re/residents", headers=H, json={"first_name": "TEST_Prob", "last_name": "Inbox"})
    assert r.status_code in (200, 201), r.text
    rid = r.json().get("id") or r.json().get("resident", {}).get("id")
    yield rid
    requests.post(f"{API}/re/residents/{rid}/archive", headers=H, json={"reason": "left_voluntarily"})
    d = requests.post(f"{API}/archive/items/residents/delete", headers=H, json={"ids": [rid]})
    print("cleanup delete", d.status_code, d.text[:200])


class TestProblems:
    def test_requires_auth(self):
        assert requests.get(f"{API}/problems").status_code in (401, 403)

    def test_shape(self, H):
        d = probs(H)
        assert isinstance(d["problems"], list) and d["total"] == len(d["problems"])
        assert sum(d["counts"].values()) == d["total"]
        assert set(d["counts"]) <= CODES, d["counts"]
        ids = [p["id"] for p in d["problems"]]
        assert len(ids) == len(set(ids)), "duplicate problem ids"
        for p in d["problems"]:
            assert {"id", "code", "title", "detail", "resident_id", "resident_name", "since", "ctx"} <= set(p)
            assert p["id"].startswith(p["code"] + ":")
            if p["resident_id"]:
                assert p["resident_name"] and p["ctx"]["residentId"] == p["resident_id"]
        print("total", d["total"], d["counts"])

    def test_archived_excluded(self, H):
        arch = requests.get(f"{API}/re/residents", headers=H, params={"view": "archived", "limit": 500})
        if arch.status_code != 200:
            pytest.skip("cannot list archived")
        body = arch.json()
        items = body if isinstance(body, list) else body.get("items") or body.get("residents") or []
        aids = {x["id"] for x in items if x.get("status") == "archived"}
        assert aids, "no archived residents to check"
        assert not [p for p in probs(H)["problems"] if p["resident_id"] in aids]

    def test_paycheck_ctx(self, H):
        for p in probs(H)["problems"]:
            if p["code"].startswith("paycheck_"):
                assert p["ctx"].get("paycheckId") == p["id"].split(":", 1)[1]

    def test_self_clearing(self, H, rid):
        ids = {p["id"] for p in probs(H)["problems"]}
        assert f"agreement_unsigned:{rid}" in ids and f"no_pin:{rid}" in ids
        r = requests.post(f"{API}/re/residents/{rid}/lifepass-pin", headers=H, json={"pin": "135791", "phone": "8435550123"})
        assert r.status_code == 200, r.text
        ids = {p["id"] for p in probs(H)["problems"]}
        assert f"no_pin:{rid}" not in ids and f"agreement_unsigned:{rid}" in ids
        a = requests.post(f"{API}/re/residents/{rid}/archive", headers=H, json={"reason": "left_voluntarily"})
        assert a.status_code == 200, a.text
        assert not [p for p in probs(H)["problems"] if p["resident_id"] == rid]

    def test_desktop_metric(self, H):
        total = probs(H)["total"]
        r = requests.get(f"{API}/nex-os/capability-metrics", headers=H)
        if r.status_code != 200:
            pytest.skip(f"desktop endpoint {r.status_code}")
        txt = r.text
        assert "cap_ops_problems" in txt and f"{total} OPEN" in txt
