# Documents phase 2 (/api/docs): auto-detected blanks, setup (layout/page/fields/detect), "My Profile" (staff/partner/resident), auto-filled forms, fills + stamped signed PDF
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
RID = "b122b0d3-c1fc-45c3-9ea8-9610f82ff628"
ER = open(os.path.join(os.path.dirname(__file__), "fixtures", "er.pdf"), "rb").read()
ASC = open(os.path.join(os.path.dirname(__file__), "fixtures", "asc.pdf"), "rb").read()
S = {}


def simple_pdf(text="TEST simple body"):
    b = io.BytesIO()
    c = canvas.Canvas(b)
    c.drawString(72, 720, text)
    c.showPage()
    c.save()
    return b.getvalue()


def login(email, pw):
    r = requests.post(f"{API}/auth/login", json={"email": email, "password": pw})
    assert r.status_code == 200, r.text
    return {"Authorization": f"Bearer {r.json()['token']}"}


def upload(h, title, audience, data, required=False, kind="sign"):
    return requests.post(f"{API}/docs/library", headers=h, files={"file": ("f.pdf", data, "application/pdf")},
                         data={"title": title, "audience": audience, "kind": kind, "required": str(required).lower()})


@pytest.fixture(scope="module", autouse=True)
def env():
    pid, uid = f"TEST_{uuid.uuid4()}", f"TEST_{uuid.uuid4()}"
    pemail, uemail = f"test_docs2_{uuid.uuid4().hex[:6]}@example.com", f"test_docs2_staff_{uuid.uuid4().hex[:6]}@example.com"
    db.par_partners.insert_one({"id": pid, "first_name": "TEST_Amb", "last_name": "Partner", "email": pemail, "type": "org_ambassador", "organization": "TEST Org",
                                "status": "active", "password_hash": bcrypt.hashpw(b"TestPass123!", bcrypt.gensalt()).decode(), "created_at": NOW, "history": []})
    db.users.insert_one({"id": uid, "email": uemail, "name": "TEST_Docs2 Staff", "role": "staff", "status": "active", "staff_permissions": [],
                         "password_hash": bcrypt.hashpw(b"TestPass123!", bcrypt.gensalt()).decode(), "created_at": NOW})
    global RID
    S.update(pid=pid, uid=uid)
    S["sa"] = login("qa.sa@theexchangealliance.org", "QaSuper2026!x")
    RID = requests.post(f"{API}/re/residents", headers=S["sa"], json={"first_name": "TEST_Docs", "last_name": "Resident", "intake_date": "2026-06-01",
                                                                      "case_manager": {"name": "Tim", "email": "tim@example.com"}}).json()["id"]
    phone = "843555" + str(uuid.uuid4().int)[:4]
    assert requests.post(f"{API}/re/residents/{RID}/lifepass-pin", headers=S["sa"], json={"pin": "482913", "phone": phone}).status_code == 200
    S["sa_id"] = db.users.find_one({"email": "qa.sa@theexchangealliance.org"})["id"]
    S["sa_prof"] = db.doc_profiles.find_one({"person_type": "staff", "person_id": S["sa_id"]}, {"_id": 0})
    db.doc_profiles.delete_many({"person_type": "staff", "person_id": S["sa_id"]})
    S["staff"] = login(uemail, "TestPass123!")
    r = requests.post(f"{API}/par/auth/login", json={"email": pemail, "password": "TestPass123!"})
    assert r.status_code == 200, r.text
    S["par"] = {"Authorization": f"Bearer {r.json()['token']}"}
    r = requests.post(f"{API}/lp/auth/login-pin", json={"identifier": phone, "pin": "482913"})
    assert r.status_code == 200, r.text
    S["tok"] = r.json()["token"]
    yield
    ids = [d["id"] for d in db.doc_library.find({"title": {"$regex": "^TEST_P2"}}, {"id": 1})]
    db.doc_library.delete_many({"id": {"$in": ids}})
    db.doc_requests.delete_many({"library_id": {"$in": ids}})
    db.par_partners.delete_many({"id": pid})
    db.re_residents.delete_many({"id": RID})
    db.doc_profiles.delete_many({"person_id": RID})
    db.users.delete_many({"id": uid})
    db.doc_profiles.delete_many({"person_id": {"$in": [pid, uid]}})
    db.doc_profiles.delete_many({"person_type": "staff", "person_id": S["sa_id"]})
    if S.get("sa_prof"):
        db.doc_profiles.insert_one(S["sa_prof"])
    db.re_residents.update_many({"program_agreement_source.kind": "documents"}, {"$unset": {"program_agreement_signed_at": "", "program_agreement_source": ""}})


