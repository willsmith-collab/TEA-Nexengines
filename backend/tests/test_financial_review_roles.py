# Financial Review toggle: role gate (plain staff may toggle; partner_user may not) using minted JWTs
import os
import time

import jwt
import pytest
import requests
from pymongo import MongoClient

B = os.environ["REACT_APP_BACKEND_URL"].rstrip("/") + "/api"
RID = "066620f1-3c8d-435b-8efa-9fed19867fa9"


def _env(k):
    for line in open("/app/backend/.env"):
        if line.startswith(k + "="):
            return line.split("=", 1)[1].strip().strip('"')


db = MongoClient(_env("MONGO_URL"))[_env("DB_NAME")]


def mint(q):
    u = db.users.find_one(q, {"_id": 0, "id": 1, "email": 1, "role": 1})
    if not u:
        pytest.skip(f"no user for {q}")
    t = jwt.encode({"sub": u["id"], "email": u["email"], "type": "access", "iat": int(time.time()), "exp": int(time.time()) + 600},
                   _env("JWT_SECRET"), algorithm="HS256")
    return {"Authorization": f"Bearer {t}"}, u


def state(rid=RID):
    return bool((db.re_residents.find_one({"id": rid}, {"financial_review": 1}) or {}).get("financial_review"))


def test_staff_can_toggle():
    """Runs on the TEST resident so real history is untouched."""
    h, u = mint({"role": "staff"})
    t = "2cf21d2a-cc4a-4ff2-938f-9eeb471d7637"
    try:
        r = requests.put(f"{B}/lp/residents/{t}/financial-review", json={"on": True}, headers=h)
        print("staff", u["email"], r.status_code, r.text[:200])
        assert r.status_code == 200
        assert state(t) is True
    finally:
        db.re_residents.update_one({"id": t}, {"$unset": {"financial_review": "", "financial_review_at": "", "financial_review_by": ""},
                                               "$pull": {"history": {"type": "financial_review"}}})


PARTNER = "355712ac-7a92-4444-89e8-312d0ebeae1d"  # active partner desk user


def test_partner_cannot_toggle_unassigned():
    h, u = mint({"id": f"par-{PARTNER}"})
    r = requests.put(f"{B}/lp/residents/{RID}/financial-review", json={"on": True}, headers=h)
    print("partner", u["email"], r.status_code, r.text[:200])
    assert r.status_code in (403, 404)
    assert state() is False


def test_partner_assigned_cannot_toggle():
    """If a partner is assigned to this resident, the toggle should still be staff-only."""
    test_rid = "2cf21d2a-cc4a-4ff2-938f-9eeb471d7637"
    h, _ = mint({"id": f"par-{PARTNER}"})
    aid = "TEST_finreview_asg"
    db.par_assignments.insert_one({"id": aid, "partner_id": PARTNER, "resident_id": test_rid, "status": "active"})
    try:
        g = requests.get(f"{B}/lp/residents/{test_rid}/financial-review", headers=h)
        p = requests.put(f"{B}/lp/residents/{test_rid}/financial-review", json={"on": True}, headers=h)
        x = requests.get(f"{B}/lp/residents/{test_rid}/financial/expenses", headers=h)
        print("assigned partner GET", g.status_code, g.text[:120], "PUT", p.status_code, p.text[:120], "expenses", x.status_code)
        assert p.status_code in (403, 404), "assigned partner was able to toggle Financial Review"
    finally:
        db.par_assignments.delete_one({"id": aid})
        db.re_residents.update_one({"id": test_rid}, {"$unset": {"financial_review": "", "financial_review_at": "", "financial_review_by": ""},
                                                      "$pull": {"history": {"type": "financial_review"}}})
