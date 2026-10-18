# Simplified Documents system (/api/docs): library, auto-send packs, grid, requests, signing (staff/partner/resident), tamper seal, problems inbox link
import io
import os
import uuid
from datetime import datetime, timezone

import bcrypt
import pytest
import requests
from dotenv import load_dotenv
from pymongo import MongoClient
from pypdf import PdfReader
from reportlab.pdfgen import canvas

load_dotenv("/app/backend/.env")
BASE_URL = os.environ.get("REACT_APP_BACKEND_URL").rstrip("/")
API = f"{BASE_URL}/api"
db = MongoClient(os.environ["MONGO_URL"])[os.environ["DB_NAME"]]
NOW = datetime.now(timezone.utc).isoformat()
S = {}


def make_pdf(text="TEST document body"):
    b = io.BytesIO()
    c = canvas.Canvas(b)
    c.drawString(72, 720, text)
    c.showPage()
    c.save()
    return b.getvalue()


def make_docx():
    import docx
    d = docx.Document()
    d.add_paragraph("TEST_ Word paragraph one")
    d.add_paragraph("TEST_ Word paragraph two")
    b = io.BytesIO()
    d.save(b)
    return b.getvalue()


def login(email, pw):
    r = requests.post(f"{API}/auth/login", json={"email": email, "password": pw})
    assert r.status_code == 200, r.text
    return {"Authorization": f"Bearer {r.json()['token']}"}


def upload(h, title, audience, kind="sign", required=True, data=None, name="f.pdf"):
    return requests.post(f"{API}/docs/library", headers=h, files={"file": (name, data or make_pdf(title), "application/octet-stream")},
                         data={"title": title, "audience": audience, "kind": kind, "required": str(required).lower()})


@pytest.fixture(scope="module", autouse=True)
def env():
    rid, pid, uid = f"TEST_{uuid.uuid4()}", f"TEST_{uuid.uuid4()}", f"TEST_{uuid.uuid4()}"
    db.re_residents.insert_one({"id": rid, "first_name": "TEST_Docs", "last_name": "Resident", "status": "active", "created_at": NOW})
    pemail, uemail = f"test_docs_{uuid.uuid4().hex[:6]}@example.com", f"test_docs_staff_{uuid.uuid4().hex[:6]}@example.com"
    db.par_partners.insert_one({"id": pid, "first_name": "TEST_Docs", "last_name": "Partner", "email": pemail, "type": "volunteer_mentor", "status": "active",
                                "password_hash": bcrypt.hashpw(b"TestPass123!", bcrypt.gensalt()).decode(), "created_at": NOW, "history": []})
    db.users.insert_one({"id": uid, "email": uemail, "name": "TEST_Docs Staff", "role": "staff", "status": "active", "staff_permissions": [],
                         "password_hash": bcrypt.hashpw(b"TestPass123!", bcrypt.gensalt()).decode(), "created_at": NOW})
    S.update(rid=rid, pid=pid, uid=uid)
    S["sa"] = login("qa.sa@theexchangealliance.org", "QaSuper2026!x")
    S["sa_id"] = db.users.find_one({"email": "qa.sa@theexchangealliance.org"})["id"]
    # Phase 2: a completed "My Profile" is required before signing
    S["sa_prof"] = db.doc_profiles.find_one({"person_type": "staff", "person_id": S["sa_id"]}, {"_id": 0})
    vals = {"legal_name": "TEST Person", "phone": "8435551234", "email": "t@example.com", "job_title": "QA", "organization": "TEST Org", "title": "Mentor"}
    for kind, p in (("resident", rid), ("partner", pid), ("staff", uid), ("staff", S["sa_id"])):
        db.doc_profiles.update_one({"person_type": kind, "person_id": p}, {"$set": {"values": vals, "completed_at": NOW}}, upsert=True)
    S["staff"] = login(uemail, "TestPass123!")
    r = requests.post(f"{API}/par/auth/login", json={"email": pemail, "password": "TestPass123!"})
    assert r.status_code == 200, r.text
    S["par"] = {"Authorization": f"Bearer {r.json()['token']}"}
    r = requests.post(f"{API}/re/residents/{rid}/portal-token", headers=S["sa"])
    assert r.status_code in (200, 201), r.text
    S["tok"] = r.json()["token"]
    yield
    db.doc_library.delete_many({"title": {"$regex": "^TEST_"}})
    db.doc_requests.delete_many({"title": {"$regex": "^TEST_"}})
    db.re_residents.delete_many({"id": rid})
    db.re_portal_tokens.delete_many({"resident_id": rid})
    db.par_partners.delete_many({"id": pid})
    db.users.delete_many({"id": uid})
    db.doc_profiles.delete_many({"person_id": {"$in": [rid, pid, uid, S["sa_id"]]}})
    if S.get("sa_prof"):
        db.doc_profiles.insert_one(S["sa_prof"])
    db.re_residents.update_many({"program_agreement_source.kind": "documents"}, {"$unset": {"program_agreement_signed_at": "", "program_agreement_source": ""}})


