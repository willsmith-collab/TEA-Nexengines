# Life Pass resident ID upload (portal upload/replace/stream) + staff visibility gated by view_resident_phi
# PRE: python3 tests/lp_id_fixture.py make ; POST: python3 tests/lp_id_fixture.py rm
import io
import os

import pytest
import requests
from dotenv import load_dotenv
from pymongo import MongoClient

load_dotenv("/app/frontend/.env")
load_dotenv("/app/backend/.env")
BASE = os.environ["REACT_APP_BACKEND_URL"].rstrip("/") + "/api"
RID = "test-lpid-res-0001"
SID = "test-lpid-staff-0001"
db = MongoClient(os.environ["MONGO_URL"])[os.environ["DB_NAME"]]
PNG = (b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00\x01\x00\x00\x00\x01\x08\x06\x00\x00\x00\x1f\x15\xc4\x89"
       b"\x00\x00\x00\rIDATx\x9cc\xf8\xcf\xc0\xf0\x1f\x00\x05\x00\x01\xff\x89\x99=\x1d\x00\x00\x00\x00IEND\xaeB`\x82")


def sign_in(ident, pin):
    r = requests.post(f"{BASE}/auth/sign-in", json={"identifier": ident, "pin": pin})
    assert r.status_code == 200, r.text
    return {"Authorization": f"Bearer {r.json()['token']}"}


@pytest.fixture(scope="module")
def sa():
    return sign_in("qa.sa@theexchangealliance.org", "246810")


@pytest.fixture(scope="module")
def staff(sa):
    r = requests.put(f"{BASE}/access/person/staff/{SID}", headers=sa,
                     json={"card_access": {"cap_re_docs": "view", "cap_00": "view"}, "actions": []})
    assert r.status_code == 200, r.text
    return sign_in("test.lpidstaff@theexchangealliance.org", "975310")


@pytest.fixture(scope="module")
def tok(sa):
    r = requests.post(f"{BASE}/re/residents/{RID}/portal-token", headers=sa)
    assert r.status_code in (200, 201), r.text
    return r.json()["token"]


def up(tok, name="id.png", data=PNG, ctype="image/png"):
    return requests.post(f"{BASE}/lp/portal/resident/id-document", data={"token": tok}, files={"file": (name, io.BytesIO(data), ctype)})


class TestPortal:
    def test_empty_first(self, tok):
        db.re_documents.delete_many({"resident_id": RID, "source": "resident_portal_id"})
        r = requests.get(f"{BASE}/lp/portal/resident/id-document", params={"token": tok})
        assert r.status_code == 200 and r.json() == {"document": None}

    def test_bad_token(self):
        assert requests.get(f"{BASE}/lp/portal/resident/id-document", params={"token": "rp_bad"}).status_code == 401
        assert up("rp_bad").status_code == 401
        assert requests.get(f"{BASE}/lp/portal/resident/id-document/file", params={"token": "rp_bad"}).status_code == 401

    def test_file_404_when_none(self, tok):
        assert requests.get(f"{BASE}/lp/portal/resident/id-document/file", params={"token": tok}).status_code == 404

    def test_reject_type_and_size_and_empty(self, tok):
        r = up(tok, "a.txt", b"hello", "text/plain")
        assert r.status_code == 422 and "photo" in r.json()["detail"].lower()
        assert up(tok, "big.jpg", b"0" * (10 * 1024 * 1024 + 1), "image/jpeg").status_code == 413
        assert up(tok, "e.png", b"", "image/png").status_code == 422
        assert db.re_documents.count_documents({"resident_id": RID, "source": "resident_portal_id"}) == 0

    def test_upload_and_replace(self, tok):
        r = up(tok)
        assert r.status_code == 201, r.text
        d = r.json()["document"]
        assert d["document_type"] == "id_government" and d["is_phi"] is True and d["source"] == "resident_portal_id"
        assert d["label"] == "State ID / driver's licence" and "storage_path" not in d and "_id" not in d
        g = requests.get(f"{BASE}/lp/portal/resident/id-document", params={"token": tok}).json()["document"]
        assert g["id"] == d["id"] and "storage_path" not in g
        f = requests.get(f"{BASE}/lp/portal/resident/id-document/file", params={"token": tok})
        assert f.status_code == 200 and f.content == PNG and f.headers["content-type"].startswith("image/png")
        r2 = up(tok, "id.pdf", b"%PDF-1.4 test", "application/pdf")
        assert r2.status_code == 201
        d2 = r2.json()["document"]
        rows = list(db.re_documents.find({"resident_id": RID, "source": "resident_portal_id"}))
        assert len(rows) == 1 and rows[0]["id"] == d2["id"]
        assert requests.get(f"{BASE}/lp/portal/resident/id-document/file", params={"token": tok}).content == b"%PDF-1.4 test"
        # restore an image for the UI / staff checks
        assert up(tok).status_code == 201


class TestStaff:
    def _doc(self):
        return db.re_documents.find_one({"resident_id": RID, "source": "resident_portal_id"})

    def test_sa_sees_and_downloads(self, sa, tok):
        d = self._doc()
        lst = requests.get(f"{BASE}/re/documents", params={"resident_id": RID}, headers=sa).json()
        assert any(x["id"] == d["id"] for x in lst["documents"]) and lst["can_view_phi"] is True
        f = requests.get(f"{BASE}/re/documents/{d['id']}/file", headers=sa)
        assert f.status_code == 200 and f.content == PNG

    def test_staff_without_phi_blocked(self, staff, tok):
        d = self._doc()
        r = requests.get(f"{BASE}/re/documents", params={"resident_id": RID}, headers=staff)
        assert r.status_code == 200, r.text
        assert r.json()["can_view_phi"] is False
        assert all(x["id"] != d["id"] for x in r.json()["documents"])
        f = requests.get(f"{BASE}/re/documents/{d['id']}/file", headers=staff)
        assert f.status_code == 403

    def test_staff_with_phi_sees(self, sa, staff, tok):
        r = requests.put(f"{BASE}/access/person/staff/{SID}", headers=sa,
                         json={"card_access": {"cap_re_docs": "view", "cap_00": "view"}, "actions": ["view_resident_phi"]})
        assert r.status_code == 200, r.text
        d = self._doc()
        lst = requests.get(f"{BASE}/re/documents", params={"resident_id": RID}, headers=staff)
        assert any(x["id"] == d["id"] for x in lst.json()["documents"]), lst.text
        assert requests.get(f"{BASE}/re/documents/{d['id']}/file", headers=staff).status_code == 200
        requests.put(f"{BASE}/access/person/staff/{SID}", headers=sa,
                     json={"card_access": {"cap_re_docs": "view", "cap_00": "view"}, "actions": []})
