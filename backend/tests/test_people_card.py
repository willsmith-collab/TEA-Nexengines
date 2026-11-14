# People card (cap_people): roster, profile card, documents, notes, linked residents, archive/restore, PMC-only access
import os
import subprocess
import uuid

import pytest
import requests
from pymongo import MongoClient
from dotenv import load_dotenv

load_dotenv("/app/frontend/.env")
load_dotenv("/app/backend/.env")
BASE_URL = os.environ.get("REACT_APP_BACKEND_URL").rstrip("/")
API = f"{BASE_URL}/api"
db = MongoClient(os.environ["MONGO_URL"])[os.environ["DB_NAME"]]
HELPER = "/app/backend/tests/people_fixtures_helper.py"
NONPMC = "test-people-nonpmc-0001"
STAFF_ARCH = "test-people-staffarch-0001"
PARTNER = "test-people-partner-0001"


def sign_in(identifier, pin, **kw):
    r = requests.post(f"{API}/auth/sign-in", json={"identifier": identifier, "pin": pin, **kw}, timeout=30)
    assert r.status_code == 200, r.text
    d = r.json()
    return d.get("token") or d.get("access_token")


@pytest.fixture(scope="module", autouse=True)
def fixtures():
    subprocess.run(["python3", HELPER, "make"], check=True)
    yield
    subprocess.run(["python3", HELPER, "rm"], check=True)


@pytest.fixture(scope="module")
def sa():
    s = requests.Session()
    s.headers["Authorization"] = f"Bearer {sign_in('qa.sa@theexchangealliance.org', '246810')}"
    return s


@pytest.fixture(scope="module")
def sa_id(sa):
    return db.users.find_one({"email": "qa.sa@theexchangealliance.org"})["id"]


@pytest.fixture(scope="module")
def nonpmc():
    s = requests.Session()
    s.headers["Authorization"] = f"Bearer {sign_in('test.people.nonpmc@theexchangealliance.org', '975310')}"
    return s


@pytest.fixture(scope="module")
def vendor(sa):
    phone = f"843555{uuid.uuid4().int % 10000:04d}"
    r = sa.post(f"{API}/cv/admin/vendors", json={"name": "TEST_People Vendor", "company": "TEST People Co", "phone": phone, "pin": "112233",
                                                  "pin_confirm": "112233", "portal_url": f"{BASE_URL}/vendor/login"})
    assert r.status_code == 201, r.text
    v = r.json().get("vendor") or r.json()
    yield v["id"]
    db.cv_vendors.delete_one({"id": v["id"]})
    db.users.delete_one({"id": f"cv-{v['id']}"})
    db.cv_sessions.delete_many({"vendor_id": v["id"]})
    for c in ("people_notes", "people_log", "doc_requests"):
        db[c].delete_many({"person_id": v["id"]})
    db.doc_profiles.delete_many({"person_id": v["id"]})


class TestAccess:
    def test_cap_people_card_exists(self, sa):
        doc = db.nex_os_schema.find_one({"version": 1})
        c = [x for x in doc.get("capabilities_template", []) if x.get("id") == "cap_people"]
        assert c, "cap_people not in nex_os_schema template"
        print("cap_people", {k: c[0].get(k) for k in ("name", "window", "status")})

    @pytest.mark.parametrize("path,method", [("", "get"), (f"/partner/{PARTNER}", "get"), (f"/partner/{PARTNER}/documents", "get"),
                                             (f"/partner/{PARTNER}/notes", "get"), (f"/partner/{PARTNER}/residents", "get"),
                                             (f"/partner/{PARTNER}/archive", "post"), (f"/partner/{PARTNER}/restore", "post")])
    def test_nonpmc_forbidden(self, nonpmc, path, method):
        r = getattr(nonpmc, method)(f"{API}/people{path}", **({"json": {"reason": "x"}} if method == "post" else {}))
        assert r.status_code == 403, f"{path}: {r.status_code} {r.text[:200]}"
        assert db.par_partners.find_one({"id": PARTNER})["status"] == "active"

    def test_unauth_401(self):
        assert requests.get(f"{API}/people").status_code in (401, 403)


class TestRoster:
    def test_roster_all(self, sa):
        r = sa.get(f"{API}/people")
        assert r.status_code == 200
        ppl = r.json()["people"]
        kinds = {p["kind"] for p in ppl}
        assert {"staff", "partner", "contract_vendor"} <= kinds
        p = next(x for x in ppl if x["id"] == PARTNER)
        assert p["waiting"] == 0 and p["signed"] == 0 and p["archived"] is False
        assert all("password_hash" not in x and "pin_hash" not in x for x in ppl)

    @pytest.mark.parametrize("kind", ["staff", "partner", "contract_vendor"])
    def test_roster_kind(self, sa, kind):
        ppl = sa.get(f"{API}/people", params={"kind": kind}).json()["people"]
        assert ppl and all(p["kind"] == kind for p in ppl)

    def test_roster_search_and_archived(self, sa):
        ppl = sa.get(f"{API}/people", params={"q": "TEST_People Partner"}).json()["people"]
        assert [p["id"] for p in ppl] == [PARTNER]
        arch = sa.get(f"{API}/people", params={"status": "archived"}).json()["people"]
        assert all(p["archived"] for p in arch)

    def test_unknown_kind_404(self, sa):
        assert sa.get(f"{API}/people/resident/abc").status_code == 404
        assert sa.get(f"{API}/people/staff/nope-nope").status_code == 404