# ── Library upload / permissions / validation ──
class TestLibrary:
    def test_non_pmc_upload_403(self):
        assert upload(S["staff"], "TEST_x", "resident").status_code == 403

    def test_bad_audience_and_bad_file_422(self):
        assert upload(S["sa"], "TEST_x", "nobody").status_code == 422
        assert upload(S["sa"], "TEST_x", "resident", data=b"hello plain text", name="x.txt").status_code == 422

    def test_upload_required_resident_autosends(self):
        pdf = make_pdf("TEST_ResPack body")
        r = upload(S["sa"], "TEST_ResPack", "resident", data=pdf)
        assert r.status_code == 201, r.text
        d = r.json()
        assert d["sent"] >= 39 and d["version"] == 1 and d["required"] is True
        S["res_doc"], S["res_pdf"] = d["id"], pdf
        assert db.doc_requests.count_documents({"library_id": d["id"], "person_id": S["rid"], "status": "pending"}) == 1
        f = requests.get(f"{API}/docs/library/{d['id']}/file", headers=S["sa"])
        assert f.status_code == 200 and f.content == pdf  # PDF kept exact

    def test_docx_converted_optional(self):
        r = upload(S["sa"], "TEST_Docx", "resident", kind="read", required=False, data=make_docx(), name="word.docx")
        assert r.status_code == 201, r.text
        assert r.json()["sent"] == 0
        S["opt_doc"] = r.json()["id"]
        f = requests.get(f"{API}/docs/library/{S['opt_doc']}/file", headers=S["sa"])
        assert f.content[:4] == b"%PDF"
        assert "paragraph one" in PdfReader(io.BytesIO(f.content)).pages[0].extract_text()

    def test_library_list(self):
        docs = requests.get(f"{API}/docs/library", headers=S["sa"]).json()["documents"]
        ids = {d["id"]: d for d in docs}
        assert S["res_doc"] in ids and S["opt_doc"] in ids
        assert ids[S["res_doc"]]["counts"].get("pending", 0) >= 39


# ── Grid + problems inbox ──
class TestGridProblems:
    def test_grid_resident(self):
        g = requests.get(f"{API}/docs/grid?audience=resident", headers=S["sa"]).json()
        assert g["can_excuse"] is False
        me = next(p for p in g["people"] if p["id"] == S["rid"])
        assert me["cells"][S["res_doc"]]["status"] == "pending" and me["missing"] == 1
        assert requests.get(f"{API}/docs/grid?audience=x", headers=S["sa"]).status_code == 422

    def test_problem_pack(self):
        probs = requests.get(f"{API}/problems", headers=S["sa"]).json()
        items = probs.get("problems") or probs.get("items") or probs
        mine = [p for p in items if p.get("code") == "agreement_unsigned" and S["rid"] in str(p.get("id"))]
        assert mine and mine[0]["title"] == "Required documents not signed" and "TEST_ResPack" in mine[0].get("detail", "")
        it = requests.get(f"{API}/problems/item/agreement_unsigned:{S['rid']}", headers=S["sa"]).json()
        assert any(x["title"] == "TEST_ResPack" for x in it["context"]["pack"])

    def test_send_optional(self):
        r = requests.post(f"{API}/docs/requests", headers=S["sa"], json={"library_id": S["opt_doc"], "person_id": S["rid"]})
        assert r.status_code == 201, r.text
        S["opt_req"] = r.json()["id"]
        assert requests.post(f"{API}/docs/requests", headers=S["sa"], json={"library_id": S["opt_doc"], "person_id": S["rid"]}).status_code == 409
        assert requests.post(f"{API}/docs/requests", headers=S["staff"], json={"library_id": S["opt_doc"], "person_id": S["rid"]}).status_code == 403


