# Replace signed resident document: SA/case manager can permanently delete a wrong signed copy, fix resident details, and re-send.
# ONLY uses TEST_Leader QA resident. Restores resident details at teardown.
import os
import pytest
import requests
from pymongo import MongoClient

BASE_URL = os.environ.get("REACT_APP_BACKEND_URL").rstrip("/")
RID = "7e57ead0-0000-4000-8000-00000000a001"
SA = ("qa.sa@theexchangealliance.org", "246810")
STAFF = ("test.staffdocs@theexchangealliance.org", "975310")


def _mongo():
    env = dict(line.strip().split("=", 1) for line in open("/app/backend/.env") if "=" in line and not line.startswith("#"))
    return MongoClient(env["MONGO_URL"].strip('"'))[env["DB_NAME"].strip('"')]


def _login(ident, pin):
    r = requests.post(f"{BASE_URL}/api/auth/sign-in", json={"identifier": ident, "pin": pin}, timeout=30)
    if r.status_code != 200:
        pytest.skip(f"login failed {ident}: {r.status_code} {r.text[:200]}")
    return {"Authorization": f"Bearer {r.json()['token']}"}


@pytest.fixture(scope="module")
def sa():
    return _login(*SA)


@pytest.fixture(scope="module")
def staff():
    return _login(*STAFF)


@pytest.fixture(scope="module")
def db():
    d = _mongo()
    orig = d.re_residents.find_one({"id": RID}, {"_id": 0, "first_name": 1, "last_name": 1, "preferred_name": 1, "email": 1, "dob": 1})
    yield d
    d.re_residents.update_one({"id": RID}, {"$set": {"first_name": "TEST_Leader", "last_name": "QA", "preferred_name": "", "email": "", "dob": ""}})
    print("orig resident:", orig)


@pytest.fixture(scope="module")
def signed_qid(sa, db):
    tok = requests.post(f"{BASE_URL}/api/re/residents/{RID}/portal-token", headers=sa, timeout=30)
    assert tok.status_code in (200, 201), tok.text
    token = tok.json()["token"]
    docs = requests.get(f"{BASE_URL}/api/docs/resident", params={"token": token}, timeout=30).json()["documents"]
    pend = sorted([x for x in docs if x["status"] == "pending"], key=lambda x: "Official Letter" not in x["title"])
    assert pend, "no pending doc to sign"
    for q in pend:  # sign the first doc, filling any editable blanks with TEST_ values
        form = requests.get(f"{BASE_URL}/api/docs/resident/{q['id']}/form", params={"token": token}, timeout=30).json()
        fills = {f["id"]: "TEST_fill" for f in form.get("fields", []) if f.get("editable")}
        r = requests.post(f"{BASE_URL}/api/docs/resident/{q['id']}/sign", params={"token": token},
                          json={"typed_name": "TEST_Leader QA", "agree": True, "fills": fills}, timeout=60)
        if r.status_code == 200:
            print("signed", q["title"])
            return q["id"]
    pytest.fail("could not sign any pending doc: " + r.text[:200])


class TestReplaceSigned:
    def test_can_replace_flags(self, sa, staff, signed_qid):
        a = requests.get(f"{BASE_URL}/api/re/documents/signed", params={"resident_id": RID}, headers=sa, timeout=30)
        b = requests.get(f"{BASE_URL}/api/re/documents/signed", params={"resident_id": RID}, headers=staff, timeout=30)
        assert a.status_code == 200 and b.status_code == 200
        assert a.json()["can_replace"] is True
        assert b.json()["can_replace"] is False
        assert signed_qid in [x["id"] for x in a.json()["signed"]]

    def test_replace_info(self, sa, staff, signed_qid):
        r = requests.get(f"{BASE_URL}/api/re/documents/signed/{signed_qid}/replace", headers=sa, timeout=30)
        assert r.status_code == 200
        d = r.json()
        assert d["details"]["first_name"] == "TEST_Leader" and d["details"]["last_name"] == "QA"
        assert set(d["details"]) == {"first_name", "last_name", "preferred_name", "email", "dob"}
        assert requests.get(f"{BASE_URL}/api/re/documents/signed/{signed_qid}/replace", headers=staff, timeout=30).status_code == 403

    def test_staff_forbidden(self, staff, signed_qid):
        r = requests.post(f"{BASE_URL}/api/re/documents/signed/{signed_qid}/replace", headers=staff, json={"reason": "typo fix", "details": {}}, timeout=30)
        assert r.status_code == 403

    @pytest.mark.parametrize("body", [{"reason": "ab", "details": {}}, {"reason": "  x ", "details": {}},
                                      {"reason": "typo fix", "details": {"first_name": "  "}},
                                      {"reason": "typo fix", "details": {"last_name": ""}},
                                      {"reason": "typo fix", "details": {"email": "bad-email"}}])
    def test_validation_422(self, sa, signed_qid, body):
        r = requests.post(f"{BASE_URL}/api/re/documents/signed/{signed_qid}/replace", headers=sa, json=body, timeout=30)
        assert r.status_code == 422, r.text
        # still signed after rejected request
        assert requests.get(f"{BASE_URL}/api/re/documents/signed/{signed_qid}/file", headers=sa, timeout=60).status_code == 200

    def test_unknown_qid_404(self, sa):
        r = requests.post(f"{BASE_URL}/api/re/documents/signed/nope-123/replace", headers=sa, json={"reason": "typo fix", "details": {}}, timeout=30)
        assert r.status_code == 404

    def test_replace_success(self, sa, db, signed_qid):
        lib_id = db.doc_requests.find_one({"id": signed_qid})["library_id"]
        r = requests.post(f"{BASE_URL}/api/re/documents/signed/{signed_qid}/replace", headers=sa,
                          json={"reason": "TEST last name misspelled", "details": {"last_name": "QAfix", "preferred_name": "TEST Pref", "email": "test.leader.fix@example.com", "dob": "1990-01-02", "bogus": "x"}}, timeout=60)
        assert r.status_code == 200, r.text
        new_id = r.json()["new_request_id"]
        assert isinstance(new_id, str)
        assert requests.get(f"{BASE_URL}/api/re/documents/signed/{signed_qid}/file", headers=sa, timeout=30).status_code == 404
        assert db.doc_requests.find_one({"id": signed_qid}) is None
        new = db.doc_requests.find_one({"id": new_id}, {"_id": 0})
        assert new and new["status"] == "pending" and new["library_id"] == lib_id and new["replaces"] == signed_qid
        assert new["person_name"] == "TEST_Leader QAfix" and new["person_email"] == "test.leader.fix@example.com"
        res = db.re_residents.find_one({"id": RID}, {"_id": 0})
        assert res["last_name"] == "QAfix" and res["preferred_name"] == "TEST Pref" and res["dob"] == "1990-01-02" and "bogus" not in res
        audit = db.doc_replacements.find_one({"deleted_request_id": signed_qid}, {"_id": 0})
        assert audit and audit["new_request_id"] == new_id and audit["reason"] == "TEST last name misspelled"
        assert audit["details_fixed"] == ["dob", "email", "last_name", "preferred_name"]
        lst = requests.get(f"{BASE_URL}/api/re/documents/signed", params={"resident_id": RID}, headers=sa, timeout=30).json()
        assert signed_qid not in [x["id"] for x in lst["signed"]]
        # second replace of same qid -> 404
        assert requests.post(f"{BASE_URL}/api/re/documents/signed/{signed_qid}/replace", headers=sa, json={"reason": "again", "details": {}}, timeout=30).status_code == 404
