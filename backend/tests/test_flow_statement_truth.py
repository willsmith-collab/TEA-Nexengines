# Finance Report / Recap use the locked May 2026 statement PDF as source of truth; dues-check (rent & CM vs PDF)
import os
import pytest
import requests
from pymongo import MongoClient

BASE_URL = os.environ.get("REACT_APP_BACKEND_URL").rstrip("/")
M = "2026-05"
SID = "a1f2d339-37ea-45b6-b1fa-7223a96fa531"


def _env(k):
    for line in open("/app/backend/.env"):
        if line.startswith(k + "="):
            return line.split("=", 1)[1].strip().strip('"')


@pytest.fixture(scope="module")
def s():
    r = requests.post(f"{BASE_URL}/api/auth/sign-in", json={"identifier": "qa.sa@theexchangealliance.org", "pin": "246810"})
    if r.status_code != 200:
        pytest.skip(f"login failed {r.status_code}")
    tok = r.json().get("token") or r.json().get("access_token")
    ss = requests.Session()
    ss.headers["Authorization"] = f"Bearer {tok}"
    return ss


@pytest.fixture(scope="module")
def db():
    return MongoClient(_env("MONGO_URL"))[_env("DB_NAME")]


# Flow summary + internal breakdown
def test_flow_may(s):
    r = s.get(f"{BASE_URL}/api/fin/flow", params={"month": M})
    assert r.status_code == 200, r.text
    d = r.json()
    sm = d["summary"]
    assert round(sm["in"], 2) == 5168.45
    assert round(sm["out"], 2) == 16027.61
    assert round(sm["internal"], 2) == 6374.32
    assert d["statement"]["month"] == M and d["statement"]["id"]
    print("statement", d["statement"])
    internal = d["internal"]
    print("internal", internal)
    amts = {}
    for x in internal:
        amts[x.get("key")] = round(x.get("amount") or x.get("total") or 0, 2)
    exp = {"rent": 1925, "cm": 1286, "saved": 275.63, "loc_out": 2127.93, "loc_in": 304.13, "deposit": 285.63, "withdrawal": 170}
    for k, v in exp.items():
        assert amts.get(k) == v, f"{k}: {amts.get(k)} != {v}"


# Recap: month, all-time, week, non-locked months
def test_recap_may(s):
    r = s.get(f"{BASE_URL}/api/fin/recap", params={"month": M})
    assert r.status_code == 200, r.text
    t = r.json()["totals"]
    assert (t["inflow"], t["outflow"], t["internal"]) == (5168.45, 16027.61, 6374.32), t


@pytest.mark.parametrize("p", [{}, {"week": "2026-05-15"}, {"month": "2026-06"}, {"month": "2026-09"}, {"month": "2026-04"}])
def test_recap_other_scopes(s, p):
    r = s.get(f"{BASE_URL}/api/fin/recap", params=p)
    assert r.status_code == 200, r.text
    assert "totals" in r.json()


@pytest.mark.parametrize("m", ["2026-06", "2026-09", "2026-04"])
def test_flow_other_months(s, m):
    r = s.get(f"{BASE_URL}/api/fin/flow", params={"month": m})
    assert r.status_code == 200, r.text
    assert "summary" in r.json()


# Dues regression
def test_dues_may(s):
    r = s.get(f"{BASE_URL}/api/fin/flow/dues", params={"month": M})
    assert r.status_code == 200, r.text
    d = r.json()
    assert round(d["month_totals"]["rent_collected"], 2) == 1925
    assert round(d["month_totals"]["cm_collected"], 2) == 1286
    assert round(d["to_date"]["owed_to_landlord"], 2) == 0