# ── Resident signing ──
class TestResidentSign:
    def test_list_and_file(self):
        assert requests.get(f"{API}/docs/resident?token=bad").status_code == 401
        r = requests.get(f"{API}/docs/resident?token={S['tok']}").json()
        assert r["waiting"] == 2
        S["res_req"] = next(x["id"] for x in r["documents"] if x["library_id"] == S["res_doc"])
        f = requests.get(f"{API}/docs/resident/{S['res_req']}/file?token={S['tok']}")
        assert f.status_code == 200 and f.content == S["res_pdf"]

    def test_remind(self):
        r = requests.post(f"{API}/docs/requests/{S['res_req']}/remind", headers=S["sa"])
        assert r.status_code == 200 and r.json()["emailed"] is False

    def test_sign_validations(self):
        u = f"{API}/docs/resident/{S['res_req']}/sign?token={S['tok']}"
        assert requests.post(u, json={"typed_name": "TEST Res", "agree": False}).status_code == 422
        assert requests.post(u, json={"typed_name": " a ", "agree": True}).status_code == 422

    def test_sign_required_sets_agreement(self):
        u = f"{API}/docs/resident/{S['res_req']}/sign?token={S['tok']}"
        r = requests.post(u, json={"typed_name": "TEST Docs Resident", "agree": True})
        assert r.status_code == 200, r.text
        assert requests.post(u, json={"typed_name": "TEST Docs Resident", "agree": True}).status_code == 409
        res = db.re_residents.find_one({"id": S["rid"]})
        # Spec: signing all REQUIRED resident docs sets it, even with an optional doc still pending
        assert res.get("program_agreement_signed_at"), "program_agreement_signed_at not set while only an OPTIONAL doc is pending"

    def test_problem_cleared(self):
        items = requests.get(f"{API}/problems", headers=S["sa"]).json()
        items = items.get("problems") or items.get("items") or items
        assert not [p for p in items if p.get("code") == "agreement_unsigned" and S["rid"] in str(p.get("id"))]

    def test_sign_optional_then_agreement(self):
        r = requests.post(f"{API}/docs/resident/{S['opt_req']}/sign?token={S['tok']}", json={"typed_name": "TEST Docs Resident", "agree": True})
        assert r.status_code == 200, r.text
        res = db.re_residents.find_one({"id": S["rid"]})
        assert res.get("program_agreement_signed_at") and res["program_agreement_source"]["kind"] == "documents"

    def test_signed_pdf_and_tamper(self):
        f = requests.get(f"{API}/docs/requests/{S['res_req']}/signed-pdf", headers=S["sa"])
        assert f.status_code == 200
        rd = PdfReader(io.BytesIO(f.content))
        assert len(rd.pages) >= 2 and "Signature Certificate" in rd.pages[-1].extract_text()
        q = db.doc_requests.find_one({"id": S["res_req"]})
        db.doc_requests.update_one({"id": S["res_req"]}, {"$set": {"signed_sha256": "0" * 64}})
        try:
            assert requests.get(f"{API}/docs/requests/{S['res_req']}/signed-pdf", headers=S["sa"]).status_code == 409
        finally:
            db.doc_requests.update_one({"id": S["res_req"]}, {"$set": {"signed_sha256": q["signed_sha256"]}})
        assert requests.post(f"{API}/docs/requests/{S['res_req']}/remind", headers=S["sa"]).status_code == 409

    def test_signed_search(self):
        rows = requests.get(f"{API}/docs/signed?q=TEST_Docs", headers=S["sa"]).json()["signed"]
        assert {S["res_req"], S["opt_req"]} <= {x["id"] for x in rows}
        assert all("signed_sha256" in x for x in rows)


# ── Staff docs: excuse rules + own signing ──
class TestStaff:
    def test_staff_pack_and_excuse(self):
        r = upload(S["sa"], "TEST_StaffPack", "staff")
        assert r.status_code == 201
        S["staff_doc"] = r.json()["id"]
        g = requests.get(f"{API}/docs/grid?audience=staff", headers=S["sa"]).json()
        assert g["can_excuse"] is True
        cell = next(p for p in g["people"] if p["id"] == S["uid"])["cells"][S["staff_doc"]]
        qid = cell["id"]
        u = f"{API}/docs/requests/{qid}/excuse"
        assert requests.post(u, headers=S["staff"], json={"reason": "x"}).status_code == 403
        assert requests.post(u, headers=S["sa"], json={"reason": "  "}).status_code == 422
        assert requests.post(f"{API}/docs/requests/{S['res_req']}/excuse", headers=S["sa"], json={"reason": "x"}).status_code in (409, 422)
        r = requests.post(u, headers=S["sa"], json={"reason": "TEST on leave"})
        assert r.status_code == 200 and r.json()["status"] == "excused"
        g = requests.get(f"{API}/docs/grid?audience=staff", headers=S["sa"]).json()
        p = next(p for p in g["people"] if p["id"] == S["uid"])
        assert p["missing"] == 0 and p["cells"][S["staff_doc"]]["excuse"]["reason"] == "TEST on leave"

    def test_sa_signs_own(self):
        r = requests.get(f"{API}/docs/me", headers=S["sa"]).json()
        q = next(x for x in r["documents"] if x["library_id"] == S["staff_doc"])
        f = requests.get(f"{API}/docs/me/{q['id']}/file", headers=S["sa"])
        assert f.content[:4] == b"%PDF"
        r = requests.post(f"{API}/docs/me/{q['id']}/sign", headers=S["sa"], json={"typed_name": "QA Super Admin", "agree": True})
        assert r.status_code == 200
        S["sa_req"] = q["id"]
        # other user can't touch it
        assert requests.post(f"{API}/docs/me/{q['id']}/sign", headers=S["staff"], json={"typed_name": "QA", "agree": True}).status_code == 404


