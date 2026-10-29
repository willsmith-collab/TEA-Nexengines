# TEA Organization Ledger (GET /api/fin/org-ledger) — SA only, read-only
import os
import pytest
import requests
from pymongo import MongoClient
from dotenv import load_dotenv

load_dotenv("/app/frontend/.env")
load_dotenv("/app/backend/.env")
BASE_URL = os.environ.get("REACT_APP_BACKEND_URL").rstrip("/")
URL = f"{BASE_URL}/api/fin/org-ledger"


def _sign_in(ident, pin):
    s = requests.Session()
    r = s.post(f"{BASE_URL}/api/auth/sign-in", json={"identifier": ident, "pin": pin})
    if r.status_code != 200:
        pytest.skip(f"sign-in failed {ident}: {r.status_code} {r.text[:200]}")
    tok = r.json().get("token") or r.json().get("access_token")
    if tok:
        s.headers["Authorization"] = f"Bearer {tok}"
    return s


@pytest.fixture(scope="module")
def sa():
    return _sign_in("qa.sa@theexchangealliance.org", "246810")


@pytest.fixture(scope="module")
def latest(sa):
    r = sa.get(URL)
    assert r.status_code == 200, r.text
    return r.json()


def test_unauth_rejected():
    assert requests.get(URL).status_code in (401, 403)


def _jwt_for(email):
    # QA partner account no longer exists; mint a token for an existing non-SA user (read-only check)
    import jwt
    from datetime import datetime, timedelta, timezone
    db = MongoClient(os.environ["MONGO_URL"])[os.environ["DB_NAME"]]
    u = db.users.find_one({"email": email}, {"_id": 0, "id": 1})
    if not u:
        pytest.skip(f"{email} missing")
    now = datetime.now(timezone.utc)
    return jwt.encode({"sub": u["id"], "email": email, "type": "access", "iat": int(now.timestamp()), "exp": now + timedelta(hours=1)},
                      os.environ["JWT_SECRET"], algorithm="HS256")


@pytest.mark.parametrize("email", ["tim.b@hoh2life.com", "4b3f276e-d9d7-4a11-bed4-6cd243102a70@partner.desk"])
def test_non_sa_forbidden(email):
    r = requests.get(URL, headers={"Authorization": f"Bearer {_jwt_for(email)}"})
    assert r.status_code in (401, 403), (r.status_code, r.text[:200])  # inactive partner -> 401, staff -> 403


def test_shape_and_default_month(latest):
    d = latest
    for k in ("month", "months", "totals", "weeks"):
        assert k in d
    assert d["months"] == sorted(d["months"])
    assert d["month"] == d["months"][-1]
    assert set(d["totals"]) >= {"invoiced", "received", "distributed", "held"}


def _check_math(d):
    t = d["totals"]
    for k in ("invoiced", "received", "distributed"):
        assert abs(t[k] - sum(w[k] for w in d["weeks"])) < 0.02, k
    assert abs(t["held"] - (t["received"] - t["distributed"])) < 0.02
    for w in d["weeks"]:
        assert abs(w["net"] - (w["received"] - w["distributed"])) < 0.02
        for r in w["residents"]:
            assert r["status"] in ("received", "waiting")
            assert abs(r["distributed"] - (r["gross"] - r["rent"] - r["case_management"])) < 0.02
            for k in ("name", "invoice_number", "vendor", "billed", "has_paycheck"):
                assert k in r
    weeks = [w["week"] for w in d["weeks"]]
    assert weeks == sorted(weeks, reverse=True)


def test_math_latest(latest):
    _check_math(latest)


def test_math_2026_07(sa):
    r = sa.get(URL, params={"month": "2026-07"})
    assert r.status_code == 200
    d = r.json()
    assert d["month"] == "2026-07"
    _check_math(d)
    print("2026-07", d["totals"], len(d["weeks"]))


def test_math_all_months(sa, latest):
    for m in latest["months"]:
        d = sa.get(URL, params={"month": m}).json()
        _check_math(d)


def test_invoiced_matches_db(sa):
    db = MongoClient(os.environ["MONGO_URL"])[os.environ["DB_NAME"]]
    q = {"flow": "receivable", "status": {"$in": ["submitted", "approved", "paid"]}, "voided": {"$ne": True}, "archived": {"$ne": True}}
    tot = sum((i.get("total_amount") or 0) for i in db.fin_invoices.find(q) if str(i.get("invoice_date") or "")[:7] == "2026-07")
    d = sa.get(URL, params={"month": "2026-07"}).json()
    assert abs(d["totals"]["invoiced"] - round(tot, 2)) < 0.02, (d["totals"]["invoiced"], tot)


def test_unknown_month_empty(sa):
    d = sa.get(URL, params={"month": "1999-01"}).json()
    assert d["weeks"] == [] and d["totals"]["invoiced"] == 0
