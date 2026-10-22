# Referral questionnaire (par_questionnaires) + public consent + PMC + convert → resident intake (iteration 172)
import os
import uuid
from datetime import datetime, timedelta, timezone

import jwt
import pytest
import requests
from dotenv import load_dotenv
from pymongo import MongoClient

load_dotenv("/app/frontend/.env")
load_dotenv("/app/backend/.env")
BASE_URL = os.environ.get("REACT_APP_BACKEND_URL").rstrip("/")
API = f"{BASE_URL}/api"
mdb = MongoClient(os.environ["MONGO_URL"])[os.environ["DB_NAME"]]
PARTNER_ID = "327abddd-b35e-4ee8-b520-c01962ff7bc4"

FULL = {
    "referral": {"agency": "crci", "agent_phone": "+15555550100", "applicant_first_name": "QA", "applicant_last_name": "Test Applicant",
                 "applicant_phone": "+15555550123", "dob": "1990-05-04", "ssn_last4": "1234", "alias": "QAT"},
    "legal": {"legal_status": ["probation_parole"], "extradition_warrants": "no", "violent_history": "no", "sexual_history": "no",
              "sex_registry": "no", "arson_history": "no", "po_name": "Officer QA"},
    "clinical": {"primary_substance": "Alcohol", "drug_screen": "pass"},
    "health": {"suicide_history": "no", "work_capable": "yes", "medications": "Ibuprofen", "medical_conditions": "Asthma"},
    "vocational": {"education": "ged", "license_status": "active", "license_number": "D1234567", "financial_ack": "yes"},
    "compliance": {"ncn": "agree", "one_hour": "agree", "immersion": "agree", "screening": "consents"},
}


def signin(ident, pin):
    r = requests.post(f"{API}/auth/sign-in", json={"identifier": ident, "pin": pin})
    if r.status_code != 200:
        pytest.skip(f"sign-in failed {ident}: {r.status_code}")
    return {"Authorization": f"Bearer {r.json()['token']}"}


@pytest.fixture(scope="module")
def P():
    return signin("qa.partner@theexchangealliance.org", "123456")


@pytest.fixture(scope="module")
def SA():
    return signin("qa.sa@theexchangealliance.org", "246810")


@pytest.fixture(scope="module")
def NOPHI():
    uid = f"TEST_nophi_{uuid.uuid4().hex[:6]}"
    mdb.users.insert_one({"id": uid, "email": f"{uid}@example.com", "name": "QA Test NoPHI", "role": "staff", "staff_permissions": [], "status": "active"})
    tok = jwt.encode({"sub": uid, "email": f"{uid}@example.com", "type": "access", "iat": int(datetime.now(timezone.utc).timestamp()) - 5,
                      "exp": datetime.now(timezone.utc) + timedelta(hours=1)}, os.environ["JWT_SECRET"], algorithm="HS256")
    yield {"Authorization": f"Bearer {tok}"}
    mdb.users.delete_one({"id": uid})


@pytest.fixture(scope="module")
def state():
    return {}