# ── Upload + auto-detect + not sent until ready ──
class TestSetup:
    def test_upload_detects_blanks_not_ready(self):
        r = upload(S["sa"], "TEST_P2 Emergency", "resident", ER, required=False)
        assert r.status_code == 201, r.text
        d = r.json()
        assert d["ready"] is False and d["sent"] == 0
        keys = [f["key"] for f in d["fields"]]
        for k in ("full_name", "dob_platform_id", "emergency_contact", "fill", "signature", "date_signed", "pmc_william", "pmc_heather", "pmc_andrew"):
            assert k in keys, (k, keys)
        S["er"], S["er_fields"] = d["id"], d["fields"]

    def test_simple_pdf_ready_true(self):
        r = upload(S["sa"], "TEST_P2 Simple", "resident", simple_pdf(), required=False)
        assert r.status_code == 201 and r.json()["ready"] is True and r.json()["fields"] == []

    def test_required_partner_not_sent_until_saved(self):
        r = upload(S["sa"], "TEST_P2 Charter", "partner", ASC, required=True)
        assert r.status_code == 201, r.text
        d = r.json()
        assert d["ready"] is False and d["sent"] == 0
        S["asc"], S["asc_fields"] = d["id"], d["fields"]
        g = requests.get(f"{API}/docs/grid", params={"audience": "partner"}, headers=S["sa"]).json()
        assert all(S["asc"] not in p["cells"] for p in g["people"])
        assert db.doc_requests.count_documents({"library_id": S["asc"]}) == 0
        # partner list doesn't show it either
        lst = requests.get(f"{API}/docs/partner", headers=S["par"]).json()
        assert all(x["library_id"] != S["asc"] for x in lst["documents"])

    def test_keys(self):
        r = requests.get(f"{API}/docs/keys", headers=S["sa"])
        assert r.status_code == 200
        ks = {k["key"] for k in r.json()["keys"]}
        assert {"full_name", "fill", "signature", "pmc_william", "platform_room", "house", "case_manager"} <= ks

    def test_layout_and_page(self):
        r = requests.get(f"{API}/docs/library/{S['er']}/layout", headers=S["sa"])
        assert r.status_code == 200
        d = r.json()
        assert len(d["pages"]) >= 2 and d["ready"] is False and len(d["fields"]) == len(S["er_fields"])
        p = requests.get(f"{API}/docs/library/{S['er']}/page/0", headers=S["sa"])
        assert p.status_code == 200 and p.headers["content-type"] == "image/png" and p.content[:4] == b"\x89PNG"
        assert requests.get(f"{API}/docs/library/{S['er']}/page/99", headers=S["sa"]).status_code == 404
        assert requests.get(f"{API}/docs/library/{S['er']}/page/-1", headers=S["sa"]).status_code == 404

    def test_detect(self):
        r = requests.post(f"{API}/docs/library/{S['er']}/detect", headers=S["sa"])
        assert r.status_code == 200 and len(r.json()["fields"]) == len(S["er_fields"])

    def test_setup_non_pmc_403(self):
        assert requests.get(f"{API}/docs/library/{S['er']}/layout", headers=S["staff"]).status_code == 403
        assert requests.put(f"{API}/docs/library/{S['er']}/fields", headers=S["staff"], json={"fields": []}).status_code == 403
        assert requests.post(f"{API}/docs/library/{S['er']}/detect", headers=S["staff"]).status_code == 403

    def test_fields_validation(self):
        f = dict(S["er_fields"][0], key="bogus")
        assert requests.put(f"{API}/docs/library/{S['er']}/fields", headers=S["sa"], json={"fields": [f]}).status_code == 422
        f = dict(S["er_fields"][0], key="fill", label="  ")
        assert requests.put(f"{API}/docs/library/{S['er']}/fields", headers=S["sa"], json={"fields": [f]}).status_code == 422
        f = dict(S["er_fields"][0], x=1.5)
        assert requests.put(f"{API}/docs/library/{S['er']}/fields", headers=S["sa"], json={"fields": [f]}).status_code == 422

    def test_save_fields_er(self):
        flds = S["er_fields"] + [{"id": "optfill01", "page": 0, "x": 0.1, "y": 0.9, "w": 0.3, "h": 0.02, "key": "fill", "label": "TEST optional note", "required": False}]
        r = requests.put(f"{API}/docs/library/{S['er']}/fields", headers=S["sa"], json={"fields": flds})
        assert r.status_code == 200, r.text
        assert r.json()["sent"] == 0 and len(r.json()["fields"]) == len(flds)
        lay = requests.get(f"{API}/docs/library/{S['er']}/layout", headers=S["sa"]).json()
        assert lay["ready"] is True and len(lay["fields"]) == len(flds)

    def test_save_fields_required_sends(self):
        r = requests.put(f"{API}/docs/library/{S['asc']}/fields", headers=S["sa"], json={"fields": S["asc_fields"]})
        assert r.status_code == 200, r.text
        assert r.json()["sent"] >= 1
        assert db.doc_requests.count_documents({"library_id": S["asc"], "person_id": S["pid"], "status": "pending"}) == 1