# Dues check
def test_dues_check_may(s):
    r = s.get(f"{BASE_URL}/api/fin/flow/dues-check", params={"month": M})
    assert r.status_code == 200, r.text
    d = r.json()
    assert d["statement"]["id"] == SID
    assert d["totals"] == {"pdf_rent": 1925, "pdf_cm": 1286, "app_rent": 2275, "app_cm": 1536}, d["totals"]
    assert d["counts"]["app_only"] == 4 and d["counts"]["match"] == 12, d["counts"]
    ao = [x for x in d["items"] if x["state"] == "app_only"]
    print([(x["resident"], x["date"], x["type"], x["app"]) for x in ao])
    assert all(x["type"] == "override" for x in ao)
    assert {x["date"] for x in ao} <= {"2026-05-22", "2026-05-29"}


def test_dues_check_no_statement(s):
    r = s.get(f"{BASE_URL}/api/fin/flow/dues-check", params={"month": "2026-09"})
    assert r.status_code == 200
    assert r.json()["statement"] is None


def _get(s):
    return s.get(f"{BASE_URL}/api/fin/flow/dues-check", params={"month": M}).json()


def test_keep_reopen(s):
    d = _get(s)
    it = next(x for x in d["items"] if x["state"] == "app_only")
    r = s.post(f"{BASE_URL}/api/fin/flow/dues-check/act", json={"month": M, "key": it["key"], "action": "keep", "note": "TEST_keep"})
    assert r.status_code == 200, r.text
    d2 = _get(s)
    x = next(i for i in d2["items"] if i["key"] == it["key"])
    assert x.get("resolved", {}).get("action") == "kept"
    assert d2["counts"]["resolved"] == d["counts"]["resolved"] + 1
    assert d2["counts"]["app_only"] == d["counts"]["app_only"] - 1
    r = s.post(f"{BASE_URL}/api/fin/flow/dues-check/act", json={"month": M, "key": it["key"], "action": "reopen"})
    assert r.status_code == 200
    d3 = _get(s)
    x = next(i for i in d3["items"] if i["key"] == it["key"])
    assert not x.get("resolved")
    assert d3["counts"] == d["counts"]


def test_archive_override_and_restore(s, db):
    d = _get(s)
    it = next(x for x in d["items"] if x["state"] == "app_only" and x["type"] == "override")
    oid = it["app"]["id"]
    before = db.resident_weekly_column_overrides.find_one({"id": oid}, {"_id": 0})
    assert before and before.get("deleted_at") is None
    try:
        r = s.post(f"{BASE_URL}/api/fin/flow/dues-check/act", json={"month": M, "key": it["key"], "action": "archive", "note": "TEST_archive"})
        assert r.status_code == 200, r.text
        d2 = _get(s)
        assert round(d2["totals"]["app_rent"], 2) == round(d["totals"]["app_rent"] - it["app"]["rent"], 2)
        assert round(d2["totals"]["app_cm"], 2) == round(d["totals"]["app_cm"] - it["app"]["cm"], 2)
        assert all(x["key"] != it["key"] for x in d2["items"])
    finally:
        db.resident_weekly_column_overrides.update_one({"id": oid}, {"$set": {"deleted_at": None}, "$unset": {"deleted_by": "", "delete_reason": ""}})
        db.fin_statements.update_one({"id": SID}, {"$pull": {"log": {"note": "TEST_archive"}}}) if "fin_statements" in db.list_collection_names() else None
    d3 = _get(s)
    assert d3["totals"] == d["totals"] and d3["counts"] == d["counts"]


def test_archive_invoice_422(s):
    d = _get(s)
    inv = next((x for x in d["items"] if (x.get("app") or {}).get("kind") == "invoice"), None)
    if not inv:
        pytest.skip("no invoice-kind item in May")
    r = s.post(f"{BASE_URL}/api/fin/flow/dues-check/act", json={"month": M, "key": inv["key"], "action": "archive"})
    assert r.status_code == 422, r.text


def test_act_unknown_key_404(s):
    r = s.post(f"{BASE_URL}/api/fin/flow/dues-check/act", json={"month": M, "key": "dues:nope", "action": "keep"})
    assert r.status_code == 404
