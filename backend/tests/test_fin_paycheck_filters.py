# Paycheck Intake filters: employed flag + paycheck_this_week on GET /api/fin/residents, PATCH employed
import os
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

import pytest
import requests

BASE_URL = os.environ.get("REACT_APP_BACKEND_URL").rstrip("/")


def _signin(identifier, pin):
    r = requests.post(f"{BASE_URL}/api/auth/sign-in", json={"identifier": identifier, "pin": pin}, timeout=30)
    if r.status_code != 200:
        return None
    d = r.json()
    return d.get("token") or d.get("access_token")


@pytest.fixture(scope="module")
def sa():
    t = _signin("qa.sa@theexchangealliance.org", "246810")
    if not t:
        pytest.skip("SA sign-in failed")
    s = requests.Session()
    s.headers.update({"Authorization": f"Bearer {t}"})
    return s


@pytest.fixture(scope="module")
def roster(sa):
    r = sa.get(f"{BASE_URL}/api/fin/residents", params={"status": "active"}, timeout=60)
    assert r.status_code == 200
    return r.json()


def test_residents_shape(roster):
    assert isinstance(roster["residents"], list) and roster["residents"]
    for x in roster["residents"]:
        assert isinstance(x["employed"], bool)
        assert isinstance(x["paycheck_this_week"], bool)
        for k in ("id", "first_name", "last_name", "balances"):
            assert k in x
        assert "fin_employed" not in x and "_id" not in x
    assert {"active", "archived", "all", "inactive"} <= set(roster["counts"])
    assert "buckets" in roster


def test_week_is_sat_fri_et(roster):  # week changed to Sat→Fri pay week (iteration 319)
    wk = roster["week"]
    s, e = date.fromisoformat(wk["start"]), date.fromisoformat(wk["end"])
    assert s.weekday() == 5 and e - s == timedelta(days=6)
    today = datetime.now(ZoneInfo("America/New_York")).date()
    assert s <= today <= e


def test_status_all_and_archived(sa):
    for st in ("all", "archived"):
        r = sa.get(f"{BASE_URL}/api/fin/residents", params={"status": st}, timeout=60)
        assert r.status_code == 200
        assert all("employed" in x and "paycheck_this_week" in x for x in r.json()["residents"])


def test_patch_employed_real_resident_reflects_in_get(sa, roster):
    target = next(x for x in roster["residents"] if not x["employed"])
    rid = target["id"]
    try:
        r = sa.patch(f"{BASE_URL}/api/fin/residents/{rid}/employed", json={"employed": True}, timeout=30)
        assert r.status_code == 200
        g = sa.get(f"{BASE_URL}/api/fin/residents", params={"status": "active"}, timeout=60).json()
        assert next(x for x in g["residents"] if x["id"] == rid)["employed"] is True
    finally:
        sa.patch(f"{BASE_URL}/api/fin/residents/{rid}/employed", json={"employed": False}, timeout=30)
    g = sa.get(f"{BASE_URL}/api/fin/residents", params={"status": "active"}, timeout=60).json()
    assert next(x for x in g["residents"] if x["id"] == rid)["employed"] is False


def test_patch_unknown_404(sa):
    r = sa.patch(f"{BASE_URL}/api/fin/residents/does-not-exist-xyz/employed", json={"employed": True}, timeout=30)
    assert r.status_code == 404


def test_patch_bad_body_422(sa, roster):
    r = sa.patch(f"{BASE_URL}/api/fin/residents/{roster['residents'][0]['id']}/employed", json={"employed": "maybe"}, timeout=30)
    assert r.status_code == 422


def test_patch_unauth(sa):
    r = requests.patch(f"{BASE_URL}/api/fin/residents/test-video-qa-0001/employed", json={"employed": True}, timeout=30)
    assert r.status_code in (401, 403)


def test_patch_resident_role_403():
    t = _signin("8435550188", "135790")
    if not t:
        pytest.skip("resident leader sign-in failed")
    r = requests.patch(f"{BASE_URL}/api/fin/residents/test-video-qa-0001/employed", json={"employed": True},
                       headers={"Authorization": f"Bearer {t}"}, timeout=30)
    assert r.status_code in (401, 403), r.text