# ── Profiles ──
class TestProfiles:
    def test_staff_profile_validation(self):
        p = requests.get(f"{API}/docs/me-profile", headers=S["staff"]).json()
        assert p["editable"] is True and p["complete"] is False and p["values"]["legal_name"] == "TEST_Docs2 Staff"
        bad = [({"legal_name": "A", "phone": "8435551234", "email": "a@b.c"}, "Job title"),
               ({"legal_name": "A", "phone": "8435551234", "email": "nope", "job_title": "x"}, "email"),
               ({"legal_name": "A", "phone": "12345", "email": "a@b.c", "job_title": "x"}, "phone")]
        for vals, word in bad:
            r = requests.put(f"{API}/docs/me-profile", headers=S["staff"], json={"values": vals})
            assert r.status_code == 422 and word.lower() in r.json()["detail"].lower(), r.text

    def test_staff_profile_save(self):
        r = requests.put(f"{API}/docs/me-profile", headers=S["staff"], json={"values": {"legal_name": "TEST Staff Legal", "preferred_name": "Tess", "phone": "(843) 555-1234",
                                                                                           "email": "tess@example.com", "job_title": "Case Manager"}})
        assert r.status_code == 200 and r.json()["complete"] is True
        assert requests.get(f"{API}/docs/me-profile", headers=S["staff"]).json()["values"]["job_title"] == "Case Manager"

    def test_partner_profile_defaults(self):
        p = requests.get(f"{API}/docs/partner-profile", headers=S["par"]).json()
        assert p["values"]["title"] == "Ambassador" and p["values"]["organization"] == "TEST Org" and p["complete"] is False
        assert {f["key"] for f in p["fields"]} >= {"organization", "title", "legal_name", "phone", "email"}

    def test_partner_sign_blocked_until_profile(self):
        lst = requests.get(f"{API}/docs/partner", headers=S["par"]).json()
        assert lst["profile_complete"] is False
        q = next(x for x in lst["documents"] if x["library_id"] == S["asc"])
        S["par_q"] = q["id"]
        r = requests.post(f"{API}/docs/partner/{q['id']}/sign", headers=S["par"], json={"typed_name": "TEST Amb", "agree": True, "fills": {}})
        assert r.status_code == 409 and "profile" in r.json()["detail"].lower()

    def test_resident_profile_readonly_confirm(self):
        p = requests.get(f"{API}/docs/resident-profile", params={"token": S["tok"]})
        assert p.status_code == 200, p.text
        p = p.json()
        assert p["editable"] is False and p["complete"] is False and p["values"]["legal_name"].startswith("TEST_Docs")
        assert p["values"]["case_manager"].startswith("Tim")
        assert requests.get(f"{API}/docs/resident-profile", params={"token": "rp_bad"}).status_code in (401, 403)

    def test_admin_profiles(self):
        r = requests.get(f"{API}/docs/profiles/partner/{S['pid']}", headers=S["sa"])
        assert r.status_code == 200 and r.json()["values"]["title"] == "Ambassador"
        assert requests.get(f"{API}/docs/profiles/nobody/x", headers=S["sa"]).status_code == 422
        assert requests.put(f"{API}/docs/profiles/resident/{RID}", headers=S["sa"], json={"values": {}}).status_code == 422
        assert requests.get(f"{API}/docs/profiles/partner/{S['pid']}", headers=S["staff"]).status_code == 403
        r = requests.put(f"{API}/docs/profiles/partner/{S['pid']}", headers=S["sa"], json={"values": {"legal_name": "TEST Amb Legal", "phone": "843-555-0000", "email": "amb@example.com",
                                                                                                      "organization": "TEST Org", "title": "Ambassador"}})
        assert r.status_code == 200 and r.json()["complete"] is True
        assert requests.get(f"{API}/docs/partner", headers=S["par"]).json()["profile_complete"] is True