class TestQuestionnaire:
    def test_schema(self, P):
        r = requests.get(f"{API}/par/questionnaires/schema", headers=P)
        assert r.status_code == 200
        d = r.json()
        assert [s["key"] for s in d["sections"]] == ["referral", "legal", "clinical", "health", "vocational", "compliance"]
        assert len(d["pmc"]) == 3
        comp = next(s for s in d["sections"] if s["key"] == "compliance")
        assert "Non-Compliance Notice" in comp["fields"][0]["label"]

    def test_create_draft(self, P, state):
        r = requests.post(f"{API}/par/questionnaires", headers=P, json={})
        assert r.status_code == 201, r.text
        d = r.json()
        assert d["status"] == "draft" and d["editable"] is True
        assert d["answers"]["referral"].get("agent_name_title"), d["answers"]
        assert "pmc" not in d  # partner doesn't see pmc
        state["qid"] = d["id"]

    def test_unknown_field_422(self, P, state):
        r = requests.put(f"{API}/par/questionnaires/{state['qid']}", headers=P, json={"answers": {"referral": {"bogus": 1}}})
        assert r.status_code == 422
        r = requests.put(f"{API}/par/questionnaires/{state['qid']}", headers=P, json={"answers": {"nosec": {"x": 1}}})
        assert r.status_code == 422

    def test_submit_missing_422(self, P, state):
        r = requests.post(f"{API}/par/questionnaires/{state['qid']}/submit", headers=P, json={"referrer_typed_name": "QA Partner", "agree": True})
        assert r.status_code == 422
        assert "Please answer" in r.json()["detail"]

    def test_save_merge_and_encryption(self, P, state):
        for sec, vals in FULL.items():
            r = requests.put(f"{API}/par/questionnaires/{state['qid']}", headers=P, json={"answers": {sec: vals}})
            assert r.status_code == 200, r.text
        # merge: partial update keeps other keys
        r = requests.put(f"{API}/par/questionnaires/{state['qid']}", headers=P, json={"answers": {"referral": {"housing_unit": "B-12"}}})
        d = r.json()["answers"]
        assert d["referral"]["applicant_first_name"] == "QA" and d["referral"]["housing_unit"] == "B-12"
        assert d["referral"]["agent_name_title"]  # prefill kept
        doc = mdb.par_questionnaires.find_one({"id": state["qid"]})
        a = doc["answers"]
        assert a["referral"]["ssn_last4"].startswith("phi:")
        assert a["vocational"]["license_number"].startswith("phi:")
        assert a["legal"]["po_name"].startswith("phi:") and a["health"]["medications"].startswith("phi:") and a["clinical"]["primary_substance"].startswith("phi:")
        assert a["referral"]["applicant_first_name"] == "QA"

    def test_get_decrypted_owner_and_sa(self, P, SA, state):
        for h in (P, SA):
            d = requests.get(f"{API}/par/questionnaires/{state['qid']}", headers=h).json()
            assert d["answers"]["referral"]["ssn_last4"] == "1234"
            assert d["answers"]["legal"]["legal_status"] == ["probation_parole"]
            assert d["phi_hidden"] is False

    def test_nophi_staff_masked(self, NOPHI, state):
        r = requests.get(f"{API}/par/questionnaires/{state['qid']}", headers=NOPHI)
        assert r.status_code == 200, r.text
        d = r.json()
        assert d["phi_hidden"] is True
        assert d["answers"]["referral"]["ssn_last4"] == "•••"
        assert d["answers"]["health"]["medications"] == "•••"
        assert d["answers"]["referral"]["applicant_first_name"] == "QA"
        r = requests.put(f"{API}/par/questionnaires/{state['qid']}", headers=NOPHI, json={"answers": {"health": {"medications": "x"}}})
        assert r.status_code == 403

    def test_partner_list_scoped_and_other_404(self, P, state):
        other = str(uuid.uuid4())
        mdb.par_questionnaires.insert_one({"id": other, "partner_id": "TEST_other_partner", "status": "draft", "answers": {}, "updated_at": "2020"})
        try:
            rows = requests.get(f"{API}/par/questionnaires", headers=P).json()["questionnaires"]
            assert all(x["partner_id"] == PARTNER_ID for x in rows)
            assert any(x["id"] == state["qid"] for x in rows)
            assert requests.get(f"{API}/par/questionnaires/{other}", headers=P).status_code == 404
            assert requests.put(f"{API}/par/questionnaires/{other}", headers=P, json={"answers": {}}).status_code == 404
        finally:
            mdb.par_questionnaires.delete_one({"id": other})

    def test_submit_bad_sign_422(self, P, state):
        r = requests.post(f"{API}/par/questionnaires/{state['qid']}/submit", headers=P, json={"referrer_typed_name": "QA Partner", "agree": False})
        assert r.status_code == 422

    def test_submit_ok(self, P, state):
        r = requests.post(f"{API}/par/questionnaires/{state['qid']}/submit", headers=P, json={"referrer_typed_name": "QA Partner", "agree": True})
        assert r.status_code == 200, r.text
        d = r.json()
        assert d["status"] == "submitted" and d["referral_id"]
        assert d["applicant_sign"]["status"] == "sent"
        assert "/consent/" in d["consent_link"]
        state["rid"] = d["referral_id"]
        state["token"] = d["consent_link"].rstrip("/").split("/")[-1]
        ref = mdb.par_referrals.find_one({"id": state["rid"]}, {"_id": 0})
        assert ref["status"] == "submitted" and ref["first_name"] == "QA" and ref["last_name"] == "Test Applicant"
        assert ref["phone"] == "+15555550123" and isinstance(ref["age"], int) and ref["questionnaire_id"] == state["qid"]
        assert ref["submitted_by"] == PARTNER_ID
        print("SMS status:", d["applicant_sign"].get("sms_status"), "link:", d["consent_link"])

    def test_edit_after_submit_syncs(self, P, state):
        r = requests.put(f"{API}/par/questionnaires/{state['qid']}", headers=P, json={"answers": {"referral": {"applicant_last_name": "Test Applicant2"}}})
        assert r.status_code == 200 and r.json()["editable"] is True
        assert mdb.par_referrals.find_one({"id": state["rid"]})["last_name"] == "Test Applicant2"

    def test_consent_public(self, state):
        r = requests.get(f"{API}/consent/{state['token']}")
        assert r.status_code == 200, r.text
        d = r.json()
        assert d["name"] == "QA Test Applicant2" and d["status"] == "sent"
        assert "QA Test Applicant2" in d["consent_text"][0]
        assert requests.get(f"{API}/consent/badtoken123").status_code == 404
        assert requests.post(f"{API}/consent/{state['token']}", json={"typed_name": "QA", "agree": False}).status_code == 422
        r = requests.post(f"{API}/consent/{state['token']}", json={"typed_name": "QA Test Applicant", "agree": True})
        assert r.status_code == 200 and r.json()["ok"] is True
        assert requests.post(f"{API}/consent/{state['token']}", json={"typed_name": "QA Test Applicant", "agree": True}).status_code == 409

    def test_signed_visible(self, P, state):
        d = requests.get(f"{API}/par/questionnaires/{state['qid']}", headers=P).json()
        assert d["applicant_sign"]["status"] == "signed"
        assert d["applicant_sign"]["typed_name"] == "QA Test Applicant"

    def test_pmc_forbidden_and_notes(self, SA, state):
        r = requests.put(f"{API}/par/questionnaires/{state['qid']}/pmc", headers=SA, json={"decision": "approve", "typed_name": "QA SA"})
        assert r.status_code == 403
        r = requests.put(f"{API}/par/questionnaires/{state['qid']}/pmc-notes", headers=SA, json={"notes": "QA final notes"})
        assert r.status_code == 200, r.text
        d = r.json()
        assert d["pmc_final_notes"] == "QA final notes"
        assert len(d["pmc"]) == 3 and d["can_pmc"] is False

    def test_pmc_notes_partner_forbidden(self, P, state):
        assert requests.put(f"{API}/par/questionnaires/{state['qid']}/pmc-notes", headers=P, json={"notes": "x"}).status_code == 403

    def test_review_locks(self, P, SA, state):
        r = requests.patch(f"{API}/par/referrals/{state['rid']}/review", headers=SA, json={})
        assert r.status_code == 200, r.text
        r = requests.put(f"{API}/par/questionnaires/{state['qid']}", headers=P, json={"answers": {"referral": {"alias": "x"}}})
        assert r.status_code == 409
        assert requests.get(f"{API}/par/questionnaires/{state['qid']}", headers=P).json()["editable"] is False

    def test_accept_convert_migrates(self, SA, state):
        r = requests.patch(f"{API}/par/referrals/{state['rid']}/accept", headers=SA, json={})
        assert r.status_code == 200, r.text
        r = requests.post(f"{API}/par/referrals/{state['rid']}/convert", headers=SA)
        assert r.status_code == 201, r.text
        res_id = r.json()["resident"]["id"]
        state["res_id"] = res_id
        it = mdb.re_intake.find_one({"resident_id": res_id, "schema_version": 2}, {"_id": 0})
        assert it, "no v2 intake"
        assert it["sections"]["personal"]["legal_name"] == "QA Test Applicant2"
        assert it["sections"]["personal"]["date_of_birth"] == "1990-05-04"
        assert it["sections"]["personal"]["phone"] == "+15555550123"
        assert all(str(v).startswith("phi:") for v in it["sections"]["health"].values())
        r = requests.get(f"{API}/re/residents/{res_id}/intake-form", headers=SA)
        assert r.status_code == 200, r.text
        print("intake-form:", str(r.json())[:1500])
        body = str(r.json())
        assert "Ibuprofen" in body and "Asthma" in body
        assert mdb.par_questionnaires.find_one({"id": state["qid"]})["resident_id"] == res_id


@pytest.fixture(scope="module", autouse=True)
def cleanup(state):
    yield
    if os.environ.get("KEEP_QA"):
        return
    if state.get("res_id"):
        mdb.re_residents.delete_one({"id": state["res_id"]})
        mdb.re_intake.delete_many({"resident_id": state["res_id"]})
    if state.get("rid"):
        mdb.par_referrals.delete_one({"id": state["rid"]})
    if state.get("qid"):
        mdb.par_questionnaires.delete_one({"id": state["qid"]})
