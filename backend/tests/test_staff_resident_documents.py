# Staff read access to resident documents (uploaded + signed), PHI included; writes stay restricted.
import os
import time
import jwt
import pytest
import requests
from datetime import datetime, timedelta, timezone
from pymongo import MongoClient
from dotenv import load_dotenv

load_dotenv("/app/frontend/.env")
load_dotenv("/app/backend/.env")
BASE = os.environ.get("REACT_APP_BACKEND_URL").rstrip("/") + "/api"
RID = "72362656-6137-4d05-9269-2bb3d551b2c7"
PDF = b"%PDF-1.4\n1 0 obj<<>>endobj\ntrailer<<>>\n%%EOF\n"
mdb = MongoClient(os.environ["MONGO_URL"])[os.environ["DB_NAME"]]


def sign_in(ident, pin):
    r = requests.post(f"{BASE}/auth/sign-in", json={"identifier": ident, "pin": pin}, timeout=30)
    assert r.status_code == 200, r.text
    d = r.json()
    return d.get("access_token") or d.get("token")


@pytest.fixture(scope="module")
def sa():
    return {"Authorization": f"Bearer {sign_in('qa.sa@theexchangealliance.org', '246810')}"}


@pytest.fixture(scope="module")
def staff():
    return {"Authorization": f"Bearer {sign_in('test.staffdocs@theexchangealliance.org', '975310')}"}


@pytest.fixture(scope="module")
def partner():
    uid = "rl-7e57ead0-0000-4000-8000-00000000a001"
    tok = jwt.encode({"sub": uid, "email": "x@partner.desk", "type": "access", "iat": int(time.time()),
                      "exp": datetime.now(timezone.utc) + timedelta(hours=1)}, os.environ["JWT_SECRET"], algorithm="HS256")
    return {"Authorization": f"Bearer {tok}"}


@pytest.fixture(scope="module")
def phi_doc(sa):
    r = requests.post(f"{BASE}/re/documents/upload", headers=sa, timeout=60,
                      data={"resident_id": RID, "document_type": "court_order", "label": "TEST_PHI court order"},
                      files={"file": ("TEST_phi.pdf", PDF, "application/pdf")})
    assert r.status_code == 201, r.text
    d = r.json()
    assert d["is_phi"] is True
    yield d
    mdb.re_documents.delete_one({"id": d["id"]})


@pytest.fixture(scope="module")
def signed_id(sa):
    r = requests.get(f"{BASE}/re/documents/signed", params={"resident_id": RID}, headers=sa, timeout=30)
    assert r.status_code == 200 and r.json()["signed"]
    return r.json()["signed"][0]["id"]


class TestStaffRead:
    def test_list_includes_phi(self, staff, phi_doc):
        r = requests.get(f"{BASE}/re/documents", params={"resident_id": RID}, headers=staff, timeout=30)
        assert r.status_code == 200, r.text
        ids = [d["id"] for d in r.json()["documents"]]
        assert phi_doc["id"] in ids
        assert all("storage_path" not in d for d in r.json()["documents"])

    def test_phi_file(self, staff, phi_doc):
        r = requests.get(f"{BASE}/re/documents/{phi_doc['id']}/file", headers=staff, timeout=60)
        assert r.status_code == 200, r.text
        assert r.content.startswith(b"%PDF")

    def test_nonphi_file(self, staff):
        r = requests.get(f"{BASE}/re/documents/6893aa97-3c46-446c-a163-03f0dddb9012/file", headers=staff, timeout=60)
        assert r.status_code == 200, r.text
        assert len(r.content) > 0

    def test_signed_list(self, staff):
        r = requests.get(f"{BASE}/re/documents/signed", params={"resident_id": RID}, headers=staff, timeout=30)
        assert r.status_code == 200, r.text
        rows = r.json()["signed"]
        assert len(rows) >= 1 and all("id" in x and "title" in x for x in rows)

    def test_signed_file(self, staff, signed_id):
        r = requests.get(f"{BASE}/re/documents/signed/{signed_id}/file", headers=staff, timeout=60)
        assert r.status_code == 200, r.text
        assert r.headers["content-type"].startswith("application/pdf")
        assert "attachment" in r.headers.get("content-disposition", "")
        assert r.content.startswith(b"%PDF")

    def test_unknown_resident_404(self, staff):
        r = requests.get(f"{BASE}/re/documents", params={"resident_id": "nope-xyz"}, headers=staff, timeout=30)
        assert r.status_code == 404

    def test_unknown_signed_404(self, staff):
        r = requests.get(f"{BASE}/re/documents/signed/nope-xyz/file", headers=staff, timeout=30)
        assert r.status_code == 404

    def test_sa_reads(self, sa, signed_id, phi_doc):
        assert requests.get(f"{BASE}/re/documents", params={"resident_id": RID}, headers=sa, timeout=30).status_code == 200
        assert requests.get(f"{BASE}/re/documents/signed/{signed_id}/file", headers=sa, timeout=60).content.startswith(b"%PDF")
        assert requests.get(f"{BASE}/re/documents/{phi_doc['id']}/file", headers=sa, timeout=60).status_code == 200


class TestStaffWritesBlocked:
    def test_upload_403(self, staff):
        r = requests.post(f"{BASE}/re/documents/upload", headers=staff, timeout=60,
                          data={"resident_id": RID, "document_type": "other", "label": "TEST_x"},
                          files={"file": ("TEST_x.pdf", PDF, "application/pdf")})
        assert r.status_code == 403, r.text

    def test_archive_403(self, staff, phi_doc):
        r = requests.patch(f"{BASE}/re/documents/{phi_doc['id']}/archive", headers=staff, timeout=30)
        assert r.status_code == 403
        assert mdb.re_documents.find_one({"id": phi_doc["id"]})["status"] == "active"

    def test_edit_403(self, staff, phi_doc):
        r = requests.patch(f"{BASE}/re/documents/{phi_doc['id']}", json={"label": "hacked"}, headers=staff, timeout=30)
        assert r.status_code == 403

    def test_delete_403(self, staff, phi_doc):
        r = requests.delete(f"{BASE}/re/documents/{phi_doc['id']}", headers=staff, timeout=30)
        assert r.status_code == 403


class TestOthersBlocked:
    @pytest.mark.parametrize("path", ["/re/documents?resident_id=" + RID, "/re/documents/signed?resident_id=" + RID])
    def test_partner_403(self, partner, path):
        assert requests.get(BASE + path, headers=partner, timeout=30).status_code == 403

    def test_partner_files_403(self, partner, signed_id, phi_doc):
        assert requests.get(f"{BASE}/re/documents/signed/{signed_id}/file", headers=partner, timeout=30).status_code == 403
        assert requests.get(f"{BASE}/re/documents/{phi_doc['id']}/file", headers=partner, timeout=30).status_code == 403

    @pytest.mark.parametrize("path", ["/re/documents?resident_id=" + RID, "/re/documents/signed?resident_id=" + RID,
                                      "/re/documents/signed/x/file", "/re/documents/x/file"])
    def test_unauth_401(self, path):
        assert requests.get(BASE + path, timeout=30).status_code == 401
