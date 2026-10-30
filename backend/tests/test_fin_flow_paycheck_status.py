# Finance Report Paychecks: resident_status map (Active/Archived/No file), read-only, SA-only
import os
import pytest
import requests
from pymongo import MongoClient

BASE_URL = os.environ.get("REACT_APP_BACKEND_URL").rstrip("/")


def _login(ident, pin):
    s = requests.Session()
    r = s.post(f"{BASE_URL}/api/auth/sign-in", json={"identifier": ident, "pin": pin})
    if r.status_code != 200:
        return None
    tok = r.json().get("token") or r.json().get("access_token")
    if tok:
        s.headers["Authorization"] = f"Bearer {tok}"
    return s


@pytest.fixture(scope="module")
def sa():
    s = _login("qa.sa@theexchangealliance.org", "246810")
    if not s:
        pytest.skip("SA sign-in failed")
    return s


@pytest.fixture(scope="module")
def db():
    env = dict(l.strip().split("=", 1) for l in open("/app/backend/.env") if "=" in l and not l.startswith("#"))
    return MongoClient(env["MONGO_URL"].strip('"'))[env["DB_NAME"].strip('"')]


_c = {}


def pay(sa, month):
    if month not in _c:
        r = sa.get(f"{BASE_URL}/api/fin/flow/category/paychecks", params={"month": month}, timeout=90)
        assert r.status_code == 200, r.text[:300]
        _c[month] = r.json()
    return _c[month]


@pytest.mark.parametrize("month", ["2026-09", "2026-10"])
def test_status_map_covers_all_ids(sa, month):
    d = pay(sa, month)
    m = d["resident_status"]
    ids = {x["resident_id"] for x in d["transactions"] if x.get("resident_id")}
    assert set(m) == ids
    assert set(m.values()) <= {"active", "archived", "none"}
    print(month, len(ids), sum(v == "active" for v in m.values()), sum(v == "archived" for v in m.values()),
          sum(v == "none" for v in m.values()), "rows w/o rid:", sum(1 for x in d["transactions"] if not x.get("resident_id")))


@pytest.mark.parametrize("month", ["2026-09", "2026-10"])
def test_status_matches_db(sa, db, month):
    m = pay(sa, month)["resident_status"]
    docs = {x["id"]: x.get("status") for x in db["re_residents"].find({"id": {"$in": list(m)}}, {"_id": 0, "id": 1, "status": 1})}
    for i, v in m.items():
        exp = "none" if i not in docs else "active" if docs[i] == "active" else "archived"
        assert v == exp, (i, v, docs.get(i))


def test_sept_expected_counts(sa):
    d = pay(sa, "2026-09")
    m = d["resident_status"]
    assert len(m) == 34
    assert sum(v == "active" for v in m.values()) == 14
    assert sum(v == "archived" for v in m.values()) == 20
    assert sum(1 for x in d["transactions"] if not x.get("resident_id")) >= 1


def test_other_categories_no_status(sa):
    for k in ("rent", "savings"):
        r = sa.get(f"{BASE_URL}/api/fin/flow/category/{k}", params={"month": "2026-09"}, timeout=90)
        assert r.status_code == 200
        assert "resident_status" not in r.json()


def test_unknown_category_404(sa):
    assert sa.get(f"{BASE_URL}/api/fin/flow/category/nope", params={"month": "2026-09"}).status_code == 404


def test_overview_kpis_stable(sa):
    a = sa.get(f"{BASE_URL}/api/fin/flow", params={"month": "2026-09"}, timeout=90)
    assert a.status_code == 200
    j = a.json()
    pc = next(c for c in j["categories"] if c["key"] == "paychecks")
    rows = pay(sa, "2026-09")["transactions"]
    assert pc["count"] >= 0 and "summary" in j
    b = sa.get(f"{BASE_URL}/api/fin/flow", params={"month": "2026-09"}, timeout=90).json()
    assert b["summary"] == j["summary"] and b["categories"] == j["categories"]
    print("paychecks overview in/out/count", pc["in"], pc["out"], pc["count"], "rows", len(rows))


def test_unauth_and_non_sa_forbidden():
    r = requests.get(f"{BASE_URL}/api/fin/flow/category/paychecks", params={"month": "2026-09"})
    assert r.status_code in (401, 403)
    p = _login("qa.partner@theexchangealliance.org", "123456")
    if not p:
        pytest.skip("partner sign-in failed")
    r = p.get(f"{BASE_URL}/api/fin/flow/category/paychecks", params={"month": "2026-09"})
    assert r.status_code == 403, r.status_code
