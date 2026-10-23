# Finance Report cards from a LOCKED monthly statement (fin/flow + fin/statements lock/unlock)
import os
import uuid

import pytest
import requests
from pymongo import MongoClient

BASE_URL = os.environ.get("REACT_APP_BACKEND_URL").rstrip("/")
FLOW = f"{BASE_URL}/api/fin/flow"
STMT = f"{BASE_URL}/api/fin/statements"
SID = "6da42c4a-6141-4535-8612-57574ae29cd7"
_db = MongoClient(os.environ.get("MONGO_URL", "mongodb://localhost:27017"))[os.environ.get("DB_NAME", "test_database")]

PDF = {"paychecks": (5168.45, 0), "fees": (1286.00, 0), "rent": (1925.00, 1925.00), "payouts": (0, 2584.08), "savings": (275.63, 0),
       "loans": (254.13, 1627.93), "accounts": (285.63, 170.00), "spending": (0, 2278.53), "penalties": (0, 0), "archive": (0, 0)}


@pytest.fixture(scope="module")
def sa():
    s = requests.Session()
    r = s.post(f"{BASE_URL}/api/auth/sign-in", json={"identifier": "qa.sa@theexchangealliance.org", "pin": "246810"})
    if r.status_code != 200:
        pytest.skip(f"login failed {r.status_code}")
    tok = r.json().get("token") or r.json().get("access_token")
    if tok:
        s.headers["Authorization"] = f"Bearer {tok}"
    return s


@pytest.fixture(scope="module", autouse=True)
def keep_locked():
    orig = _db.fin_statements.find_one({"id": SID}, {"_id": 0, "locked": 1, "locked_at": 1, "locked_by": 1})
    yield
    # safety net: always leave May LOCKED as it was
    _db.fin_statements.update_one({"id": SID}, {"$set": {"locked": True, "locked_at": orig.get("locked_at"), "locked_by": orig.get("locked_by")}})


def cats(sa, **q):
    r = sa.get(FLOW, params=q)
    assert r.status_code == 200, r.text
    return {c["key"]: c for c in r.json()["categories"]}, r.json()


# --- May locked: cards equal the PDF ---
def test_may_cards_equal_pdf(sa):
    c, _ = cats(sa, month="2026-05")
    bad = {k: (c[k]["in"], c[k]["out"], v) for k, v in PDF.items() if abs(c[k]["in"] - v[0]) > 0.005 or abs(c[k]["out"] - v[1]) > 0.005}
    assert not bad, bad
    assert c["paychecks"]["count"] == 12
    assert c["spending"]["label"] == "Program & staff spending" and c["rent"]["label"] == "Rent" and c["payouts"]["label"] == "Resident payouts"


def test_may_category_rows_from_statement(sa):
    for key in ("paychecks", "rent", "payouts", "spending", "loans", "accounts", "savings", "fees"):
        r = sa.get(f"{FLOW}/category/{key}", params={"month": "2026-05"})
        assert r.status_code == 200, r.text
        tx = r.json()["transactions"]
        assert tx, key
        assert all(t.get("from_statement") is True and t["id"].startswith("stmt:") for t in tx), key
        tot_in = round(sum(t["amount"] for t in tx if t["direction"] == "credit"), 2)
        tot_out = round(sum(t["amount"] for t in tx if t["direction"] == "debit"), 2)
        assert (tot_in, tot_out) == PDF[key], (key, tot_in, tot_out)
        assert all(not (t.get("description") or "").lower().count("/hr") or "$15" not in t["description"] for t in tx)


def test_may_weeks_sum_to_month(sa):
    weeks = ["2026-05-01", "2026-05-08", "2026-05-15", "2026-05-22", "2026-05-29"]
    tot = {k: [0.0, 0.0] for k in PDF}
    for w in weeks:
        c, j = cats(sa, week=w)
        assert j["kind"] == "week"
        for k in PDF:
            # only count rows dated inside May (week 05-01 includes Apr 25-30; 05-29 includes Jun 1-5... ends Fri 05-29)
            r = sa.get(f"{FLOW}/category/{k}", params={"week": w}).json()["transactions"]
            for t in r:
                if t.get("from_statement") and t["id"].startswith("stmt:"):
                    tot[k][0 if t["direction"] == "credit" else 1] += t["amount"]
                    assert j["date_from"] <= t["effective_date"] <= j["date_to"]
    # May 30-31 fall into week ending 2026-06-05
    c, j = cats(sa, week="2026-06-05")
    for k in PDF:
        for t in sa.get(f"{FLOW}/category/{k}", params={"week": "2026-06-05"}).json()["transactions"]:
            if t["id"].startswith("stmt:"):
                tot[k][0 if t["direction"] == "credit" else 1] += t["amount"]
    bad = {k: tot[k] for k in PDF if abs(tot[k][0] - PDF[k][0]) > 0.01 or abs(tot[k][1] - PDF[k][1]) > 0.01}
    assert not bad, bad


