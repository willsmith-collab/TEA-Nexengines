# Finance Report: Money Out / Money In breakdown parts (summary.out_parts / in_parts)
import os
import pytest
import requests

BASE_URL = os.environ.get("REACT_APP_BACKEND_URL").rstrip("/")


@pytest.fixture(scope="module")
def client():
    s = requests.Session()
    r = s.post(f"{BASE_URL}/api/auth/sign-in", json={"identifier": "qa.sa@theexchangealliance.org", "pin": "246810"})
    if r.status_code != 200:
        pytest.skip(f"sign-in failed {r.status_code}")
    tok = r.json().get("token") or r.json().get("access_token")
    if tok:
        s.headers["Authorization"] = f"Bearer {tok}"
    return s


def _flow(client, month):
    r = client.get(f"{BASE_URL}/api/fin/flow", params={"month": month})
    assert r.status_code == 200, r.text[:300]
    return r.json()


def _parts(s, k):
    return {x["key"]: x for x in s[k]}


def test_may_out_parts(client):
    s = _flow(client, "2026-05")["summary"]
    p = _parts(s, "out_parts")
    assert p["payouts"]["amount"] == pytest.approx(2584.08, abs=0.01)
    assert p["landlord"]["amount"] == pytest.approx(1925, abs=0.01)
    assert p["payroll"]["amount"] == pytest.approx(9240, abs=0.01)
    assert p["program"]["amount"] == pytest.approx(2278.53, abs=0.01)
    assert p["payouts"]["cat"] == "payouts" and p["landlord"]["cat"] == "rent"
    assert p["payroll"]["cat"] == "spending" and p["program"]["cat"] == "spending"
    assert sum(x["amount"] for x in s["out_parts"]) == pytest.approx(s["out"], abs=0.02)
    assert s["out"] == pytest.approx(16027.61, abs=0.01)


def test_may_in_parts(client):
    s = _flow(client, "2026-05")["summary"]
    p = _parts(s, "in_parts")
    assert p["employer"]["amount"] == pytest.approx(5168.45, abs=0.01)
    assert sum(x["amount"] for x in s["in_parts"]) == pytest.approx(s["in"], abs=0.02)


def test_part_cats_exist_in_categories(client):
    d = _flow(client, "2026-05")
    keys = {c["key"] for c in d["categories"]}
    for x in d["summary"]["out_parts"] + d["summary"]["in_parts"]:
        assert x["cat"] in keys


@pytest.mark.parametrize("month", ["2026-09", "2026-06", "2026-04", "2026-03"])
def test_other_months_parts_sum(client, month):
    s = _flow(client, month)["summary"]
    assert sum(x["amount"] for x in s.get("out_parts", [])) == pytest.approx(s["out"], abs=0.02)
    assert sum(x["amount"] for x in s.get("in_parts", [])) == pytest.approx(s["in"], abs=0.02)


def test_recap_may(client):
    r = client.get(f"{BASE_URL}/api/fin/recap", params={"month": "2026-05"})
    assert r.status_code == 200, r.text[:300]
    txt = r.text
    for v in ("5168.45", "16027.61", "6374.32"):
        assert v in txt or v.replace(".", ",") in txt