class TestDetail:
    def test_detail_partner(self, sa):
        r = sa.get(f"{API}/people/partner/{PARTNER}")
        assert r.status_code == 200
        d = r.json()
        assert d["person"]["name"] == "TEST_People Partner"
        assert set(d["counts"]) >= {"notes", "waiting", "signed", "residents"}
        assert "fields" in d["profile"] and "values" in d["profile"]

    def test_profile_validation_and_save(self, sa):
        prof = sa.get(f"{API}/people/partner/{PARTNER}").json()["profile"]
        keys = [f["key"] for f in prof["fields"]]
        print("profile keys", keys)
        if "email" in keys:
            bad = sa.put(f"{API}/people/partner/{PARTNER}/profile", json={"values": {**prof["values"], "email": "noatsign"}})
            assert bad.status_code in (400, 422), bad.text
        if "phone" in keys:
            bad = sa.put(f"{API}/people/partner/{PARTNER}/profile", json={"values": {**prof["values"], "phone": "123"}})
            assert bad.status_code in (400, 422), bad.text
        vals = {k: prof["values"].get(k) or "" for k in keys}
        for f in prof["fields"]:
            if f["key"] == "email":
                vals["email"] = "test.people.partner@example.com"
            elif f["key"] == "phone":
                vals["phone"] = "8435550199"
            elif not vals[f["key"]]:
                vals[f["key"]] = "TEST value"
        ok = sa.put(f"{API}/people/partner/{PARTNER}/profile", json={"values": vals})
        assert ok.status_code == 200, ok.text
        again = sa.get(f"{API}/people/partner/{PARTNER}").json()["profile"]
        assert again["values"].get("phone", "").replace("-", "").replace("(", "").replace(")", "").replace(" ", "")[-10:] in ("8435550199", "")


class TestNotes:
    def test_add_list_delete(self, sa):
        r = sa.post(f"{API}/people/partner/{PARTNER}/notes", json={"text": "TEST_ note one"})
        assert r.status_code == 201
        nid = r.json()["id"]
        lst = sa.get(f"{API}/people/partner/{PARTNER}/notes").json()["notes"]
        assert any(n["id"] == nid and n["text"] == "TEST_ note one" for n in lst)
        assert sa.get(f"{API}/people/partner/{PARTNER}").json()["counts"]["notes"] == 1
        assert sa.post(f"{API}/people/partner/{PARTNER}/notes", json={"text": "   "}).status_code == 422
        assert sa.delete(f"{API}/people/notes/{nid}").status_code == 200
        assert not sa.get(f"{API}/people/partner/{PARTNER}/notes").json()["notes"]
        assert sa.delete(f"{API}/people/notes/{nid}").status_code == 404


class TestResidents:
    def test_tim_boatright_linked(self, sa):
        staff = sa.get(f"{API}/people", params={"kind": "staff", "q": "Boatright"}).json()["people"]
        if not staff:
            pytest.skip("Tim Boatright not found")
        res = sa.get(f"{API}/people/staff/{staff[0]['id']}/residents").json()["residents"]
        print("Tim linked", len(res))
        assert len(res) >= 1 and all(x["link"] == "Case manager" for x in res)

    def test_test_vendor_joe_linked(self, sa):
        v = db.cv_vendors.find_one({"resident_ids.0": {"$exists": True}})
        if not v:
            pytest.skip("no vendor with residents")
        res = sa.get(f"{API}/people/contract_vendor/{v['id']}/residents")
        assert res.status_code == 200
        ids = [x["id"] for x in res.json()["residents"]]
        assert set(ids) <= set(v["resident_ids"]) and ids