def test_week_29_has_statement_rows(sa):
    c, j = cats(sa, week="2026-05-29")
    assert j["date_from"] == "2026-05-23" and j["date_to"] == "2026-05-29"
    assert sum(c[k]["count"] for k in c) > 0


def test_june_unlocked_uses_ledger(sa):
    c, _ = cats(sa, month="2026-06")
    for k in ("paychecks", "rent", "spending"):
        tx = sa.get(f"{FLOW}/category/{k}", params={"month": "2026-06"}).json()["transactions"]
        assert not any(t["id"].startswith("stmt:") for t in tx), k
    pc = sa.get(f"{FLOW}/category/paychecks", params={"month": "2026-06"}).json()["transactions"]
    assert all(not t.get("from_statement") for t in pc)
    rent = sa.get(f"{FLOW}/category/rent", params={"month": "2026-06"}).json()["transactions"]
    assert all(t["id"].startswith("ll:") for t in rent if t["direction"] == "debit")
    sp = sa.get(f"{FLOW}/category/spending", params={"month": "2026-06"}).json()["transactions"]
    assert all(t["id"].startswith("sp:") for t in sp)
    print("June rent out", c["rent"]["out"], "spending out", c["spending"]["out"], "paychecks", c["paychecks"]["in"])


# --- unlock -> ledger, lock -> PDF ---
def test_unlock_then_lock(sa):
    try:
        assert sa.post(f"{STMT}/{SID}/unlock", json={}).status_code == 200
        assert sa.get(f"{STMT}/{SID}").json().get("locked") is False
        c, _ = cats(sa, month="2026-05")
        print("unlocked paychecks", c["paychecks"]["in"])
        assert abs(c["paychecks"]["in"] - 5168.45) > 1
        tx = sa.get(f"{FLOW}/category/paychecks", params={"month": "2026-05"}).json()["transactions"]
        assert not any(t["id"].startswith("stmt:") for t in tx)
    finally:
        r = sa.post(f"{STMT}/{SID}/lock", json={})
        assert r.status_code == 200, r.text
    assert sa.get(f"{STMT}/{SID}").json().get("locked") is True
    c, _ = cats(sa, month="2026-05")
    assert abs(c["paychecks"]["in"] - 5168.45) < 0.005


def test_lock_with_open_lines_409(sa):
    sid = f"TEST-{uuid.uuid4()}"
    _db.fin_statements.insert_one({"id": sid, "filename": "TEST.pdf", "status": "ready", "resolutions": {}, "created_at": "2001-01-01T00:00:00+00:00",
                                   "header": {"period_start": "2001-01-01", "period_end": "2001-01-31", "month": "2001-01", "sections": {}},
                                   "lines": [{"n": 1, "page": 1, "section": 2, "date_moved": "2001-01-05", "date_earned": None, "category": "TEST supplies", "from_to": "",
                                              "resident": None, "description": "TEST", "reference": None, "status": "", "amount": 12.34, "kind": "spend"}]})
    try:
        r = sa.post(f"{STMT}/{sid}/lock", json={})
        assert r.status_code == 409, r.text
        assert "Needs action" in r.json()["detail"]
        assert not _db.fin_statements.find_one({"id": sid}).get("locked")
    finally:
        _db.fin_statements.delete_one({"id": sid})


def test_unauth_blocked():
    assert requests.get(FLOW, params={"month": "2026-05"}).status_code in (401, 403)
    assert requests.post(f"{STMT}/{SID}/unlock").status_code in (401, 403)


def test_final_still_locked(sa):
    assert sa.get(f"{STMT}/{SID}").json().get("locked") is True
