# Partner welcome tour (/api/partner-welcome) + partner->resident assignments; resident welcome regression
import hashlib
import os
import time

import jwt
import pytest
import requests
from dotenv import dotenv_values
from pymongo import MongoClient

BASE_URL = dotenv_values("/app/frontend/.env")["REACT_APP_BACKEND_URL"].rstrip("/")
BENV = dotenv_values("/app/backend/.env")
db = MongoClient(BENV["MONGO_URL"])[BENV["DB_NAME"]]
API = f"{BASE_URL}/api"
P_EMAIL = "qa.partner@theexchangealliance.org"
P_PIN = "123456"


def _h(t):
    return {"Authorization": f"Bearer {t}"}


@pytest.fixture(scope="module")
def sa():
    r = requests.post(f"{API}/auth/sign-in", json={"identifier": "qa.sa@theexchangealliance.org", "pin": "246810"})
    assert r.status_code == 200, r.text
    return r.json()["token"]


@pytest.fixture(scope="module")
def partner(sa):
    p = db.par_partners.find_one({"email": P_EMAIL}, {"_id": 0})
    if not p:
        r = requests.post(f"{API}/par/partners", headers=_h(sa), json={"first_name": "QA", "last_name": "Partner", "email": P_EMAIL,
                                                                      "type": "agency_caseworker", "organization": "TEST_QA Org"})
        assert r.status_code == 201, r.text
        p = r.json()
    if p["status"] != "active":
        r = requests.patch(f"{API}/par/partners/{p['id']}/activate", headers=_h(sa))
        assert r.status_code == 200, r.text
    db.par_partners.update_one({"id": p["id"]}, {"$unset": {"welcome_seen_at": ""}})
    r = requests.post(f"{API}/auth/sign-in", json={"identifier": P_EMAIL, "pin": P_PIN})
    if r.status_code != 200:
        db.auth_pin_codes.delete_many({"email": P_EMAIL})
        requests.post(f"{API}/auth/pin-code/request", json={"email": P_EMAIL})
        time.sleep(1)
        db.auth_pin_codes.update_one({"email": P_EMAIL}, {"$set": {"code_hash": hashlib.sha256(b"123456").hexdigest()}})
        r = requests.post(f"{API}/auth/pin-code/verify", json={"email": P_EMAIL, "code": "123456", "pin": P_PIN})
    assert r.status_code == 200, r.text
    assert r.json()["user"]["role"] == "partner_user"
    return {"id": p["id"], "token": r.json()["token"]}


class TestPartnerWelcomeSA:
    def test_get_sa(self, sa):
        r = requests.get(f"{API}/partner-welcome", headers=_h(sa))
        assert r.status_code == 200
        d = r.json()
        assert d["seen"] is True and len(d["steps"]) == 12
        jud = next(s for s in d["steps"] if s["scene"] == "judicial")
        assert "Non-Compliance Notice" in jud["text"]
        assert all("emerit" not in s["text"] for s in d["steps"])

    def test_audio0(self, sa):
        r = requests.get(f"{API}/partner-welcome/audio/0", headers=_h(sa), timeout=90)
        assert r.status_code == 200 and r.headers["content-type"].startswith("audio/mpeg") and len(r.content) > 1000

    def test_audio_oob(self, sa):
        assert requests.get(f"{API}/partner-welcome/audio/12", headers=_h(sa)).status_code == 404

    def test_seen_sa_403(self, sa):
        assert requests.post(f"{API}/partner-welcome/seen", headers=_h(sa)).status_code == 403

    def test_staff_403(self):
        u = db.users.find_one({"role": "staff", "status": {"$ne": "disabled"}}, {"_id": 0, "id": 1, "email": 1})
        if not u:
            pytest.skip("no staff")
        t = jwt.encode({"sub": u["id"], "email": u["email"], "type": "access", "iat": int(time.time()), "exp": int(time.time()) + 600},
                       BENV["JWT_SECRET"], algorithm="HS256")
        assert requests.get(f"{API}/partner-welcome", headers=_h(t)).status_code == 403
        assert requests.get(f"{API}/partner-welcome/audio/0", headers=_h(t)).status_code == 403

    def test_no_auth_401(self):
        assert requests.get(f"{API}/partner-welcome").status_code == 401


class TestPartnerWelcomePartner:
    def test_flow(self, partner):
        r = requests.get(f"{API}/partner-welcome", headers=_h(partner["token"]))
        assert r.status_code == 200 and r.json()["seen"] is False and r.json()["first_name"] == "QA"
        assert requests.get(f"{API}/partner-welcome/audio/1", headers=_h(partner["token"]), timeout=90).status_code == 200
        s = requests.post(f"{API}/partner-welcome/seen", headers=_h(partner["token"]))
        assert s.status_code == 200 and s.json()["ok"]
        assert db.par_partners.find_one({"id": partner["id"]})["welcome_seen_at"]
        r = requests.get(f"{API}/partner-welcome", headers=_h(partner["token"]))
        assert r.json()["seen"] is True
        # idempotent: seen_at unchanged
        s2 = requests.post(f"{API}/partner-welcome/seen", headers=_h(partner["token"]))
        assert s2.json()["seen_at"] == s.json()["seen_at"]
        db.par_partners.update_one({"id": partner["id"]}, {"$unset": {"welcome_seen_at": ""}})  # reset for UI test


class TestAssignments:
    def test_assign_and_end(self, sa, partner):
        rids = [x["id"] for x in db.re_residents.find({"status": "active"}, {"_id": 0, "id": 1}).limit(5)]
        busy = set(db.par_assignments.distinct("resident_id", {"partner_id": partner["id"], "status": "active"}))
        rid = next(x for x in rids if x not in busy)
        r = requests.post(f"{API}/par/assignments", headers=_h(sa), json={"partner_id": partner["id"], "resident_id": rid})
        assert r.status_code == 201, r.text
        aid = r.json()["id"]
        dup = requests.post(f"{API}/par/assignments", headers=_h(sa), json={"partner_id": partner["id"], "resident_id": rid})
        assert dup.status_code == 409
        none = requests.post(f"{API}/par/assignments", headers=_h(sa), json={"partner_id": partner["id"]})
        assert none.status_code == 422
        lst = requests.get(f"{API}/par/assignments", headers=_h(sa), params={"partner_id": partner["id"], "status": "active"}).json()["records"]
        assert any(x["id"] == aid and x["resident_name"] for x in lst)
        e = requests.patch(f"{API}/par/assignments/{aid}/end", headers=_h(sa))
        assert e.status_code == 200 and e.json()["status"] == "ended"


class TestResidentWelcomeRegression:
    def test_resident_audio(self, sa):
        res = db.re_residents.find_one({"status": "active"}, {"_id": 0, "id": 1})
        tok = "rp_TEST_" + os.urandom(16).hex()  # inserted directly so real magic links are not revoked
        db.re_portal_tokens.insert_one({"resident_id": res["id"], "token_hash": hashlib.sha256(tok.encode()).hexdigest(), "source": "pin_login",
                                        "created_by": {"id": "TEST"}, "created_at": "2026-01-01T00:00:00+00:00", "revoked_at": None, "last_used_at": None})
        try:
            a = requests.get(f"{API}/re/portal/resident/welcome/audio/0", params={"token": tok}, timeout=90)
            assert a.status_code == 200 and a.headers["content-type"].startswith("audio/mpeg")
        finally:
            db.re_portal_tokens.delete_one({"token_hash": hashlib.sha256(tok.encode()).hexdigest()})