class TestDocuments:
    def test_signed_doc_pdf(self, sa):
        q = db.doc_requests.find_one({"person_type": {"$in": ["staff", "partner", "contract_vendor"]}, "status": "signed"})
        if not q:
            pytest.skip("no signed staff/partner doc")
        docs = sa.get(f"{API}/people/{q['person_type']}/{q['person_id']}/documents")
        assert docs.status_code == 200
        assert any(x["id"] == q["id"] for x in docs.json()["documents"])
        pdf = sa.get(f"{API}/docs/requests/{q['id']}/signed-pdf")
        assert pdf.status_code == 200 and pdf.content[:4] == b"%PDF"

    def test_send_and_archive_vendor(self, sa, vendor):
        d = sa.get(f"{API}/people/contract_vendor/{vendor}/documents").json()
        lib = d["library"]
        print("vendor library", [x["title"] for x in lib])
        sent = None
        pend_before = [x for x in d["documents"] if x["status"] == "pending"]
        for item in lib:
            r = sa.post(f"{API}/docs/requests", json={"library_id": item["id"], "person_id": vendor})
            if r.status_code == 201:
                sent = r.json()
                break
        if sent:
            assert sent["person_type"] == "contract_vendor"
            docs = sa.get(f"{API}/people/contract_vendor/{vendor}/documents").json()["documents"]
            assert any(x["id"] == sent["id"] and x["status"] == "pending" for x in docs)
        pend = [x for x in sa.get(f"{API}/people/contract_vendor/{vendor}/documents").json()["documents"] if x["status"] == "pending"]
        # archive without reason -> 422
        assert sa.post(f"{API}/people/contract_vendor/{vendor}/archive", json={"reason": ""}).status_code == 422
        r = sa.post(f"{API}/people/contract_vendor/{vendor}/archive", json={"reason": "TEST archive"})
        assert r.status_code == 200, r.text
        assert r.json()["archived"] is True
        assert db.cv_vendors.find_one({"id": vendor})["status"] == "inactive"
        for x in pend:
            assert db.doc_requests.find_one({"id": x["id"]})["status"] == "voided"
        assert sa.post(f"{API}/people/contract_vendor/{vendor}/archive", json={"reason": "again"}).status_code == 409
        det = sa.get(f"{API}/people/contract_vendor/{vendor}").json()
        assert det["log"][0]["action"] == "archived" and det["log"][0]["reason"] == "TEST archive"
        r = sa.post(f"{API}/people/contract_vendor/{vendor}/restore", json={})
        assert r.status_code == 200 and r.json()["archived"] is False
        assert db.cv_vendors.find_one({"id": vendor})["status"] == "active"
        r2 = sa.post(f"{API}/people/contract_vendor/{vendor}/restore")
        assert r2.status_code == 409


class TestStaffArchiveRules:
    def test_cannot_archive_self(self, sa, sa_id):
        r = sa.post(f"{API}/people/staff/{sa_id}/archive", json={"reason": "TEST"})
        assert r.status_code == 403
        assert db.users.find_one({"id": sa_id})["status"] == "active"

    def test_cannot_archive_owner(self, sa):
        owner = db.users.find_one({"email": "will.s@theexchangealliance.com"})
        if not owner:
            pytest.skip("owner missing")
        # owner is a super admin: People card refuses to archive any super admin (SA Controls only)
        r = sa.post(f"{API}/people/staff/{owner['id']}/archive", json={"reason": "TEST"})
        assert r.status_code == 403 and db.users.find_one({"id": owner["id"]})["status"] != "disabled"

    def test_archive_restore_test_staff_and_partner(self, sa):
        r = sa.post(f"{API}/people/staff/{STAFF_ARCH}/archive", json={"reason": "TEST"})
        assert r.status_code == 200 and db.users.find_one({"id": STAFF_ARCH})["status"] == "disabled"
        assert sa.post(f"{API}/people/staff/{STAFF_ARCH}/restore", json={}).status_code == 200
        assert db.users.find_one({"id": STAFF_ARCH})["status"] == "active"
        r = sa.post(f"{API}/people/partner/{PARTNER}/archive", json={"reason": "TEST"})
        assert r.status_code == 200 and db.par_partners.find_one({"id": PARTNER})["status"] == "inactive"
        assert sa.post(f"{API}/people/partner/{PARTNER}/restore", json={}).status_code == 200
        assert db.par_partners.find_one({"id": PARTNER})["status"] == "active"


class TestPartnerSendArchive:
    def test_send_partner_doc_then_archive_voids(self, sa):
        lib = sa.get(f"{API}/people/partner/{PARTNER}/documents").json()["library"]
        assert lib, "partner library empty"
        r = sa.post(f"{API}/docs/requests", json={"library_id": lib[0]["id"], "person_id": PARTNER})
        assert r.status_code in (201, 409), r.text
        docs = sa.get(f"{API}/people/partner/{PARTNER}/documents").json()["documents"]
        pend = [x for x in docs if x["status"] == "pending"]
        assert pend
        roster = sa.get(f"{API}/people", params={"kind": "partner", "q": "TEST_People"}).json()["people"][0]
        assert roster["waiting"] == len(pend)
        rem = sa.post(f"{API}/docs/requests/{pend[0]['id']}/remind")
        assert rem.status_code == 200
        assert sa.post(f"{API}/people/partner/{PARTNER}/archive", json={"reason": "TEST void"}).status_code == 200
        for x in pend:
            assert db.doc_requests.find_one({"id": x["id"]})["status"] == "voided"
        assert sa.post(f"{API}/people/partner/{PARTNER}/restore", json={}).status_code == 200
        after = sa.get(f"{API}/people/partner/{PARTNER}/documents").json()["documents"]
        print("after restore pending:", [x["title"] for x in after if x["status"] == "pending"])