# ── Auto-filled form + fills + stamped signed PDF ──
class TestSigning:
    def test_resident_form_and_sign(self):
        r = requests.post(f"{API}/docs/requests", headers=S["sa"], json={"library_id": S["er"], "person_id": RID})
        assert r.status_code == 201, r.text
        qid = r.json()["id"]
        S["res_q"] = qid
        t = {"token": S["tok"]}
        lst = requests.get(f"{API}/docs/resident", params=t).json()
        assert lst["profile_complete"] is False
        f = requests.get(f"{API}/docs/resident/{qid}/form", params=t)
        assert f.status_code == 200, f.text
        f = f.json()
        assert len(f["pages"]) >= 2
        by = {x["key"]: x for x in f["fields"]}
        assert by["full_name"]["value"].startswith("TEST_Docs") and by["full_name"]["editable"] is False
        assert by["pmc_william"]["value"] == "William Smith"
        assert by["dob_platform_id"]["value"].startswith("") and "TEA-" in by["dob_platform_id"]["value"]
        fills = [x for x in f["fields"] if x["editable"]]
        assert fills and all(x["key"] == "fill" or not x["value"] for x in fills)
        pg = requests.get(f"{API}/docs/resident/{qid}/page/0", params=t)
        assert pg.status_code == 200 and pg.content[:4] == b"\x89PNG"
        assert requests.get(f"{API}/docs/resident/{qid}/page/50", params=t).status_code == 404
        # profile not confirmed → 409
        r = requests.post(f"{API}/docs/resident/{qid}/sign", params=t, json={"typed_name": "TEST Docs", "agree": True, "fills": {}})
        assert r.status_code == 409 and "profile" in r.json()["detail"].lower()
        assert requests.put(f"{API}/docs/resident-profile", params=t, json={}).json()["complete"] is True
        # missing required fill → 422 lists label
        r = requests.post(f"{API}/docs/resident/{qid}/sign", params=t, json={"typed_name": "TEST Docs", "agree": True, "fills": {}})
        assert r.status_code == 422 and "Allergies" in r.json()["detail"], r.text
        answers = {x["id"]: ("TEST peanuts" if x["key"] == "fill" else "TEST answer") for x in fills if x["required"]}
        r = requests.post(f"{API}/docs/resident/{qid}/sign", params=t, json={"typed_name": "TEST Docs Resident", "agree": True, "fills": answers})
        assert r.status_code == 200, r.text
        pdf = requests.get(f"{API}/docs/requests/{qid}/signed-pdf", headers=S["sa"])
        assert pdf.status_code == 200
        rd = PdfReader(io.BytesIO(pdf.content))
        assert len(rd.pages) == len(PdfReader(io.BytesIO(ER)).pages) + 1
        txt = "".join(p.extract_text() for p in rd.pages)
        assert "TEST peanuts" in txt and "TEST_Docs Resident" in txt and "Signature Certificate" in txt and "William Smith" in txt

    def test_partner_form_values_and_sign(self):
        qid = S["par_q"]
        f = requests.get(f"{API}/docs/partner/{qid}/form", headers=S["par"]).json()
        by = {x["key"]: x for x in f["fields"]}
        assert by["organization"]["value"] == "TEST Org"
        assert by["name_title"]["value"] == "TEST Amb Legal, Ambassador of TEST Org", by["name_title"]["value"]
        assert "amb@example.com" in by["email_phone"]["value"]
        fill = next(x for x in f["fields"] if x["editable"])
        r = requests.post(f"{API}/docs/partner/{qid}/sign", headers=S["par"], json={"typed_name": "TEST Amb Legal", "agree": True, "fills": {fill["id"]: "Non-Profit"}})
        assert r.status_code == 200, r.text
        txt = "".join(p.extract_text() for p in PdfReader(io.BytesIO(requests.get(f"{API}/docs/requests/{qid}/signed-pdf", headers=S["sa"]).content)).pages)
        assert "Non-Profit" in txt and "TEST Org" in txt

    def test_staff_me_flow(self):
        r = upload(S["sa"], "TEST_P2 Staff", "staff", ER, required=False)
        lid = r.json()["id"]
        requests.put(f"{API}/docs/library/{lid}/fields", headers=S["sa"], json={"fields": r.json()["fields"]})
        q = requests.post(f"{API}/docs/requests", headers=S["sa"], json={"library_id": lid, "person_id": S["sa_id"]}).json()
        lst = requests.get(f"{API}/docs/me", headers=S["sa"]).json()
        assert lst["profile_complete"] is False
        assert requests.post(f"{API}/docs/me/{q['id']}/sign", headers=S["sa"], json={"typed_name": "QA SA", "agree": True}).status_code == 409
        r = requests.put(f"{API}/docs/me-profile", headers=S["sa"], json={"values": {"legal_name": "QA Super Admin", "phone": "8435559999", "email": "qa.sa@theexchangealliance.org", "job_title": "QA"}})
        assert r.status_code == 200
        f = requests.get(f"{API}/docs/me/{q['id']}/form", headers=S["sa"]).json()
        assert {x["key"]: x["value"] for x in f["fields"]}["full_name"] == "QA Super Admin"
        # other staff can't see it
        assert requests.get(f"{API}/docs/me/{q['id']}/form", headers=S["staff"]).status_code == 404
        answers = {x["id"]: "None" for x in f["fields"] if x["editable"]}
        assert requests.post(f"{API}/docs/me/{q['id']}/sign", headers=S["sa"], json={"typed_name": "QA Super Admin", "agree": True, "fills": answers}).status_code == 200
