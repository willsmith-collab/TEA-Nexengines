# Partner document library on the TEA desk: /api/docs/me (partner kind) + /api/docs/partner-desk/residents(/file)
import hashlib
import time
import uuid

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
SENSITIVE = ("signed_path", "ip", "user_agent", "fills_enc", "person_email", "nonce")


def _h(t):
    return {"Authorization": f"Bearer {t}"}


@pytest.fixture(scope="module")
def sa():
    r = requests.post(f"{API}/auth/sign-in", json={"identifier": "qa.sa@theexchangealliance.org", "pin": "246810"})
    assert r.status_code == 200, r.text
    return r.json()["token"]


@pytest.fixture(scope="module")
def partner():
    p = db.par_partners.find_one({"email": P_EMAIL}, {"_id": 0})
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


@pytest.fixture(scope="module")
def scope_data(sa, partner):
    """Assign resident A (has signed docs) via API; referral for resident B via Mongo. Resident C out of scope."""
    signed_res = db.doc_requests.distinct("person_id", {"person_type": "resident", "status": "signed"})
    assert signed_res, "no resident with signed docs"
    a = signed_res[0]
    pend = [x for x in db.doc_requests.distinct("person_id", {"person_type": "resident", "status": "pending"}) if x not in signed_res]
    b, c = pend[0], pend[1]
    r = requests.post(f"{API}/par/assignments", headers=_h(sa), json={"partner_id": partner["id"], "resident_id": a})
    assert r.status_code in (200, 201), r.text
    aid = r.json()["id"]
    ref_id = f"TEST_ref_{uuid.uuid4().hex[:8]}"
    db.par_referrals.insert_one({"id": ref_id, "submitted_by": partner["id"], "resident_id": b, "first_name": "TEST_Ref", "status": "converted"})
    # A referral with resident_id 'pending' must NOT broaden scope
    ref2 = f"TEST_ref_{uuid.uuid4().hex[:8]}"
    db.par_referrals.insert_one({"id": ref2, "submitted_by": partner["id"], "resident_id": "pending", "first_name": "TEST_Ref2", "status": "new"})
    yield {"a": a, "b": b, "c": c}
    requests.patch(f"{API}/par/assignments/{aid}/end", headers=_h(sa))
    db.par_referrals.delete_many({"id": {"$in": [ref_id, ref2]}})


class TestPartnerMe:
    def test_me_partner_kind(self, partner):
        r = requests.get(f"{API}/docs/me", headers=_h(partner["token"]))
        assert r.status_code == 200, r.text
        docs = r.json()["documents"]
        assert docs, "partner should have partner-kind docs"
        assert all(d["person_type"] == "partner" and d["person_id"] == partner["id"] for d in docs)

    def test_sa_me_staff_kind(self, sa):
        r = requests.get(f"{API}/docs/me", headers=_h(sa))
        assert r.status_code == 200
        assert all(d["person_type"] == "staff" for d in r.json()["documents"])

    def test_partner_sign_end_to_end(self, partner):
        t = _h(partner["token"])
        prof = requests.get(f"{API}/docs/me-profile", headers=t)
        assert prof.status_code == 200, prof.text
        assert prof.json()["kind"] == "partner"
        vals = {**prof.json()["values"], "legal_name": "QA Partner", "phone": "+15555550123", "email": P_EMAIL, "organization": "TEST_QA Org", "title": "Caseworker"}
        s = requests.put(f"{API}/docs/me-profile", headers=t, json={"values": vals})
        assert s.status_code == 200, s.text
        docs = requests.get(f"{API}/docs/me", headers=t).json()
        assert docs["profile_complete"] is True
        q = next(d for d in docs["documents"] if d["status"] == "pending")
        f = requests.get(f"{API}/docs/me/{q['id']}/form", headers=t)
        assert f.status_code == 200, f.text
        fills = {x["id"]: "QA fill" for x in f.json()["fields"] if x["editable"]}
        pg = requests.get(f"{API}/docs/me/{q['id']}/page/0", headers=t)
        assert pg.status_code == 200 and pg.headers["content-type"].startswith("image/")
        fl = requests.get(f"{API}/docs/me/{q['id']}/file", headers=t)
        assert fl.status_code == 200 and fl.content[:4] == b"%PDF"
        sg = requests.post(f"{API}/docs/me/{q['id']}/sign", headers=t, json={"typed_name": "QA Partner", "agree": True, "fills": fills})
        assert sg.status_code == 200, sg.text
        row = db.doc_requests.find_one({"id": q["id"]})
        assert row["status"] == "signed" and row["person_type"] == "partner"
        fl2 = requests.get(f"{API}/docs/me/{q['id']}/file", headers=t)
        assert fl2.status_code == 200 and fl2.content[:4] == b"%PDF"
        again = requests.post(f"{API}/docs/me/{q['id']}/sign", headers=t, json={"typed_name": "QA Partner", "agree": True, "fills": fills})
        assert again.status_code == 409

    def test_partner_cannot_read_staff_doc(self, partner):
        staff_q = db.doc_requests.find_one({"person_type": "staff"}, {"_id": 0, "id": 1})
        r = requests.get(f"{API}/docs/me/{staff_q['id']}/form", headers=_h(partner["token"]))
        assert r.status_code == 404


class TestPartnerDeskResidents:
    def test_sa_forbidden(self, sa):
        assert requests.get(f"{API}/docs/partner-desk/residents", headers=_h(sa)).status_code == 403

    def test_scope_and_via(self, partner, scope_data):
        r = requests.get(f"{API}/docs/partner-desk/residents", headers=_h(partner["token"]))
        assert r.status_code == 200, r.text
        d = r.json()
        ids = {x["person_id"] for x in d["documents"]}
        assert ids == {scope_data["a"], scope_data["b"]}, ids
        for x in d["documents"]:
            assert x["via"] == ("assigned" if x["person_id"] == scope_data["a"] else "referred")
            assert x["status"] in ("pending", "signed")
            for k in SENSITIVE:
                assert k not in x, k
        assert d["signed"] == sum(1 for x in d["documents"] if x["status"] == "signed") and d["signed"] >= 1
        assert d["waiting"] == sum(1 for x in d["documents"] if x["status"] == "pending") and d["waiting"] >= 1

    def test_file_signed_pending_outofscope(self, partner, sa, scope_data):
        t = _h(partner["token"])
        rows = requests.get(f"{API}/docs/partner-desk/residents", headers=t).json()["documents"]
        s = next(x for x in rows if x["status"] == "signed")
        r = requests.get(f"{API}/docs/partner-desk/residents/{s['id']}/file", headers=t)
        assert r.status_code == 200 and r.content[:4] == b"%PDF"
        p = next(x for x in rows if x["status"] == "pending")
        assert requests.get(f"{API}/docs/partner-desk/residents/{p['id']}/file", headers=t).status_code == 409
        out = db.doc_requests.find_one({"person_type": "resident", "person_id": scope_data["c"]}, {"_id": 0, "id": 1})
        assert requests.get(f"{API}/docs/partner-desk/residents/{out['id']}/file", headers=t).status_code == 404
        assert requests.get(f"{API}/docs/partner-desk/residents/nope/file", headers=t).status_code == 404
        assert requests.get(f"{API}/docs/partner-desk/residents/{s['id']}/file", headers=_h(sa)).status_code == 403