# ── Partner portal signing ──
class TestPartner:
    def test_partner_sign(self):
        r = upload(S["sa"], "TEST_PartnerPack", "partner")
        assert r.status_code == 201
        S["par_doc"] = r.json()["id"]
        lst = requests.get(f"{API}/docs/partner", headers=S["par"]).json()
        q = next(x for x in lst["documents"] if x["library_id"] == S["par_doc"])
        assert requests.get(f"{API}/docs/partner/{q['id']}/file", headers=S["par"]).status_code == 200
        r = requests.post(f"{API}/docs/partner/{q['id']}/sign", headers=S["par"], json={"typed_name": "TEST Partner", "agree": True})
        assert r.status_code == 200
        assert requests.get(f"{API}/docs/partner", headers=S["sa"]).status_code in (401, 403)


# ── Versioning, edit, archive, restore, cancel ──
class TestLifecycle:
    def test_new_version_resign(self):
        r = requests.post(f"{API}/docs/library/{S['par_doc']}/version", headers=S["sa"],
                          files={"file": ("v2.pdf", make_pdf("v2"), "application/pdf")}, data={"resign": "true"})
        assert r.status_code == 200, r.text
        assert r.json()["version"] == 2 and r.json()["sent"] >= 1
        lst = requests.get(f"{API}/docs/partner", headers=S["par"]).json()
        assert any(x["library_id"] == S["par_doc"] and x["status"] == "pending" and x["version"] == 2 for x in lst["documents"])
        g = requests.get(f"{API}/docs/grid?audience=partner", headers=S["sa"]).json()
        p = next(p for p in g["people"] if p["id"] == S["pid"])
        assert p["cells"][S["par_doc"]]["status"] == "pending" and p["missing"] == 1

    def test_patch(self):
        r = requests.patch(f"{API}/docs/library/{S['par_doc']}", headers=S["sa"], json={"title": "TEST_PartnerPack2", "kind": "read"})
        assert r.status_code == 200
        assert requests.patch(f"{API}/docs/library/{S['par_doc']}", headers=S["sa"], json={"kind": "bad"}).status_code == 422
        q = db.doc_requests.find_one({"library_id": S["par_doc"], "status": "pending"})
        assert q["title"] == "TEST_PartnerPack2" and q["kind"] == "read"

    def test_cancel(self):
        q = db.doc_requests.find_one({"library_id": S["par_doc"], "status": "pending"})
        r = requests.post(f"{API}/docs/requests/{q['id']}/cancel", headers=S["sa"], json={"reason": "TEST"})
        assert r.status_code == 200
        assert db.doc_requests.find_one({"id": q["id"]})["status"] == "voided"

    def test_archive_restore(self):
        u = f"{API}/docs/library/{S['res_doc']}"
        # re-create a pending for archive check via optional send on staff doc is not needed: resident pack still pending for 38 others
        assert requests.post(f"{u}/archive", headers=S["sa"], json={"reason": " "}).status_code == 422
        r = requests.post(f"{u}/archive", headers=S["sa"], json={"reason": "TEST done"})
        assert r.status_code == 200 and r.json()["cancelled"] >= 38
        ids = [d["id"] for d in requests.get(f"{API}/docs/library", headers=S["sa"]).json()["documents"]]
        assert S["res_doc"] not in ids
        ids = [d["id"] for d in requests.get(f"{API}/docs/library?include_archived=true", headers=S["sa"]).json()["documents"]]
        assert S["res_doc"] in ids
        assert requests.post(f"{u}/version", headers=S["sa"], files={"file": ("v.pdf", make_pdf(), "application/pdf")}).status_code == 409
        assert requests.post(f"{u}/restore", headers=S["sa"]).status_code == 200
        assert db.doc_requests.count_documents({"library_id": S["res_doc"], "status": "pending"}) >= 38
